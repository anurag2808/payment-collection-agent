"""
Core Agent for the payment collection system.

This is the REQUIRED entry point. The evaluator will use:

    agent = Agent()
    response = agent.next("Hi")

The Agent class orchestrates:
- LLM-based extraction and response generation
- Deterministic state machine transitions
- Identity verification (pure Python)
- API calls (account lookup + payment processing)
- Card data security (cleared after API call)
- Out-of-order information handling
- Payment confirmation and retry logic

Architecture:
    User Message → LLM Extraction → Deterministic Validation
    → State Machine → API Tools → Response
"""

from __future__ import annotations

import logging
import sys

from config import MAX_VERIFICATION_ATTEMPTS, MAX_PAYMENT_ATTEMPTS, LOG_LEVEL
from extractor import Extractor
from models import ExtractedData, LLMResponse
from state import AgentStage, ConversationState
from tools import lookup_account, process_payment, is_user_fixable_error
from validators import (
    validate_account_id,
    normalize_account_id,
    validate_amount,
    validate_card_number,
    normalize_card_number,
    validate_cvv,
    validate_expiry,
    mask_card_number,
)
from verification import (
    verify_identity,
    has_attempts_remaining,
    get_user_friendly_failure_message,
)

# Configure logging
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)


class Agent:
    """
    Conversational payment collection agent.

    Usage:
        agent = Agent()
        response = agent.next("Hi")          # {"message": "Hello! ..."}
        response = agent.next("ACC1001")     # {"message": "Please confirm..."}
        ...

    The agent maintains internal state across turns.
    Each call to next() represents one conversation turn.
    """

    def __init__(self) -> None:
        self.state = ConversationState()
        self.extractor = Extractor()
        logger.info("Agent initialized")

    def next(self, user_input: str) -> dict:
        """
        Process one conversation turn.

        Args:
            user_input: The user's message.

        Returns:
            dict with a "message" key containing the agent's response.
        """
        logger.info("--- Turn Start (stage: %s) ---", self.state.stage.value)
        logger.debug("User input: %s", user_input[:100])

        # Handle terminal states
        if self.state.is_terminal:
            return {"message": self._handle_terminal()}

        # GREETING stage — first turn, no extraction needed
        if self.state.stage == AgentStage.GREETING:
            return self._handle_greeting(user_input)

        # For all other stages: extract → process → respond
        llm_result = self.extractor.extract_and_respond(user_input, self.state)

        # Store extracted data into state (out-of-order handling)
        extracted = llm_result.extracted
        stored_fields = self.state.store_extracted_data(extracted.model_dump(exclude_none=True))
        logger.debug("Stored fields: %s", stored_fields)

        # Process the turn based on current stage
        response_message = self._process_turn(extracted, llm_result.message)

        # Update conversation history (scrubbed)
        self.state.add_to_history("user", user_input)
        self.state.add_to_history("assistant", response_message)

        logger.info("--- Turn End (stage: %s) ---", self.state.stage.value)
        return {"message": response_message}

    # ------------------------------------------------------------------
    # Stage Handlers
    # ------------------------------------------------------------------

    def _handle_greeting(self, user_input: str) -> dict:
        """Handle the initial greeting turn."""
        # Even in greeting, try to extract data if user provides info early
        llm_result = self.extractor.extract_and_respond(user_input, self.state)
        extracted = llm_result.extracted

        # Store any early data
        self.state.store_extracted_data(extracted.model_dump(exclude_none=True))

        # Transition to awaiting account ID
        self.state.transition_to(AgentStage.AWAITING_ACCOUNT_ID)

        # If user already provided an account ID, process it immediately
        if self.state.has_account_id():
            return {"message": self._try_account_lookup(llm_result.message)}

        # Add to history
        self.state.add_to_history("user", user_input)
        self.state.add_to_history("assistant", llm_result.message)

        return {"message": llm_result.message}

    def _process_turn(self, extracted: ExtractedData, llm_message: str) -> str:
        """
        Route the turn to the appropriate handler based on current stage.

        This is the main dispatch function — the state machine logic.
        """
        stage = self.state.stage

        if stage == AgentStage.AWAITING_ACCOUNT_ID:
            return self._handle_awaiting_account_id(extracted, llm_message)

        elif stage == AgentStage.AWAITING_NAME:
            return self._handle_awaiting_name(extracted, llm_message)

        elif stage == AgentStage.AWAITING_SECONDARY_FACTOR:
            return self._handle_awaiting_secondary(extracted, llm_message)

        elif stage in {AgentStage.VERIFIED, AgentStage.SHOWING_BALANCE}:
            return self._handle_showing_balance(extracted, llm_message)

        elif stage == AgentStage.AWAITING_AMOUNT:
            return self._handle_awaiting_amount(extracted, llm_message)

        elif stage == AgentStage.COLLECTING_CARD:
            return self._handle_collecting_card(extracted, llm_message)

        elif stage == AgentStage.CONFIRMING_PAYMENT:
            return self._handle_confirming_payment(extracted, llm_message)

        elif stage == AgentStage.PAYMENT_SUCCESS:
            return self._handle_post_payment(extracted, llm_message)

        elif stage == AgentStage.ASKING_ANOTHER_PAYMENT:
            return self._handle_another_payment(extracted, llm_message)

        elif stage == AgentStage.PAYMENT_FAILED:
            return self._handle_payment_failed_retry(extracted, llm_message)

        else:
            return llm_message

    # ------------------------------------------------------------------
    # AWAITING_ACCOUNT_ID
    # ------------------------------------------------------------------

    def _handle_awaiting_account_id(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle account ID extraction and lookup."""
        if not self.state.has_account_id():
            # No account ID found — ask again
            return llm_message

        # Validate format
        is_valid, error_msg = validate_account_id(self.state.account_id)
        if not is_valid:
            self.state.account_id = None
            return f"That doesn't look like a valid account ID. {error_msg}"

        return self._try_account_lookup(llm_message)

    def _try_account_lookup(self, llm_message: str) -> str:
        """Perform the account lookup API call and handle the result."""
        self.state.transition_to(AgentStage.LOOKING_UP_ACCOUNT)

        account_data, error = lookup_account(self.state.account_id)

        if error:
            # Account not found or API error
            self.state.account_id = None
            self.state.transition_to(AgentStage.AWAITING_ACCOUNT_ID)
            return f"I couldn't find that account. {error} Please provide a valid account ID."

        # Account found — store it
        self.state.account_data = account_data
        self.state.local_balance = account_data.balance

        # Check if name was already provided (out-of-order)
        if self.state.has_name():
            # Check if secondary factor also provided
            if self.state.has_secondary_factor():
                # Try verification immediately
                return self._try_verification()
            else:
                self.state.transition_to(AgentStage.AWAITING_SECONDARY_FACTOR)
                return (
                    f"Thank you. I found your account. "
                    f"For security, please provide one of the following: "
                    f"your date of birth, Aadhaar last 4 digits, or pincode."
                )
        else:
            self.state.transition_to(AgentStage.AWAITING_NAME)
            return "I found your account. Could you please confirm your full name as registered on the account?"

    # ------------------------------------------------------------------
    # AWAITING_NAME
    # ------------------------------------------------------------------

    def _handle_awaiting_name(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle name collection."""
        if not self.state.has_name():
            return llm_message

        # If secondary factor was provided along with name
        if self.state.has_secondary_factor():
            return self._try_verification()

        self.state.transition_to(AgentStage.AWAITING_SECONDARY_FACTOR)
        return (
            "Thank you. For identity verification, please provide one of the following: "
            "your date of birth, Aadhaar last 4 digits, or pincode."
        )

    # ------------------------------------------------------------------
    # AWAITING_SECONDARY_FACTOR
    # ------------------------------------------------------------------

    def _handle_awaiting_secondary(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle secondary verification factor and run verification."""
        if not self.state.has_secondary_factor():
            return llm_message

        return self._try_verification()

    def _try_verification(self) -> str:
        """Run the deterministic verification check."""
        result = verify_identity(self.state)

        if result.verified:
            self.state.transition_to(AgentStage.VERIFIED)
            return self._show_balance()

        # Verification failed
        if result.reason == "max_attempts_exceeded":
            self.state.transition_to(AgentStage.VERIFICATION_FAILED)
            return get_user_friendly_failure_message(result, self.state)

        # Reset collected verification data for retry
        self.state.collected_name = None
        self.state.collected_dob = None
        self.state.collected_aadhaar = None
        self.state.collected_pincode = None

        self.state.transition_to(AgentStage.AWAITING_NAME)
        return get_user_friendly_failure_message(result, self.state)

    # ------------------------------------------------------------------
    # SHOWING_BALANCE
    # ------------------------------------------------------------------

    def _handle_showing_balance(self, extracted: ExtractedData, llm_message: str) -> str:
        """Show balance, typically right after verification."""
        return self._show_balance()

    def _show_balance(self) -> str:
        """Display the balance and transition to appropriate state."""
        balance = self.state.get_effective_balance()

        if balance <= 0:
            self.state.transition_to(AgentStage.CLOSED)
            return (
                f"Your identity has been verified. "
                f"Your outstanding balance is ₹0.00. No payment is needed. "
                f"Thank you, have a great day!"
            )

        self.state.transition_to(AgentStage.AWAITING_AMOUNT)

        # If amount was already provided (out-of-order), validate it
        if self.state.has_amount():
            return self._validate_and_accept_amount()

        return (
            f"Your identity has been verified. "
            f"Your outstanding balance is ₹{balance:,.2f}. "
            f"How much would you like to pay?"
        )

    # ------------------------------------------------------------------
    # AWAITING_AMOUNT
    # ------------------------------------------------------------------

    def _handle_awaiting_amount(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle payment amount extraction and validation."""
        # Handle "pay full amount" intent
        if extracted.intent == "pay_full" and self.state.payment_amount is None:
            self.state.payment_amount = self.state.get_effective_balance()

        if not self.state.has_amount():
            return llm_message

        return self._validate_and_accept_amount()

    def _validate_and_accept_amount(self) -> str:
        """Validate the payment amount and transition to card collection."""
        balance = self.state.get_effective_balance()
        is_valid, error_msg = validate_amount(self.state.payment_amount, balance)

        if not is_valid:
            self.state.payment_amount = None
            return f"{error_msg} Please provide a valid amount (up to ₹{balance:,.2f})."

        self.state.transition_to(AgentStage.COLLECTING_CARD)

        # If card details were provided early, check completeness
        if self.state.has_all_card_fields():
            return self._validate_card_and_confirm()

        missing = self.state.get_missing_card_fields()
        return (
            f"Great, I'll process a payment of ₹{self.state.payment_amount:,.2f}. "
            f"Please provide your {', '.join(missing)}."
        )

    # ------------------------------------------------------------------
    # COLLECTING_CARD
    # ------------------------------------------------------------------

    def _handle_collecting_card(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle card detail collection."""
        if not self.state.has_all_card_fields():
            missing = self.state.get_missing_card_fields()
            if missing:
                return f"Thank you. I still need your {', '.join(missing)}."
            return llm_message

        return self._validate_card_and_confirm()

    def _validate_card_and_confirm(self) -> str:
        """Validate all card details and ask for confirmation."""
        # Validate card number
        card_valid, card_error = validate_card_number(self.state.card_number)
        if not card_valid:
            self.state.card_number = None
            return f"{card_error} Please provide a valid card number."

        # Validate CVV
        cvv_valid, cvv_error = validate_cvv(self.state.cvv, self.state.card_number)
        if not cvv_valid:
            self.state.cvv = None
            return f"{cvv_error} Please provide the correct CVV."

        # Validate expiry
        exp_valid, exp_error = validate_expiry(self.state.expiry_month, self.state.expiry_year)
        if not exp_valid:
            self.state.expiry_month = None
            self.state.expiry_year = None
            return f"{exp_error} Please provide a valid expiry date."

        # All valid — ask for confirmation
        self.state.masked_card = mask_card_number(self.state.card_number)
        self.state.transition_to(AgentStage.CONFIRMING_PAYMENT)

        return (
            f"Please confirm the payment details:\n"
            f"• Amount: ₹{self.state.payment_amount:,.2f}\n"
            f"• Card: {self.state.masked_card}\n"
            f"• Cardholder: {self.state.cardholder_name}\n"
            f"Shall I proceed with this payment?"
        )

    # ------------------------------------------------------------------
    # CONFIRMING_PAYMENT
    # ------------------------------------------------------------------

    def _handle_confirming_payment(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle user's confirmation or decline of the payment."""
        intent = extracted.intent
        confirmation = extracted.confirmation

        # Check for explicit confirmation
        if confirmation is True or intent in ("confirm", "pay"):
            return self._execute_payment()

        # Check for explicit decline
        if confirmation is False or intent in ("decline", "cancel"):
            self.state.transition_to(AgentStage.CLOSED)
            return "Payment cancelled. Thank you for your time. Have a great day!"

        # Ambiguous — ask again
        return (
            f"I'll process ₹{self.state.payment_amount:,.2f} to card {self.state.masked_card}. "
            f"Please confirm: would you like to proceed? (yes/no)"
        )

    # ------------------------------------------------------------------
    # PAYMENT EXECUTION
    # ------------------------------------------------------------------

    def _execute_payment(self) -> str:
        """Call the payment API and handle the result."""
        self.state.transition_to(AgentStage.PROCESSING_PAYMENT)
        self.state.payment_attempts += 1

        logger.info(
            "Executing payment: account=%s, amount=%.2f, attempt=%d/%d",
            self.state.account_id,
            self.state.payment_amount,
            self.state.payment_attempts,
            MAX_PAYMENT_ATTEMPTS,
        )

        # Call the API
        result = process_payment(
            account_id=self.state.account_id,
            amount=self.state.payment_amount,
            cardholder_name=self.state.cardholder_name,
            card_number=self.state.card_number,
            cvv=self.state.cvv,
            expiry_month=self.state.expiry_month,
            expiry_year=self.state.expiry_year,
        )

        # SECURITY: Clear raw card data immediately
        self.state.clear_card_data()

        if result.success:
            return self._handle_payment_success(result.transaction_id)
        else:
            return self._handle_payment_failure(result.error_code, result.message)

    def _handle_payment_success(self, transaction_id: str) -> str:
        """Handle a successful payment."""
        self.state.transaction_id = transaction_id
        self.state.transaction_ids.append(transaction_id)
        self.state.update_balance_after_payment(self.state.payment_amount)
        self.state.transition_to(AgentStage.PAYMENT_SUCCESS)

        remaining = self.state.get_effective_balance()
        amount_paid = self.state.payment_amount

        if remaining > 0:
            self.state.transition_to(AgentStage.ASKING_ANOTHER_PAYMENT)
            return (
                f"Your payment of ₹{amount_paid:,.2f} was successfully processed!\n"
                f"Transaction ID: {transaction_id}\n"
                f"Remaining balance: ₹{remaining:,.2f}\n"
                f"Would you like to make another payment for the remaining balance?"
            )
        else:
            self.state.transition_to(AgentStage.CLOSED)
            return (
                f"Your payment of ₹{amount_paid:,.2f} was successfully processed!\n"
                f"Transaction ID: {transaction_id}\n"
                f"Your balance is now fully cleared. Thank you!"
            )

    def _handle_payment_failure(self, error_code: str | None, error_message: str | None) -> str:
        """Handle a failed payment."""
        user_msg = error_message or "The payment could not be processed."

        if is_user_fixable_error(error_code) and self.state.payment_attempts < MAX_PAYMENT_ATTEMPTS:
            self.state.transition_to(AgentStage.PAYMENT_FAILED)

            # For amount-related errors, go back to amount
            if error_code in ("invalid_amount", "insufficient_balance"):
                self.state.reset_amount_for_retry()
                self.state.transition_to(AgentStage.AWAITING_AMOUNT)
                balance = self.state.get_effective_balance()
                return (
                    f"{user_msg}\n"
                    f"Your outstanding balance is ₹{balance:,.2f}. "
                    f"Please provide a valid payment amount."
                )

            # For card-related errors, go back to card collection
            self.state.reset_card_data_for_retry()
            self.state.transition_to(AgentStage.COLLECTING_CARD)
            remaining_attempts = MAX_PAYMENT_ATTEMPTS - self.state.payment_attempts
            return (
                f"{user_msg}\n"
                f"You have {remaining_attempts} payment attempt(s) remaining. "
                f"Please provide new card details — starting with the card number."
            )

        # Terminal failure
        self.state.transition_to(AgentStage.CLOSED)
        if self.state.payment_attempts >= MAX_PAYMENT_ATTEMPTS:
            return (
                f"{user_msg}\n"
                f"Maximum payment attempts reached. "
                f"Please contact customer support for assistance."
            )
        return f"{user_msg}\nPlease contact customer support for assistance."

    # ------------------------------------------------------------------
    # POST-PAYMENT
    # ------------------------------------------------------------------

    def _handle_post_payment(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle messages after a successful payment (before asking about another)."""
        remaining = self.state.get_effective_balance()
        if remaining > 0:
            self.state.transition_to(AgentStage.ASKING_ANOTHER_PAYMENT)
            return (
                f"Your remaining balance is ₹{remaining:,.2f}. "
                f"Would you like to make another payment?"
            )
        self.state.transition_to(AgentStage.CLOSED)
        return "Your balance is fully cleared. Thank you, have a great day!"

    def _handle_another_payment(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle user's decision about making another payment."""
        intent = extracted.intent
        confirmation = extracted.confirmation

        if confirmation is True or intent in ("confirm", "pay", "another_payment", "pay_full"):
            # Reset payment data for new payment
            self.state.payment_amount = None
            self.state.reset_card_data_for_retry()
            self.state.payment_attempts = 0
            self.state.transition_to(AgentStage.AWAITING_AMOUNT)

            balance = self.state.get_effective_balance()

            # Handle "pay full" for second payment
            if intent == "pay_full":
                self.state.payment_amount = balance
                return self._validate_and_accept_amount()

            return f"Your remaining balance is ₹{balance:,.2f}. How much would you like to pay?"

        if confirmation is False or intent in ("decline", "cancel"):
            self.state.transition_to(AgentStage.CLOSED)
            return "Thank you for your payment. Have a great day!"

        # Ambiguous
        remaining = self.state.get_effective_balance()
        return (
            f"Your remaining balance is ₹{remaining:,.2f}. "
            f"Would you like to make another payment? (yes/no)"
        )

    def _handle_payment_failed_retry(self, extracted: ExtractedData, llm_message: str) -> str:
        """Handle input during a payment failed state (redirect to card or amount)."""
        # This shouldn't normally be reached since we transition out of PAYMENT_FAILED
        # immediately, but handle it gracefully
        if self.state.payment_amount is None:
            self.state.transition_to(AgentStage.AWAITING_AMOUNT)
            return self._handle_awaiting_amount(extracted, llm_message)
        else:
            self.state.transition_to(AgentStage.COLLECTING_CARD)
            return self._handle_collecting_card(extracted, llm_message)

    # ------------------------------------------------------------------
    # TERMINAL STATE
    # ------------------------------------------------------------------

    def _handle_terminal(self) -> str:
        """Response when the conversation has ended."""
        if self.state.stage == AgentStage.VERIFICATION_FAILED:
            return (
                "This session has ended due to identity verification failure. "
                "Please contact customer support for assistance."
            )
        return "This session has ended. Thank you for your time!"

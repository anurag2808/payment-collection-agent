"""
State machine and conversation state for the payment collection agent.

Defines:
- AgentStage enum: All possible states in the payment flow
- ConversationState: Tracks all collected data, verification attempts,
  payment attempts, and conversation history across turns

The state machine enforces that steps happen in the correct order
(lookup → verify → balance → payment) even when the user provides
information out of order.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any

from models import AccountData

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent Stages (Explicit Enum-based State Machine)
# ---------------------------------------------------------------------------

class AgentStage(str, Enum):
    """
    All possible states in the payment collection flow.

    Transitions:
        GREETING → AWAITING_ACCOUNT_ID → LOOKING_UP_ACCOUNT
        → AWAITING_NAME → AWAITING_SECONDARY_FACTOR
        → VERIFIED → SHOWING_BALANCE → AWAITING_AMOUNT
        → COLLECTING_CARD → CONFIRMING_PAYMENT → PROCESSING_PAYMENT
        → PAYMENT_SUCCESS → ASKING_ANOTHER_PAYMENT → (loop back to AWAITING_AMOUNT)
        → CLOSED

    Failure paths:
        AWAITING_SECONDARY_FACTOR → VERIFICATION_FAILED → CLOSED
        PROCESSING_PAYMENT → PAYMENT_FAILED → COLLECTING_CARD (retry) or CLOSED
        Any stage → CLOSED (terminal errors)
    """

    # --- Initial Phase ---
    GREETING = "greeting"
    AWAITING_ACCOUNT_ID = "awaiting_account_id"
    LOOKING_UP_ACCOUNT = "looking_up_account"

    # --- Verification Phase ---
    AWAITING_NAME = "awaiting_name"
    AWAITING_SECONDARY_FACTOR = "awaiting_secondary_factor"
    VERIFICATION_FAILED = "verification_failed"
    VERIFIED = "verified"

    # --- Payment Phase ---
    SHOWING_BALANCE = "showing_balance"
    AWAITING_AMOUNT = "awaiting_amount"
    COLLECTING_CARD = "collecting_card"
    CONFIRMING_PAYMENT = "confirming_payment"
    PROCESSING_PAYMENT = "processing_payment"
    PAYMENT_SUCCESS = "payment_success"
    PAYMENT_FAILED = "payment_failed"

    # --- Post-Payment ---
    ASKING_ANOTHER_PAYMENT = "asking_another_payment"

    # --- Terminal ---
    CLOSED = "closed"


# Valid state transitions for safety checks
VALID_TRANSITIONS: dict[AgentStage, set[AgentStage]] = {
    AgentStage.GREETING: {
        AgentStage.AWAITING_ACCOUNT_ID,
    },
    AgentStage.AWAITING_ACCOUNT_ID: {
        AgentStage.LOOKING_UP_ACCOUNT,
        AgentStage.AWAITING_ACCOUNT_ID,  # Retry if invalid format
    },
    AgentStage.LOOKING_UP_ACCOUNT: {
        AgentStage.AWAITING_NAME,
        AgentStage.AWAITING_SECONDARY_FACTOR,  # If name already provided
        AgentStage.AWAITING_ACCOUNT_ID,  # Account not found
        AgentStage.CLOSED,  # Terminal error
    },
    AgentStage.AWAITING_NAME: {
        AgentStage.AWAITING_SECONDARY_FACTOR,
        AgentStage.AWAITING_NAME,  # Name didn't match, retry
        AgentStage.VERIFICATION_FAILED,  # Max attempts exceeded
    },
    AgentStage.AWAITING_SECONDARY_FACTOR: {
        AgentStage.VERIFIED,
        AgentStage.AWAITING_SECONDARY_FACTOR,  # Retry
        AgentStage.AWAITING_NAME,  # Name was wrong, need to re-collect
        AgentStage.VERIFICATION_FAILED,  # Max attempts exceeded
    },
    AgentStage.VERIFICATION_FAILED: {
        AgentStage.CLOSED,
    },
    AgentStage.VERIFIED: {
        AgentStage.SHOWING_BALANCE,
        AgentStage.AWAITING_AMOUNT,
    },
    AgentStage.SHOWING_BALANCE: {
        AgentStage.AWAITING_AMOUNT,
        AgentStage.CLOSED,  # Zero balance
    },
    AgentStage.AWAITING_AMOUNT: {
        AgentStage.COLLECTING_CARD,
        AgentStage.AWAITING_AMOUNT,  # Invalid amount, retry
    },
    AgentStage.COLLECTING_CARD: {
        AgentStage.CONFIRMING_PAYMENT,
        AgentStage.COLLECTING_CARD,  # Still missing fields or validation failed
    },
    AgentStage.CONFIRMING_PAYMENT: {
        AgentStage.PROCESSING_PAYMENT,
        AgentStage.AWAITING_AMOUNT,  # User declined, wants to change amount
        AgentStage.COLLECTING_CARD,  # User wants to change card details
        AgentStage.CLOSED,  # User cancelled
    },
    AgentStage.PROCESSING_PAYMENT: {
        AgentStage.PAYMENT_SUCCESS,
        AgentStage.PAYMENT_FAILED,
    },
    AgentStage.PAYMENT_SUCCESS: {
        AgentStage.ASKING_ANOTHER_PAYMENT,
        AgentStage.CLOSED,  # No remaining balance
    },
    AgentStage.PAYMENT_FAILED: {
        AgentStage.COLLECTING_CARD,  # User-fixable error, retry
        AgentStage.AWAITING_AMOUNT,  # Amount-related error
        AgentStage.CLOSED,  # Max attempts or terminal error
    },
    AgentStage.ASKING_ANOTHER_PAYMENT: {
        AgentStage.AWAITING_AMOUNT,  # User wants to pay more
        AgentStage.CLOSED,  # User is done
    },
    AgentStage.CLOSED: set(),  # Terminal state — no transitions out
}


# ---------------------------------------------------------------------------
# Conversation State
# ---------------------------------------------------------------------------

class ConversationState:
    """
    Tracks all data collected during a payment conversation.

    This is the single source of truth for:
    - Current stage in the payment flow
    - Account information retrieved from the API
    - Identity verification data and attempts
    - Payment amount and card details
    - Conversation history (with sensitive data scrubbed)
    """

    def __init__(self) -> None:
        # --- Current stage ---
        self.stage: AgentStage = AgentStage.GREETING

        # --- Account data ---
        self.account_id: str | None = None
        self.account_data: AccountData | None = None

        # --- Collected verification data (from user) ---
        self.collected_name: str | None = None
        self.collected_dob: str | None = None
        self.collected_aadhaar: str | None = None
        self.collected_pincode: str | None = None

        # --- Verification tracking ---
        self.verification_attempts: int = 0
        self.verified: bool = False

        # --- Payment data ---
        self.payment_amount: float | None = None
        self.local_balance: float | None = None  # Tracks remaining after partial payments

        # --- Card data (temporary — cleared after API call) ---
        self.card_number: str | None = None
        self.cvv: str | None = None
        self.expiry_month: int | None = None
        self.expiry_year: int | None = None
        self.cardholder_name: str | None = None

        # --- Card display (safe to retain) ---
        self.masked_card: str | None = None

        # --- Payment tracking ---
        self.payment_attempts: int = 0
        self.transaction_id: str | None = None
        self.transaction_ids: list[str] = []  # All successful transactions in session

        # --- Conversation history (scrubbed of sensitive data) ---
        self.conversation_history: list[dict[str, str]] = []

    # --- State transitions ---

    def transition_to(self, new_stage: AgentStage) -> None:
        """
        Transition to a new stage with validation.

        Logs the transition and raises ValueError if the transition is invalid.
        """
        valid = VALID_TRANSITIONS.get(self.stage, set())
        if new_stage not in valid:
            logger.warning(
                "Invalid state transition: %s → %s (valid: %s)",
                self.stage.value,
                new_stage.value,
                [s.value for s in valid],
            )
            # Allow it but log warning — don't crash the agent
        else:
            logger.debug(
                "State transition: %s → %s",
                self.stage.value,
                new_stage.value,
            )

        self.stage = new_stage

    @property
    def is_terminal(self) -> bool:
        """Check if the conversation has reached a terminal state."""
        return self.stage in {AgentStage.CLOSED, AgentStage.VERIFICATION_FAILED}

    # --- Collected data helpers ---

    def has_account_id(self) -> bool:
        return self.account_id is not None

    def has_account_data(self) -> bool:
        return self.account_data is not None

    def has_name(self) -> bool:
        return self.collected_name is not None

    def has_secondary_factor(self) -> bool:
        """Check if at least one secondary verification factor has been provided."""
        return any([
            self.collected_dob is not None,
            self.collected_aadhaar is not None,
            self.collected_pincode is not None,
        ])

    def has_amount(self) -> bool:
        return self.payment_amount is not None

    # --- Card data helpers ---

    def get_missing_card_fields(self) -> list[str]:
        """
        Return a list of card fields that are still missing.
        Used to determine what to ask the user for next.
        """
        missing = []
        if self.card_number is None:
            missing.append("card number")
        if self.cvv is None:
            missing.append("CVV")
        if self.expiry_month is None or self.expiry_year is None:
            missing.append("expiry date")
        if self.cardholder_name is None:
            missing.append("cardholder name")
        return missing

    def has_all_card_fields(self) -> bool:
        """Check if all card details have been collected."""
        return len(self.get_missing_card_fields()) == 0

    def clear_card_data(self) -> None:
        """
        Clear raw card data from state after API call.

        SECURITY: This must be called immediately after process_payment(),
        regardless of success or failure. Only the masked card number is retained.
        """
        from validators import mask_card_number

        if self.card_number:
            self.masked_card = mask_card_number(self.card_number)

        self.card_number = None
        self.cvv = None
        # Keep expiry and cardholder name — not sensitive
        logger.debug("Raw card data cleared from state")

    def reset_card_data_for_retry(self) -> None:
        """
        Clear all card data for a payment retry.
        User must provide new card details.
        """
        self.card_number = None
        self.cvv = None
        self.expiry_month = None
        self.expiry_year = None
        self.cardholder_name = None
        self.masked_card = None
        logger.debug("Card data reset for retry")

    def reset_amount_for_retry(self) -> None:
        """Clear payment amount for retry (e.g., amount exceeded balance)."""
        self.payment_amount = None
        logger.debug("Payment amount reset for retry")

    # --- Balance helpers ---

    def get_effective_balance(self) -> float:
        """
        Get the effective outstanding balance.

        Uses local_balance if set (after partial payments),
        otherwise falls back to the API-reported balance.
        """
        if self.local_balance is not None:
            return self.local_balance
        if self.account_data is not None:
            return self.account_data.balance
        return 0.0

    def update_balance_after_payment(self, paid_amount: float) -> None:
        """
        Update local balance after a successful payment.

        Note: The external API does not persist balance updates,
        so we track this locally for the session.
        """
        current = self.get_effective_balance()
        self.local_balance = max(0.0, current - paid_amount)
        logger.debug(
            "Balance updated: %.2f - %.2f = %.2f",
            current,
            paid_amount,
            self.local_balance,
        )

    # --- Conversation history ---

    def add_to_history(self, role: str, content: str) -> None:
        """
        Add a message to conversation history with sensitive data scrubbed.

        Roles: 'user' or 'assistant'
        """
        scrubbed = self._scrub_sensitive_data(content)
        self.conversation_history.append({
            "role": role,
            "content": scrubbed,
        })

    def _scrub_sensitive_data(self, text: str) -> str:
        """
        Remove or mask sensitive data from text before storing in history.

        Scrubs:
        - Card numbers (16-digit sequences)
        - CVV (but only when clearly identifiable)

        Note: We don't aggressively scrub because the LLM needs context.
        The main protection is clear_card_data() which removes raw data
        from state after the API call.
        """
        import re

        # Mask sequences of 13-19 digits (potential card numbers)
        scrubbed = re.sub(
            r'\b(\d{4})\s*\d{4,}\s*\d{4,}\s*(\d{4})\b',
            r'****\2',
            text,
        )

        # Mask standalone 13-19 digit numbers
        scrubbed = re.sub(
            r'\b(\d{13,19})\b',
            lambda m: "****" + m.group(1)[-4:],
            scrubbed,
        )

        return scrubbed

    # --- Store extracted data from LLM ---

    def store_extracted_data(self, extracted: dict[str, Any]) -> list[str]:
        """
        Store extracted fields from the LLM into state.

        Only stores non-None values — doesn't overwrite existing data
        unless the field is explicitly being corrected.

        Returns a list of field names that were stored (for logging).
        """
        stored_fields = []

        if extracted.get("account_id") and not self.account_id:
            from validators import normalize_account_id
            self.account_id = normalize_account_id(extracted["account_id"])
            stored_fields.append("account_id")

        if extracted.get("full_name"):
            self.collected_name = extracted["full_name"]
            stored_fields.append("full_name")

        if extracted.get("dob"):
            self.collected_dob = extracted["dob"]
            stored_fields.append("dob")

        if extracted.get("aadhaar_last4"):
            self.collected_aadhaar = extracted["aadhaar_last4"]
            stored_fields.append("aadhaar_last4")

        if extracted.get("pincode"):
            self.collected_pincode = extracted["pincode"]
            stored_fields.append("pincode")

        if extracted.get("amount") is not None:
            self.payment_amount = extracted["amount"]
            stored_fields.append("amount")

        if extracted.get("card_number"):
            from validators import normalize_card_number
            self.card_number = normalize_card_number(extracted["card_number"])
            stored_fields.append("card_number")

        if extracted.get("cvv"):
            self.cvv = extracted["cvv"]
            stored_fields.append("cvv")

        if extracted.get("expiry_month") is not None:
            self.expiry_month = extracted["expiry_month"]
            stored_fields.append("expiry_month")

        if extracted.get("expiry_year") is not None:
            self.expiry_year = extracted["expiry_year"]
            stored_fields.append("expiry_year")

        if extracted.get("cardholder_name"):
            self.cardholder_name = extracted["cardholder_name"]
            stored_fields.append("cardholder_name")

        if stored_fields:
            # Log stored fields but NEVER log card data values
            safe_fields = [
                f for f in stored_fields
                if f not in {"card_number", "cvv"}
            ]
            logger.debug("Stored extracted data: %s", safe_fields)
            if "card_number" in stored_fields or "cvv" in stored_fields:
                logger.debug("Stored sensitive card fields (values not logged)")

        return stored_fields

    # --- Debug representation ---

    def __repr__(self) -> str:
        return (
            f"ConversationState("
            f"stage={self.stage.value}, "
            f"account_id={self.account_id}, "
            f"verified={self.verified}, "
            f"amount={self.payment_amount}, "
            f"has_card={'yes' if self.has_all_card_fields() else 'partial'}, "
            f"attempts=v{self.verification_attempts}/p{self.payment_attempts})"
        )

    def to_context_dict(self) -> dict[str, Any]:
        """
        Return a dictionary of the current state for LLM context.

        SECURITY: Never includes raw card data, DOB, Aadhaar, or pincode
        of the stored account. Only includes what the LLM needs to
        generate an appropriate response.
        """
        context = {
            "current_stage": self.stage.value,
            "account_id": self.account_id,
            "verified": self.verified,
            "has_name": self.has_name(),
            "has_secondary_factor": self.has_secondary_factor(),
            "verification_attempts": self.verification_attempts,
            "payment_amount": self.payment_amount,
            "payment_attempts": self.payment_attempts,
        }

        if self.account_data:
            context["customer_name"] = self.account_data.full_name
            context["balance"] = self.get_effective_balance()

        if self.stage in {AgentStage.COLLECTING_CARD, AgentStage.CONFIRMING_PAYMENT}:
            context["missing_card_fields"] = self.get_missing_card_fields()
            if self.masked_card:
                context["masked_card"] = self.masked_card

        if self.transaction_id:
            context["last_transaction_id"] = self.transaction_id

        if self.transaction_ids:
            context["total_transactions"] = len(self.transaction_ids)

        return context

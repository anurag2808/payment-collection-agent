"""
Integration test suite for the payment collection agent.

Tests full end-to-end conversation flows:
1. Complete successful payment flow
2. Identity verification lockout (3 failed attempts)
3. Account lookup failure (404 recovery)
4. Out-of-order information extraction
5. Partial payment & remaining balance workflow
6. Card data security verification (raw data cleared from state)
7. Payment failure & user-fixable card retry
"""

import os
import sys
from unittest.mock import patch, MagicMock

import pytest

# Ensure root directory is on Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent import Agent
from models import AccountData, PaymentResponse, ExtractedData, LLMResponse
from state import AgentStage


# ---------------------------------------------------------------------------
# Test Fixtures & Mocks
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_account():
    return AccountData(
        account_id="ACC1001",
        full_name="Nithin Jain",
        dob="1990-05-14",
        aadhaar_last4="4321",
        pincode="400001",
        balance=1250.75,
    )


# Helper to mock extractor extractions deterministically for instant tests
def set_extract(agent: Agent, extracted: ExtractedData, msg: str = "Ok"):
    agent.extractor.extract_and_respond = MagicMock(
        return_value=LLMResponse(extracted=extracted, message=msg)
    )


# ---------------------------------------------------------------------------
# Test 1: Full Successful Payment Flow
# ---------------------------------------------------------------------------

def test_full_successful_payment_flow(mock_account):
    """
    Test a complete end-to-end payment flow:
    Greeting -> Lookup -> Name -> DOB -> Balance -> Amount -> Card -> Confirm -> Process
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup, \
         patch("agent.process_payment") as mock_pay:

        mock_lookup.return_value = (mock_account, None)
        mock_pay.return_value = PaymentResponse(
            success=True,
            transaction_id="TXN98765432",
        )

        # Turn 1: Greeting
        set_extract(agent, ExtractedData(intent="greeting"), "Hello! Please provide account ID.")
        r1 = agent.next("Hello")
        assert agent.state.stage == AgentStage.AWAITING_ACCOUNT_ID

        # Turn 2: Account ID
        set_extract(agent, ExtractedData(account_id="ACC1001"))
        r2 = agent.next("My account ID is ACC1001")
        assert agent.state.stage == AgentStage.AWAITING_NAME
        assert agent.state.account_id == "ACC1001"
        assert mock_lookup.called

        # Turn 3: Name
        set_extract(agent, ExtractedData(full_name="Nithin Jain"))
        r3 = agent.next("Nithin Jain")
        assert agent.state.stage == AgentStage.AWAITING_SECONDARY_FACTOR
        assert agent.state.collected_name == "Nithin Jain"

        # Turn 4: Secondary factor (DOB)
        set_extract(agent, ExtractedData(dob="1990-05-14"))
        r4 = agent.next("1990-05-14")
        assert agent.state.verified is True
        assert agent.state.stage == AgentStage.AWAITING_AMOUNT
        assert "1,250.75" in r4["message"]

        # Turn 5: Amount
        set_extract(agent, ExtractedData(amount=500.0))
        r5 = agent.next("I will pay 500")
        assert agent.state.payment_amount == 500.0
        assert agent.state.stage == AgentStage.COLLECTING_CARD

        # Turn 6: Card details
        set_extract(agent, ExtractedData(
            card_number="4532015112830366",
            cvv="123",
            expiry_month=12,
            expiry_year=2027,
            cardholder_name="Nithin Jain",
        ))
        r6 = agent.next("My card details...")
        assert agent.state.stage == AgentStage.CONFIRMING_PAYMENT
        assert "****0366" in r6["message"]

        # Turn 7: Confirm
        set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
        r7 = agent.next("Yes, proceed")
        assert mock_pay.called
        assert agent.state.stage == AgentStage.ASKING_ANOTHER_PAYMENT
        assert "TXN98765432" in r7["message"]
        assert agent.state.get_effective_balance() == 750.75

        # Security check: raw card data cleared
        assert agent.state.card_number is None
        assert agent.state.cvv is None


# ---------------------------------------------------------------------------
# Test 2: Identity Verification Failure Lockout
# ---------------------------------------------------------------------------

def test_verification_lockout_after_max_attempts(mock_account):
    """
    Test that 3 consecutive failed verification attempts lock out the session.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup:
        mock_lookup.return_value = (mock_account, None)

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        set_extract(agent, ExtractedData(account_id="ACC1001"))
        agent.next("ACC1001")

        # Attempt 1: Wrong name
        set_extract(agent, ExtractedData(full_name="Wrong Person", dob="1990-05-14"))
        r1 = agent.next("Wrong Person, 1990-05-14")
        assert agent.state.verified is False
        assert agent.state.verification_attempts == 1

        # Attempt 2: Wrong DOB
        set_extract(agent, ExtractedData(full_name="Nithin Jain", dob="1999-01-01"))
        r2 = agent.next("Nithin Jain, 1999-01-01")
        assert agent.state.verified is False
        assert agent.state.verification_attempts == 2

        # Attempt 3: Wrong Aadhaar
        set_extract(agent, ExtractedData(full_name="Nithin Jain", aadhaar_last4="0000"))
        r3 = agent.next("Nithin Jain, 0000")
        assert agent.state.verified is False
        assert agent.state.verification_attempts == 3
        assert agent.state.stage == AgentStage.VERIFICATION_FAILED
        assert agent.state.is_terminal is True
        assert "unable to verify" in r3["message"].lower()


# ---------------------------------------------------------------------------
# Test 3: Account Lookup 404 Recovery
# ---------------------------------------------------------------------------

def test_account_not_found_flow():
    """
    Test that a 404 account lookup error informs the user and allows retry.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup:
        mock_lookup.side_effect = [
            (None, "No account found with the provided account_id."),
            (AccountData(
                account_id="ACC1001",
                full_name="Nithin Jain",
                dob="1990-05-14",
                aadhaar_last4="4321",
                pincode="400001",
                balance=1250.75,
            ), None),
        ]

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        # Try invalid account ID
        set_extract(agent, ExtractedData(account_id="ACC9999"))
        r1 = agent.next("ACC9999")
        assert agent.state.stage == AgentStage.AWAITING_ACCOUNT_ID
        assert "couldn't find" in r1["message"].lower()

        # Try valid account ID
        set_extract(agent, ExtractedData(account_id="ACC1001"))
        r2 = agent.next("ACC1001")
        assert agent.state.stage == AgentStage.AWAITING_NAME
        assert agent.state.account_id == "ACC1001"


# ---------------------------------------------------------------------------
# Test 4: Out of Order Info Handling
# ---------------------------------------------------------------------------

def test_out_of_order_info_extraction(mock_account):
    """
    Test providing Account ID, Name, and DOB all in earlier turns.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup:
        mock_lookup.return_value = (mock_account, None)

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        # Provide Account ID and Name in one message
        set_extract(agent, ExtractedData(account_id="ACC1001", full_name="Nithin Jain"))
        r1 = agent.next("My account is ACC1001 and my name is Nithin Jain")
        assert agent.state.account_id == "ACC1001"
        assert agent.state.collected_name == "Nithin Jain"
        assert agent.state.stage == AgentStage.AWAITING_SECONDARY_FACTOR

        # Provide DOB to complete verification
        set_extract(agent, ExtractedData(dob="1990-05-14"))
        r2 = agent.next("My DOB is 1990-05-14")
        assert agent.state.verified is True
        assert agent.state.stage == AgentStage.AWAITING_AMOUNT


# ---------------------------------------------------------------------------
# Test 5: Partial Payment & Remaining Balance Flow
# ---------------------------------------------------------------------------

def test_partial_payment_and_second_payment(mock_account):
    """
    Test making a partial payment, then answering 'yes' to pay the remaining balance.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup, \
         patch("agent.process_payment") as mock_pay:

        mock_lookup.return_value = (mock_account, None)
        mock_pay.return_value = PaymentResponse(success=True, transaction_id="TXN1")

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        set_extract(agent, ExtractedData(account_id="ACC1001"))
        agent.next("ACC1001")

        set_extract(agent, ExtractedData(full_name="Nithin Jain"))
        agent.next("Nithin Jain")

        set_extract(agent, ExtractedData(dob="1990-05-14"))
        agent.next("1990-05-14")

        # Pay 500 out of 1250.75
        set_extract(agent, ExtractedData(amount=500.0))
        agent.next("500")

        set_extract(agent, ExtractedData(
            card_number="4532015112830366",
            cvv="123",
            expiry_month=12,
            expiry_year=2027,
            cardholder_name="Nithin Jain",
        ))
        agent.next("card details...")

        set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
        r1 = agent.next("yes")

        assert agent.state.stage == AgentStage.ASKING_ANOTHER_PAYMENT
        assert agent.state.get_effective_balance() == 750.75
        assert "750.75" in r1["message"]

        # Accept another payment for remaining balance
        mock_pay.return_value = PaymentResponse(success=True, transaction_id="TXN2")
        set_extract(agent, ExtractedData(confirmation=True, intent="pay_full"))
        r2 = agent.next("yes, I will pay full remaining balance")

        assert agent.state.payment_amount == 750.75
        assert agent.state.stage == AgentStage.COLLECTING_CARD


# ---------------------------------------------------------------------------
# Test 6: Card Data Security Verification
# ---------------------------------------------------------------------------

def test_card_data_cleared_from_state_after_payment(mock_account):
    """
    Ensure sensitive card fields (card_number, cvv) are purged from state
    immediately after process_payment API call.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup, \
         patch("agent.process_payment") as mock_pay:

        mock_lookup.return_value = (mock_account, None)
        mock_pay.return_value = PaymentResponse(success=True, transaction_id="TXN_SEC_1")

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        set_extract(agent, ExtractedData(account_id="ACC1001"))
        agent.next("ACC1001")

        set_extract(agent, ExtractedData(full_name="Nithin Jain"))
        agent.next("Nithin Jain")

        set_extract(agent, ExtractedData(dob="1990-05-14"))
        agent.next("1990-05-14")

        set_extract(agent, ExtractedData(amount=1000.0))
        agent.next("1000")

        set_extract(agent, ExtractedData(
            card_number="4532015112830366",
            cvv="123",
            expiry_month=12,
            expiry_year=2027,
            cardholder_name="Nithin Jain",
        ))
        agent.next("card details...")

        # Before execution: card data exists temporarily
        assert agent.state.card_number == "4532015112830366"
        assert agent.state.cvv == "123"

        set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
        agent.next("yes")

        # After execution: card data MUST be cleared
        assert agent.state.card_number is None
        assert agent.state.cvv is None
        assert agent.state.masked_card == "****0366"


# ---------------------------------------------------------------------------
# Test 7: Payment Error & Fixable Retry Flow
# ---------------------------------------------------------------------------

def test_payment_error_fixable_retry(mock_account):
    """
    Test that a fixable payment error (e.g., invalid CVV / invalid card)
    prompts the user for corrected information rather than immediately failing.
    """
    agent = Agent()

    with patch("agent.lookup_account") as mock_lookup, \
         patch("agent.process_payment") as mock_pay:

        mock_lookup.return_value = (mock_account, None)

        mock_pay.side_effect = [
            PaymentResponse(
                success=False,
                error_code="invalid_cvv",
                message="The CVV is incorrect. Please provide the correct CVV for your card.",
            ),
            PaymentResponse(success=True, transaction_id="TXN_RETRY_1"),
        ]

        set_extract(agent, ExtractedData(intent="greeting"))
        agent.next("Hi")

        set_extract(agent, ExtractedData(account_id="ACC1001"))
        agent.next("ACC1001")

        set_extract(agent, ExtractedData(full_name="Nithin Jain"))
        agent.next("Nithin Jain")

        set_extract(agent, ExtractedData(dob="1990-05-14"))
        agent.next("1990-05-14")

        set_extract(agent, ExtractedData(amount=500.0))
        agent.next("500")

        set_extract(agent, ExtractedData(
            card_number="4532015112830366",
            cvv="999",
            expiry_month=12,
            expiry_year=2027,
            cardholder_name="Nithin Jain",
        ))
        agent.next("card details...")

        set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
        r1 = agent.next("yes")

        # Should prompt to retry card details
        assert agent.state.stage == AgentStage.COLLECTING_CARD
        assert "cvv" in r1["message"].lower() or "card" in r1["message"].lower()

        # Provide new card details
        set_extract(agent, ExtractedData(
            card_number="4532015112830366",
            cvv="123",
            expiry_month=12,
            expiry_year=2027,
            cardholder_name="Nithin Jain",
        ))
        agent.next("card details...")

        set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
        r2 = agent.next("yes")

        assert agent.state.stage == AgentStage.ASKING_ANOTHER_PAYMENT
        assert "TXN_RETRY_1" in r2["message"]

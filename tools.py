"""
API client for the payment collection agent.

Provides two functions:
- lookup_account(): Fetch account details by account ID
- process_payment(): Process a card payment against an account

All API interactions are handled here with proper error handling,
timeouts, and logging. Raw card data is NEVER logged.
"""

from __future__ import annotations

import logging
from typing import Any

import requests

from config import (
    LOOKUP_ACCOUNT_ENDPOINT,
    PROCESS_PAYMENT_ENDPOINT,
    API_TIMEOUT_SECONDS,
)
from models import (
    AccountData,
    CardDetails,
    PaymentMethod,
    PaymentRequest,
    PaymentResponse,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Account Lookup
# ---------------------------------------------------------------------------

def lookup_account(account_id: str) -> tuple[AccountData | None, str | None]:
    """
    Look up an account by its ID via the external API.

    Args:
        account_id: The account identifier (e.g., "ACC1001").

    Returns:
        (account_data, error_message)
        - On success: (AccountData, None)
        - On account_not_found: (None, "No account found...")
        - On network/server error: (None, "Unable to reach...")
    """
    logger.info("Looking up account: %s", account_id)

    try:
        response = requests.post(
            LOOKUP_ACCOUNT_ENDPOINT,
            json={"account_id": account_id},
            timeout=API_TIMEOUT_SECONDS,
            headers={"Content-Type": "application/json"},
        )

        if response.status_code == 200:
            data = response.json()
            account = AccountData(**data)
            logger.info(
                "Account found: %s (name: %s, balance: %.2f)",
                account.account_id,
                account.full_name,
                account.balance,
            )
            return account, None

        elif response.status_code == 404:
            error_data = response.json()
            error_msg = error_data.get(
                "message", "No account found with the provided account ID."
            )
            logger.warning("Account not found: %s — %s", account_id, error_msg)
            return None, error_msg

        else:
            logger.error(
                "Unexpected status %d from lookup API: %s",
                response.status_code,
                response.text[:200],
            )
            return None, f"Unexpected error from the server (status {response.status_code})."

    except requests.exceptions.Timeout:
        logger.error("Timeout looking up account %s", account_id)
        return None, "The account lookup service is not responding. Please try again later."

    except requests.exceptions.ConnectionError:
        logger.error("Connection error looking up account %s", account_id)
        return None, "Unable to connect to the account service. Please try again later."

    except requests.exceptions.RequestException as exc:
        logger.error("Request error looking up account %s: %s", account_id, exc)
        return None, "An error occurred while looking up your account. Please try again."

    except Exception as exc:
        logger.error("Unexpected error looking up account %s: %s", account_id, exc)
        return None, "An unexpected error occurred. Please try again."


# ---------------------------------------------------------------------------
# Payment Processing
# ---------------------------------------------------------------------------

# Map API error codes to user-friendly messages
PAYMENT_ERROR_MESSAGES: dict[str, str] = {
    "account_not_found": "The account could not be found. Please verify your account ID.",
    "invalid_amount": "The payment amount is invalid. Please provide a valid amount.",
    "insufficient_balance": (
        "The payment amount exceeds your outstanding balance. "
        "Please enter a smaller or equal amount."
    ),
    "invalid_card": "The card details are invalid. Please check and provide a valid card number.",
    "invalid_cvv": "The CVV is incorrect. Please provide the correct CVV for your card.",
    "invalid_expiry": "The card expiry date is invalid or the card has expired. Please check your card.",
}

# Error codes that the user can fix by providing corrected information
USER_FIXABLE_ERRORS: set[str] = {
    "invalid_amount",
    "insufficient_balance",
    "invalid_card",
    "invalid_cvv",
    "invalid_expiry",
}


def process_payment(
    account_id: str,
    amount: float,
    cardholder_name: str,
    card_number: str,
    cvv: str,
    expiry_month: int,
    expiry_year: int,
) -> PaymentResponse:
    """
    Process a card payment via the external API.

    SECURITY NOTE: Raw card data (card_number, cvv) is NEVER logged.
    Only masked card info appears in logs.

    Args:
        account_id: The account to pay against.
        amount: Payment amount.
        cardholder_name: Name on the card.
        card_number: Full card number (digits only).
        cvv: Card CVV.
        expiry_month: Card expiry month (1-12).
        expiry_year: Card expiry year (4-digit).

    Returns:
        PaymentResponse with success/failure details.
    """
    # Log without sensitive card data
    masked = "****" + card_number[-4:] if len(card_number) >= 4 else "****"
    logger.info(
        "Processing payment: account=%s, amount=%.2f, card=%s",
        account_id,
        amount,
        masked,
    )

    # Build the request payload
    request_payload = PaymentRequest(
        account_id=account_id,
        amount=amount,
        payment_method=PaymentMethod(
            type="card",
            card=CardDetails(
                cardholder_name=cardholder_name,
                card_number=card_number,
                cvv=cvv,
                expiry_month=expiry_month,
                expiry_year=expiry_year,
            ),
        ),
    )

    try:
        response = requests.post(
            PROCESS_PAYMENT_ENDPOINT,
            json=request_payload.model_dump(),
            timeout=API_TIMEOUT_SECONDS,
            headers={"Content-Type": "application/json"},
        )

        if response.status_code == 200:
            data = response.json()
            result = PaymentResponse(
                success=True,
                transaction_id=data.get("transaction_id"),
            )
            logger.info(
                "Payment successful: transaction_id=%s", result.transaction_id
            )
            return result

        elif response.status_code == 422:
            data = response.json()
            error_code = data.get("error_code", "unknown_error")
            user_message = PAYMENT_ERROR_MESSAGES.get(
                error_code,
                "The payment could not be processed. Please try again.",
            )
            logger.warning(
                "Payment failed: error_code=%s, card=%s", error_code, masked
            )
            return PaymentResponse(
                success=False,
                error_code=error_code,
                message=user_message,
            )

        else:
            logger.error(
                "Unexpected status %d from payment API: %s",
                response.status_code,
                response.text[:200],
            )
            return PaymentResponse(
                success=False,
                error_code="server_error",
                message="An unexpected server error occurred. Please try again later.",
            )

    except requests.exceptions.Timeout:
        logger.error("Timeout processing payment for account %s", account_id)
        return PaymentResponse(
            success=False,
            error_code="timeout",
            message="The payment service is not responding. Please try again later.",
        )

    except requests.exceptions.ConnectionError:
        logger.error("Connection error processing payment for account %s", account_id)
        return PaymentResponse(
            success=False,
            error_code="connection_error",
            message="Unable to connect to the payment service. Please try again later.",
        )

    except requests.exceptions.RequestException as exc:
        logger.error(
            "Request error processing payment for account %s: %s", account_id, exc
        )
        return PaymentResponse(
            success=False,
            error_code="request_error",
            message="An error occurred while processing your payment. Please try again.",
        )

    except Exception as exc:
        logger.error(
            "Unexpected error processing payment for account %s: %s", account_id, exc
        )
        return PaymentResponse(
            success=False,
            error_code="unexpected_error",
            message="An unexpected error occurred. Please try again.",
        )


def is_user_fixable_error(error_code: str | None) -> bool:
    """
    Check if a payment error is something the user can fix
    (e.g., wrong card details) vs. a terminal system error.
    """
    if error_code is None:
        return False
    return error_code in USER_FIXABLE_ERRORS

"""
Deterministic validators for the payment collection agent.

All validation logic is pure Python — no LLM involvement.
These functions enforce security-critical checks for identity verification,
payment amounts, and card details.
"""

from __future__ import annotations

import re
from datetime import date, datetime


# ---------------------------------------------------------------------------
# Account ID
# ---------------------------------------------------------------------------

def validate_account_id(account_id: str) -> tuple[bool, str]:
    """
    Validate that the account ID matches the expected format: ACC followed by digits.

    Returns:
        (is_valid, error_message)
    """
    if not account_id:
        return False, "Account ID cannot be empty."

    # Normalize: strip whitespace, uppercase
    normalized = account_id.strip().upper().replace(" ", "")

    if not re.match(r"^ACC\d{4}$", normalized):
        return False, "Account ID must be in the format ACC followed by 4 digits (e.g., ACC....)."

    return True, ""


def normalize_account_id(account_id: str) -> str:
    """Normalize account ID to uppercase with no spaces."""
    return account_id.strip().upper().replace(" ", "")


# ---------------------------------------------------------------------------
# Name Matching
# ---------------------------------------------------------------------------

def validate_name(provided: str, stored: str) -> bool:
    """
    Exact case-sensitive name match with basic whitespace normalization.

    - Trims leading/trailing whitespace
    - Collapses multiple internal spaces to single space
    - Case-sensitive comparison (assignment requirement)

    The LLM extraction layer handles proper capitalization of names,
    so the comparison here is strict by design.
    """
    if not provided or not stored:
        return False

    normalized_provided = " ".join(provided.strip().split())
    normalized_stored = " ".join(stored.strip().split())

    return normalized_provided == normalized_stored


# ---------------------------------------------------------------------------
# Date of Birth
# ---------------------------------------------------------------------------

def validate_dob(provided: str, stored: str) -> bool:
    """
    Compare provided DOB against stored DOB.

    Both should be in YYYY-MM-DD format after LLM normalization.
    Also validates that the date is a real date (handles leap years).
    """
    if not provided or not stored:
        return False

    provided_normalized = provided.strip()
    stored_normalized = stored.strip()

    # Verify the provided date is a real date
    try:
        datetime.strptime(provided_normalized, "%Y-%m-%d")
    except ValueError:
        return False

    return provided_normalized == stored_normalized


def is_valid_date(date_str: str) -> bool:
    """Check if a date string (YYYY-MM-DD) represents a real calendar date."""
    try:
        datetime.strptime(date_str.strip(), "%Y-%m-%d")
        return True
    except (ValueError, AttributeError):
        return False


# ---------------------------------------------------------------------------
# Aadhaar Last 4
# ---------------------------------------------------------------------------

def validate_aadhaar(provided: str, stored: str) -> bool:
    """
    Compare last 4 digits of Aadhaar.
    Both should be exactly 4 digits.
    """
    if not provided or not stored:
        return False

    provided_clean = provided.strip()
    stored_clean = stored.strip()

    if not re.match(r"^\d{4}$", provided_clean):
        return False

    return provided_clean == stored_clean


# ---------------------------------------------------------------------------
# Pincode
# ---------------------------------------------------------------------------

def validate_pincode(provided: str, stored: str) -> bool:
    """
    Compare 6-digit Indian postal pincode.
    """
    if not provided or not stored:
        return False

    provided_clean = provided.strip()
    stored_clean = stored.strip()

    if not re.match(r"^\d{6}$", provided_clean):
        return False

    return provided_clean == stored_clean


# ---------------------------------------------------------------------------
# Payment Amount
# ---------------------------------------------------------------------------

def validate_amount(amount: float | None, balance: float) -> tuple[bool, str]:
    """
    Validate payment amount against business rules.

    Rules:
    - Must be a positive number
    - Must have at most 2 decimal places
    - Must not exceed outstanding balance

    Returns:
        (is_valid, error_message)
    """
    if amount is None:
        return False, "No payment amount provided."

    if amount <= 0:
        return False, "Payment amount must be greater than zero."

    # Check decimal places: multiply by 100, check if it's close to an integer
    if round(amount * 100) != round(amount * 100, 0):
        return False, "Payment amount cannot have more than 2 decimal places."

    # More robust decimal check using string representation
    amount_str = f"{amount:.10f}".rstrip("0")
    if "." in amount_str:
        decimal_part = amount_str.split(".")[1]
        if len(decimal_part) > 2:
            return False, "Payment amount cannot have more than 2 decimal places."

    if amount > balance:
        return (
            False,
            f"Payment amount (₹{amount:,.2f}) exceeds outstanding balance (₹{balance:,.2f}).",
        )

    return True, ""


# ---------------------------------------------------------------------------
# Card Number (Luhn Algorithm)
# ---------------------------------------------------------------------------

def luhn_check(card_number: str) -> bool:
    """
    Validate a card number using the Luhn algorithm.

    The card number must contain only digits (no spaces or dashes).
    """
    if not card_number or not card_number.isdigit():
        return False

    digits = [int(d) for d in card_number]
    digits.reverse()

    total = 0
    for i, digit in enumerate(digits):
        if i % 2 == 1:
            doubled = digit * 2
            if doubled > 9:
                doubled -= 9
            total += doubled
        else:
            total += digit

    return total % 10 == 0


def validate_card_number(card_number: str) -> tuple[bool, str]:
    """
    Validate a card number.

    Rules:
    - Must contain only digits (spaces/dashes removed beforehand)
    - Must be 13–19 digits long (standard card lengths)
    - Must pass the Luhn check
    - Must not be masked (no asterisks)

    Returns:
        (is_valid, error_message)
    """
    if not card_number:
        return False, "Card number cannot be empty."

    # Remove any remaining spaces or dashes
    cleaned = card_number.replace(" ", "").replace("-", "")

    if "*" in cleaned:
        return False, "Card number must not be masked."

    if not cleaned.isdigit():
        return False, "Card number must contain only digits."

    if len(cleaned) < 13 or len(cleaned) > 19:
        return False, "Card number must be between 13 and 19 digits."

    if not luhn_check(cleaned):
        return False, "Card number is invalid (failed Luhn check)."

    return True, ""


def normalize_card_number(card_number: str) -> str:
    """Remove spaces and dashes from a card number."""
    return card_number.replace(" ", "").replace("-", "")


def is_amex(card_number: str) -> bool:
    """Check if a card number is American Express (starts with 34 or 37)."""
    cleaned = normalize_card_number(card_number)
    return cleaned.startswith("34") or cleaned.startswith("37")


# ---------------------------------------------------------------------------
# CVV
# ---------------------------------------------------------------------------

def validate_cvv(cvv: str, card_number: str = "") -> tuple[bool, str]:
    """
    Validate CVV.

    Rules:
    - 3 digits for most cards
    - 4 digits for American Express (starts with 34 or 37)

    Returns:
        (is_valid, error_message)
    """
    if not cvv:
        return False, "CVV cannot be empty."

    if not cvv.isdigit():
        return False, "CVV must contain only digits."

    expected_length = 4 if is_amex(card_number) else 3

    if len(cvv) != expected_length:
        if expected_length == 4:
            return False, "American Express cards require a 4-digit CVV."
        return False, "CVV must be exactly 3 digits."

    return True, ""


# ---------------------------------------------------------------------------
# Expiry Date
# ---------------------------------------------------------------------------

def validate_expiry(month: int | None, year: int | None) -> tuple[bool, str]:
    """
    Validate card expiry month and year.

    Rules:
    - Month must be 1–12
    - Year must be a valid 4-digit year
    - Card must not be expired (compared to current date)

    Returns:
        (is_valid, error_message)
    """
    if month is None or year is None:
        return False, "Expiry month and year are required."

    if not isinstance(month, int) or not isinstance(year, int):
        return False, "Expiry month and year must be integers."

    if month < 1 or month > 12:
        return False, "Expiry month must be between 1 and 12."

    if year < 2000 or year > 2100:
        return False, "Expiry year appears invalid."

    # A card expires at the END of the expiry month.
    # So a card with expiry 08/2026 is valid through all of August 2026.
    today = date.today()
    if year < today.year or (year == today.year and month < today.month):
        return False, "This card has expired."

    return True, ""


# ---------------------------------------------------------------------------
# Mask card number for display
# ---------------------------------------------------------------------------

def mask_card_number(card_number: str) -> str:
    """
    Mask a card number for safe display, showing only the last 4 digits.
    Example: '4532015112830366' -> '****0366'
    """
    cleaned = normalize_card_number(card_number)
    if len(cleaned) < 4:
        return "****"
    return "****" + cleaned[-4:]

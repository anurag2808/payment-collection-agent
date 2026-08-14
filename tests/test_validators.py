"""
Unit tests for all deterministic validators.

Tests cover:
- Account ID format
- Name matching (case-sensitive, whitespace normalization)
- DOB validation (including leap year edge case)
- Aadhaar last 4 digits
- Pincode
- Payment amount bounds and decimal places
- Card number (Luhn algorithm)
- CVV (3-digit standard, 4-digit Amex)
- Expiry date (valid, expired, edge cases)
- Utility functions (masking, normalization)
"""

import sys
import os
from datetime import date
from unittest.mock import patch

import pytest

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from validators import (
    validate_account_id,
    normalize_account_id,
    validate_name,
    validate_dob,
    is_valid_date,
    validate_aadhaar,
    validate_pincode,
    validate_amount,
    luhn_check,
    validate_card_number,
    normalize_card_number,
    is_amex,
    validate_cvv,
    validate_expiry,
    mask_card_number,
)


# ===========================================================================
# Account ID Tests
# ===========================================================================

class TestAccountID:
    """Tests for account ID validation and normalization."""

    def test_valid_account_id(self):
        assert validate_account_id("ACC1001") == (True, "")

    def test_valid_lowercase(self):
        assert validate_account_id("acc1001") == (True, "")

    def test_valid_with_spaces(self):
        assert validate_account_id("ACC 1001") == (True, "")

    def test_valid_with_leading_trailing_spaces(self):
        assert validate_account_id("  ACC1001  ") == (True, "")

    def test_invalid_empty(self):
        is_valid, msg = validate_account_id("")
        assert not is_valid

    def test_invalid_no_prefix(self):
        is_valid, msg = validate_account_id("1001")
        assert not is_valid

    def test_invalid_wrong_prefix(self):
        is_valid, msg = validate_account_id("ACT1001")
        assert not is_valid

    def test_invalid_too_few_digits(self):
        is_valid, msg = validate_account_id("ACC10")
        assert not is_valid

    def test_invalid_too_many_digits(self):
        is_valid, msg = validate_account_id("ACC10012")
        assert not is_valid

    def test_normalize(self):
        assert normalize_account_id("acc 1001") == "ACC1001"
        assert normalize_account_id("  ACC1002  ") == "ACC1002"


# ===========================================================================
# Name Matching Tests
# ===========================================================================

class TestNameMatching:
    """Tests for strict case-sensitive name matching."""

    def test_exact_match(self):
        assert validate_name("Nithin Jain", "Nithin Jain") is True

    def test_case_mismatch_fails(self):
        """Assignment explicitly requires strict case-sensitive matching."""
        assert validate_name("nithin jain", "Nithin Jain") is False

    def test_partial_name_fails(self):
        assert validate_name("Nithin", "Nithin Jain") is False

    def test_extra_whitespace_normalized(self):
        """Internal extra spaces are collapsed to single space."""
        assert validate_name("Nithin  Jain", "Nithin Jain") is True

    def test_leading_trailing_whitespace_trimmed(self):
        assert validate_name("  Nithin Jain  ", "Nithin Jain") is True

    def test_completely_different_name(self):
        assert validate_name("Rahul Mehta", "Nithin Jain") is False

    def test_long_name(self):
        """Test with ACC1002's long name."""
        name = "Rajarajeswari Balasubramaniam"
        assert validate_name(name, name) is True

    def test_empty_provided(self):
        assert validate_name("", "Nithin Jain") is False

    def test_empty_stored(self):
        assert validate_name("Nithin Jain", "") is False

    def test_both_empty(self):
        assert validate_name("", "") is False

    def test_none_values(self):
        assert validate_name(None, "Nithin Jain") is False
        assert validate_name("Nithin Jain", None) is False


# ===========================================================================
# DOB Validation Tests
# ===========================================================================

class TestDOBValidation:
    """Tests for date of birth matching, including leap year edge cases."""

    def test_exact_match(self):
        assert validate_dob("1990-05-14", "1990-05-14") is True

    def test_mismatch(self):
        assert validate_dob("1990-05-15", "1990-05-14") is False

    def test_leap_year_valid(self):
        """ACC1004 has DOB 1988-02-29 — 1988 is a leap year."""
        assert validate_dob("1988-02-29", "1988-02-29") is True

    def test_leap_year_invalid_date(self):
        """1987 is NOT a leap year, so Feb 29 doesn't exist."""
        assert validate_dob("1987-02-29", "1988-02-29") is False

    def test_non_leap_year_feb_29_fails(self):
        """2023 is not a leap year."""
        assert validate_dob("2023-02-29", "2023-02-29") is False

    def test_empty_provided(self):
        assert validate_dob("", "1990-05-14") is False

    def test_none_provided(self):
        assert validate_dob(None, "1990-05-14") is False

    def test_is_valid_date_normal(self):
        assert is_valid_date("1990-05-14") is True

    def test_is_valid_date_leap_year(self):
        assert is_valid_date("1988-02-29") is True
        assert is_valid_date("2000-02-29") is True  # Divisible by 400

    def test_is_valid_date_invalid(self):
        assert is_valid_date("1990-13-01") is False  # Month 13
        assert is_valid_date("1990-02-30") is False  # Feb 30
        assert is_valid_date("not-a-date") is False

    def test_is_valid_date_none(self):
        assert is_valid_date(None) is False


# ===========================================================================
# Aadhaar Last 4 Tests
# ===========================================================================

class TestAadhaarValidation:
    """Tests for Aadhaar last-4-digit matching."""

    def test_exact_match(self):
        assert validate_aadhaar("4321", "4321") is True

    def test_mismatch(self):
        assert validate_aadhaar("1234", "4321") is False

    def test_too_few_digits(self):
        assert validate_aadhaar("432", "4321") is False

    def test_too_many_digits(self):
        assert validate_aadhaar("43210", "4321") is False

    def test_non_numeric(self):
        assert validate_aadhaar("abcd", "4321") is False

    def test_empty(self):
        assert validate_aadhaar("", "4321") is False

    def test_none(self):
        assert validate_aadhaar(None, "4321") is False

    def test_with_whitespace(self):
        assert validate_aadhaar(" 4321 ", "4321") is True


# ===========================================================================
# Pincode Tests
# ===========================================================================

class TestPincodeValidation:
    """Tests for Indian postal pincode matching."""

    def test_exact_match(self):
        assert validate_pincode("400001", "400001") is True

    def test_mismatch(self):
        assert validate_pincode("400002", "400001") is False

    def test_too_few_digits(self):
        assert validate_pincode("40001", "400001") is False

    def test_too_many_digits(self):
        assert validate_pincode("4000010", "400001") is False

    def test_non_numeric(self):
        assert validate_pincode("40000a", "400001") is False

    def test_empty(self):
        assert validate_pincode("", "400001") is False

    def test_none(self):
        assert validate_pincode(None, "400001") is False

    def test_with_whitespace(self):
        assert validate_pincode(" 400001 ", "400001") is True


# ===========================================================================
# Payment Amount Tests
# ===========================================================================

class TestAmountValidation:
    """Tests for payment amount validation."""

    def test_valid_amount(self):
        assert validate_amount(500.00, 1250.75) == (True, "")

    def test_valid_full_balance(self):
        assert validate_amount(1250.75, 1250.75) == (True, "")

    def test_valid_small_amount(self):
        assert validate_amount(0.01, 1250.75) == (True, "")

    def test_zero_amount(self):
        is_valid, msg = validate_amount(0, 1250.75)
        assert not is_valid
        assert "greater than zero" in msg

    def test_negative_amount(self):
        is_valid, msg = validate_amount(-100, 1250.75)
        assert not is_valid

    def test_exceeds_balance(self):
        is_valid, msg = validate_amount(2000, 1250.75)
        assert not is_valid
        assert "exceeds" in msg

    def test_none_amount(self):
        is_valid, msg = validate_amount(None, 1250.75)
        assert not is_valid

    def test_two_decimal_places_valid(self):
        assert validate_amount(100.50, 1250.75) == (True, "")
        assert validate_amount(100.99, 1250.75) == (True, "")

    def test_integer_amount_valid(self):
        assert validate_amount(1000, 1250.75) == (True, "")


# ===========================================================================
# Luhn Algorithm Tests
# ===========================================================================

class TestLuhnCheck:
    """Tests for the Luhn algorithm implementation."""

    def test_valid_visa(self):
        """Known valid Visa test number."""
        assert luhn_check("4532015112830366") is True

    def test_valid_mastercard(self):
        """Known valid Mastercard test number."""
        assert luhn_check("5425233430109903") is True

    def test_valid_amex(self):
        """Known valid Amex test number."""
        assert luhn_check("374245455400126") is True

    def test_invalid_number(self):
        assert luhn_check("4532015112830367") is False

    def test_all_zeros(self):
        assert luhn_check("0000000000000000") is True  # Luhn-valid

    def test_single_digit(self):
        assert luhn_check("0") is True

    def test_empty(self):
        assert luhn_check("") is False

    def test_non_numeric(self):
        assert luhn_check("abcdefgh") is False

    def test_none(self):
        assert luhn_check(None) is False


# ===========================================================================
# Card Number Validation Tests
# ===========================================================================

class TestCardNumberValidation:
    """Tests for full card number validation."""

    def test_valid_card(self):
        assert validate_card_number("4532015112830366") == (True, "")

    def test_valid_with_spaces(self):
        assert validate_card_number("4532 0151 1283 0366") == (True, "")

    def test_valid_with_dashes(self):
        assert validate_card_number("4532-0151-1283-0366") == (True, "")

    def test_invalid_luhn(self):
        is_valid, msg = validate_card_number("4532015112830367")
        assert not is_valid
        assert "Luhn" in msg

    def test_too_short(self):
        is_valid, msg = validate_card_number("123456789012")
        assert not is_valid

    def test_too_long(self):
        is_valid, msg = validate_card_number("12345678901234567890")
        assert not is_valid

    def test_masked_rejected(self):
        is_valid, msg = validate_card_number("****0366")
        assert not is_valid
        assert "masked" in msg

    def test_empty(self):
        is_valid, msg = validate_card_number("")
        assert not is_valid

    def test_non_numeric(self):
        is_valid, msg = validate_card_number("abcdefghijklmnop")
        assert not is_valid

    def test_normalize(self):
        assert normalize_card_number("4532 0151 1283 0366") == "4532015112830366"
        assert normalize_card_number("4532-0151-1283-0366") == "4532015112830366"

    def test_is_amex(self):
        assert is_amex("374245455400126") is True  # Starts with 37
        assert is_amex("344245455400126") is True  # Starts with 34
        assert is_amex("4532015112830366") is False  # Visa


# ===========================================================================
# CVV Validation Tests
# ===========================================================================

class TestCVVValidation:
    """Tests for CVV validation including Amex (4-digit) handling."""

    def test_valid_3_digit(self):
        assert validate_cvv("123") == (True, "")

    def test_valid_3_digit_with_visa(self):
        assert validate_cvv("123", "4532015112830366") == (True, "")

    def test_valid_4_digit_amex(self):
        assert validate_cvv("1234", "374245455400126") == (True, "")

    def test_3_digit_for_amex_fails(self):
        is_valid, msg = validate_cvv("123", "374245455400126")
        assert not is_valid
        assert "4-digit" in msg

    def test_4_digit_for_visa_fails(self):
        is_valid, msg = validate_cvv("1234", "4532015112830366")
        assert not is_valid
        assert "3 digits" in msg

    def test_too_short(self):
        is_valid, msg = validate_cvv("12")
        assert not is_valid

    def test_non_numeric(self):
        is_valid, msg = validate_cvv("abc")
        assert not is_valid

    def test_empty(self):
        is_valid, msg = validate_cvv("")
        assert not is_valid


# ===========================================================================
# Expiry Date Tests
# ===========================================================================

class TestExpiryValidation:
    """Tests for card expiry validation."""

    def test_valid_future_date(self):
        """A card expiring in December 2027 should be valid."""
        is_valid, _ = validate_expiry(12, 2027)
        assert is_valid

    def test_valid_current_month(self):
        """Card expiring in the current month is still valid."""
        today = date.today()
        is_valid, _ = validate_expiry(today.month, today.year)
        assert is_valid

    def test_expired_last_month(self):
        """Card that expired last month should be invalid."""
        today = date.today()
        if today.month == 1:
            exp_month, exp_year = 12, today.year - 1
        else:
            exp_month, exp_year = today.month - 1, today.year
        is_valid, msg = validate_expiry(exp_month, exp_year)
        assert not is_valid
        assert "expired" in msg

    def test_expired_last_year(self):
        today = date.today()
        is_valid, msg = validate_expiry(today.month, today.year - 1)
        assert not is_valid

    def test_invalid_month_zero(self):
        is_valid, msg = validate_expiry(0, 2027)
        assert not is_valid
        assert "month" in msg.lower()

    def test_invalid_month_13(self):
        is_valid, msg = validate_expiry(13, 2027)
        assert not is_valid

    def test_none_month(self):
        is_valid, msg = validate_expiry(None, 2027)
        assert not is_valid

    def test_none_year(self):
        is_valid, msg = validate_expiry(12, None)
        assert not is_valid

    def test_unreasonable_year(self):
        is_valid, msg = validate_expiry(12, 1999)
        assert not is_valid


# ===========================================================================
# Mask Card Number Tests
# ===========================================================================

class TestMaskCardNumber:
    """Tests for card number masking utility."""

    def test_mask_full_number(self):
        assert mask_card_number("4532015112830366") == "****0366"

    def test_mask_with_spaces(self):
        assert mask_card_number("4532 0151 1283 0366") == "****0366"

    def test_mask_short_number(self):
        assert mask_card_number("123") == "****"

    def test_mask_exactly_4(self):
        assert mask_card_number("1234") == "****1234"


# ===========================================================================
# Integration-style: Sample Account Validation Scenarios
# ===========================================================================

class TestSampleAccountScenarios:
    """
    Tests using the sample accounts from the assignment to verify
    the validators work together correctly.
    """

    def test_acc1001_nithin_jain(self):
        """ACC1001: Nithin Jain, DOB 1990-05-14, Aadhaar 4321, Pincode 400001"""
        assert validate_name("Nithin Jain", "Nithin Jain") is True
        assert validate_dob("1990-05-14", "1990-05-14") is True
        assert validate_aadhaar("4321", "4321") is True
        assert validate_pincode("400001", "400001") is True

    def test_acc1002_long_name(self):
        """ACC1002: Rajarajeswari Balasubramaniam"""
        name = "Rajarajeswari Balasubramaniam"
        assert validate_name(name, name) is True
        assert validate_dob("1985-11-23", "1985-11-23") is True
        assert validate_aadhaar("9876", "9876") is True

    def test_acc1003_priya_agarwal(self):
        """ACC1003: Priya Agarwal, balance ₹0"""
        assert validate_name("Priya Agarwal", "Priya Agarwal") is True
        assert validate_amount(100, 0) != (True, "")  # Can't pay on zero balance

    def test_acc1004_leap_year_dob(self):
        """ACC1004: Rahul Mehta, DOB 1988-02-29 (leap year)"""
        assert validate_name("Rahul Mehta", "Rahul Mehta") is True
        assert validate_dob("1988-02-29", "1988-02-29") is True
        assert is_valid_date("1988-02-29") is True

    def test_verification_requires_name_plus_secondary(self):
        """
        Name alone is not sufficient — need at least one secondary factor.
        This test verifies the validator functions work correctly for
        building the verification logic.
        """
        # Name matches
        assert validate_name("Nithin Jain", "Nithin Jain") is True
        # Wrong secondary factors
        assert validate_dob("1990-05-15", "1990-05-14") is False
        assert validate_aadhaar("0000", "4321") is False
        assert validate_pincode("000000", "400001") is False

"""
Pydantic models for all data structures used by the payment collection agent.

Covers:
- LLM extraction output
- Account data from API
- Payment request/response
- Verification results
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# LLM Extraction Schema
# ---------------------------------------------------------------------------

class ExtractedData(BaseModel):
    """
    Schema for structured data extracted from a user's conversational message.
    All fields are optional — the LLM fills in only what the user provided.
    """

    account_id: str | None = Field(
        default=None,
        description="Account ID extracted from user message, e.g. 'ACC1001'",
    )
    full_name: str | None = Field(
        default=None,
        description="Full name with proper capitalization, e.g. 'Nithin Jain'",
    )
    dob: str | None = Field(
        default=None,
        description="Date of birth in YYYY-MM-DD format, e.g. '1990-05-14'",
    )
    aadhaar_last4: str | None = Field(
        default=None,
        description="Last 4 digits of Aadhaar number, e.g. '4321'",
    )
    pincode: str | None = Field(
        default=None,
        description="6-digit Indian postal pincode, e.g. '400001'",
    )
    amount: float | None = Field(
        default=None,
        description="Payment amount as a number, e.g. 1000.00",
    )
    card_number: str | None = Field(
        default=None,
        description="Card number with no spaces or dashes, e.g. '4532015112830366'",
    )
    cvv: str | None = Field(
        default=None,
        description="CVV as a string of digits, e.g. '123'",
    )
    expiry_month: int | None = Field(
        default=None,
        description="Card expiry month (1-12), e.g. 12",
    )
    expiry_year: int | None = Field(
        default=None,
        description="Card expiry year (4-digit), e.g. 2027",
    )
    cardholder_name: str | None = Field(
        default=None,
        description="Cardholder name as printed on card, e.g. 'Nithin Jain'",
    )
    confirmation: bool | None = Field(
        default=None,
        description="Whether the user confirmed (True) or declined (False) a payment",
    )
    intent: str | None = Field(
        default=None,
        description=(
            "User's intent: 'pay', 'pay_full', 'cancel', 'greeting', "
            "'provide_info', 'confirm', 'decline', 'another_payment', 'unknown'"
        ),
    )


class LLMResponse(BaseModel):
    """Combined output from a single LLM call: extracted data + response message."""

    extracted: ExtractedData = Field(default_factory=ExtractedData)
    message: str = Field(
        default="",
        description="Conversational response message to show the user",
    )


# ---------------------------------------------------------------------------
# Account Data (from /api/lookup-account)
# ---------------------------------------------------------------------------

class AccountData(BaseModel):
    """Account information returned by the lookup API."""

    account_id: str
    full_name: str
    dob: str
    aadhaar_last4: str
    pincode: str
    balance: float


# ---------------------------------------------------------------------------
# Payment Structures (for /api/process-payment)
# ---------------------------------------------------------------------------

class CardDetails(BaseModel):
    """Card details for payment processing."""

    cardholder_name: str
    card_number: str
    cvv: str
    expiry_month: int
    expiry_year: int


class PaymentMethod(BaseModel):
    """Payment method wrapper."""

    type: str = "card"
    card: CardDetails


class PaymentRequest(BaseModel):
    """Full request body for the process-payment API."""

    account_id: str
    amount: float
    payment_method: PaymentMethod


class PaymentResponse(BaseModel):
    """Response from the process-payment API."""

    success: bool
    transaction_id: str | None = None
    error_code: str | None = None
    message: str | None = None


# ---------------------------------------------------------------------------
# Verification Result
# ---------------------------------------------------------------------------

class VerificationResult(BaseModel):
    """Result of the identity verification check."""

    verified: bool
    reason: str | None = Field(
        default=None,
        description=(
            "Reason for failure: 'name_mismatch', "
            "'secondary_factor_mismatch', or None on success"
        ),
    )

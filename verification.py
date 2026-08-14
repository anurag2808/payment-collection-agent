"""
Identity verification engine for the payment collection agent.

Implements the strict verification rule:
    Full name MUST match exactly (case-sensitive)
    AND at least ONE of:
        - Date of birth
        - Aadhaar last 4 digits
        - Pincode
    must also match.

ALL comparisons are deterministic Python — the LLM is NEVER involved
in verification decisions.

SECURITY:
- Never reveals which field failed or what the correct value is.
- Returns only verified=True/False and a generic reason category.
"""

from __future__ import annotations

import logging

from config import MAX_VERIFICATION_ATTEMPTS
from models import AccountData, VerificationResult
from state import ConversationState, AgentStage
from validators import (
    validate_name,
    validate_dob,
    validate_aadhaar,
    validate_pincode,
)

logger = logging.getLogger(__name__)


def verify_identity(state: ConversationState) -> VerificationResult:
    """
    Attempt to verify the user's identity against stored account data.

    Verification passes when:
        name_matches AND (dob_matches OR aadhaar_matches OR pincode_matches)

    This function:
    1. Checks if we have enough data to attempt verification
    2. Performs strict comparisons using deterministic validators
    3. Updates the state's verification attempt counter
    4. Returns a VerificationResult (never reveals specifics to user)

    Args:
        state: The current conversation state containing collected
               user data and the account data from the API.

    Returns:
        VerificationResult with verified=True/False and optional reason.
    """
    account = state.account_data

    if account is None:
        logger.error("verify_identity called without account data")
        return VerificationResult(
            verified=False,
            reason="no_account_data",
        )

    if state.collected_name is None:
        logger.debug("Cannot verify: name not yet provided")
        return VerificationResult(
            verified=False,
            reason="missing_name",
        )

    if not state.has_secondary_factor():
        logger.debug("Cannot verify: no secondary factor provided")
        return VerificationResult(
            verified=False,
            reason="missing_secondary_factor",
        )

    # --- Increment attempt counter ---
    state.verification_attempts += 1
    logger.info(
        "Verification attempt %d/%d for account %s",
        state.verification_attempts,
        MAX_VERIFICATION_ATTEMPTS,
        state.account_id,
    )

    # --- Step 1: Check full name (required, exact case-sensitive match) ---
    name_matches = validate_name(state.collected_name, account.full_name)
    logger.debug(
        "Name check: provided='%s' → %s",
        state.collected_name,
        "MATCH" if name_matches else "MISMATCH",
    )

    if not name_matches:
        return _handle_failure(state, "name_mismatch")

    # --- Step 2: Check secondary factors (at least one must match) ---
    secondary_match = False
    matched_factor = None

    if state.collected_dob is not None:
        if validate_dob(state.collected_dob, account.dob):
            secondary_match = True
            matched_factor = "dob"
        else:
            logger.debug("DOB check: MISMATCH")

    if not secondary_match and state.collected_aadhaar is not None:
        if validate_aadhaar(state.collected_aadhaar, account.aadhaar_last4):
            secondary_match = True
            matched_factor = "aadhaar"
        else:
            logger.debug("Aadhaar check: MISMATCH")

    if not secondary_match and state.collected_pincode is not None:
        if validate_pincode(state.collected_pincode, account.pincode):
            secondary_match = True
            matched_factor = "pincode"
        else:
            logger.debug("Pincode check: MISMATCH")

    if secondary_match:
        # --- Verification SUCCESS ---
        state.verified = True
        logger.info(
            "Identity VERIFIED for account %s (factor: %s)",
            state.account_id,
            matched_factor,
        )
        return VerificationResult(verified=True)
    else:
        return _handle_failure(state, "secondary_factor_mismatch")


def _handle_failure(
    state: ConversationState,
    reason: str,
) -> VerificationResult:
    """
    Handle a verification failure.

    Checks if the maximum number of attempts has been exceeded.
    If so, transitions to VERIFICATION_FAILED.

    SECURITY: The reason is for internal logging only — the user
    should never see specific failure reasons like "name_mismatch"
    or "secondary_factor_mismatch".
    """
    attempts_remaining = MAX_VERIFICATION_ATTEMPTS - state.verification_attempts

    logger.warning(
        "Verification FAILED for account %s (reason: %s, attempts remaining: %d)",
        state.account_id,
        reason,
        attempts_remaining,
    )

    if state.verification_attempts >= MAX_VERIFICATION_ATTEMPTS:
        logger.warning(
            "Max verification attempts (%d) reached for account %s — locking out",
            MAX_VERIFICATION_ATTEMPTS,
            state.account_id,
        )
        return VerificationResult(
            verified=False,
            reason="max_attempts_exceeded",
        )

    return VerificationResult(
        verified=False,
        reason=reason,
    )


def has_attempts_remaining(state: ConversationState) -> bool:
    """Check if the user has verification attempts remaining."""
    return state.verification_attempts < MAX_VERIFICATION_ATTEMPTS


def get_attempts_remaining(state: ConversationState) -> int:
    """Get the number of verification attempts remaining."""
    return max(0, MAX_VERIFICATION_ATTEMPTS - state.verification_attempts)


def get_user_friendly_failure_message(result: VerificationResult, state: ConversationState) -> str:
    """
    Generate a user-friendly failure message that does NOT reveal
    which specific field was wrong or what the correct value is.

    This is the ONLY message the user should see on verification failure.
    """
    if result.reason == "max_attempts_exceeded":
        return (
            "I'm unable to verify your identity after multiple attempts. "
            "For security reasons, I cannot proceed with this payment. "
            "Please contact customer support for assistance."
        )

    remaining = get_attempts_remaining(state)

    if remaining == 1:
        return (
            "The information provided does not match our records. "
            "You have 1 attempt remaining. "
            "Please carefully provide your full name and one of: "
            "date of birth, Aadhaar last 4 digits, or pincode."
        )

    return (
        "The information provided does not match our records. "
        f"You have {remaining} attempts remaining. "
        "Please try again with your full name and one of: "
        "date of birth, Aadhaar last 4 digits, or pincode."
    )

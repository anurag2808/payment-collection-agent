# Technical Architecture & Design Document: Payment Collection Agent

## Executive Summary

The **Prodigal Payment Collection Agent** is a production-grade conversational AI system designed to conduct secure, auditable, and user-friendly payment collection conversations. 

The core architectural principle of this system is **Strict Responsibility Decoupling**:
- **Large Language Models (LLM)**: Used *strictly* for natural language extraction of structured data and generating polite, contextual conversational responses.
- **Deterministic Python Logic**: Controls all security-sensitive operations, state machine transitions, identity verification rules, validation algorithms (e.g., Luhn check), and API integration.

This design guarantees that the LLM can *never* hallucinate a security verification pass, skip a mandatory step, leak stored customer data, or store sensitive credit card information.

---

## 1. System Architecture & High-Level Flow

```
                               ┌──────────────────────────┐
                               │   Customer User Input    │
                               └────────────┬─────────────┘
                                            │
                                            ▼
                               ┌──────────────────────────┐
                               │   LLM Extractor Layer    │
                               │  (Gemini / Fallbacks)    │
                               └────────────┬─────────────┘
                                            │ (Extracted JSON Data)
                                            ▼
                               ┌──────────────────────────┐
                               │ Pure Deterministic Engine │
                               │  - Pydantic Validation   │
                               │  - Verification Engine   │
                               │  - State Machine Transition
                               └────────────┬─────────────┘
                                            │
                                            ▼
                               ┌──────────────────────────┐
                               │    External Backend API  │
                               │  - lookup-account        │
                               │  - process-payment       │
                               └────────────┬─────────────┘
                                            │
                                            ▼
                               ┌──────────────────────────┐
                               │ Conversational Response  │
                               │ (Card Data Scrubbed)     │
                               └──────────────────────────┘
```

---

## 2. Explicit State Machine Design (`state.py`)

The agent is driven by an explicit enum-based state machine containing **16 defined states**. Transitions are validated against a strict allowed-transition map (`VALID_TRANSITIONS`).

```
[GREETING]
   │
   ▼
[AWAITING_ACCOUNT_ID] ──(API Lookup)──► [LOOKING_UP_ACCOUNT]
                                                │
                                                ▼
                                         [AWAITING_NAME]
                                                │
                                                ▼
                                  [AWAITING_SECONDARY_FACTOR]
                                                │
                          ┌─────────────────────┴─────────────────────┐
                          │                                           │
                (Verification Passed)                        (Verification Failed)
                          │                                           │
                          ▼                                           ▼
                  [SHOWING_BALANCE]                         [VERIFICATION_FAILED]
                          │                                           │
                          ▼                                           ▼
                  [AWAITING_AMOUNT]                                [CLOSED]
                          │
                          ▼
                  [COLLECTING_CARD]
                          │
                          ▼
                 [CONFIRMING_PAYMENT]
                          │
            ┌─────────────┴─────────────┐
        (Confirmed)                 (Declined)
            │                           │
            ▼                           ▼
   [PROCESSING_PAYMENT]             [CLOSED]
            │
     ┌──────┴──────┐
  (Success)     (Failed)
     │             │
     ▼             ▼
[PAYMENT_SUCCESS] [PAYMENT_FAILED] ──► (Retry Card / Amount if attempts remain)
     │
  (Balance > 0?)
  ├── Yes ──► [ASKING_ANOTHER_PAYMENT]
  └── No  ──► [CLOSED]
```

### Key State Guarantee
Out-of-order data submission (e.g., customer providing Account ID and Name in the very first turn) is handled safely: the data is stored immediately, but the state machine enforces that mandatory identity verification steps occur before balance disclosure or payment collection.

---

## 3. Strict Identity Verification Engine (`verification.py`)

Identity verification is performed using **100% deterministic Python code**. The LLM is never permitted to make verification decisions.

### Verification Rule
Verification succeeds if and only if:
$$\text{Full Name Match} \land (\text{DOB Match} \lor \text{Aadhaar Last 4 Match} \lor \text{Pincode Match})$$

- **Full Name Matching**: Standardized whitespace normalization and strict case-sensitive exact string comparison.
- **Date of Birth (DOB)**: Parsed into ISO YYYY-MM-DD format with leap-year handling (e.g., Feb 29, 2000).
- **Aadhaar Last 4**: Exactly 4 numeric digits.
- **Pincode**: Exactly 6 numeric digits.

### Attempt Counter & Security Lockout
- **Maximum Verification Attempts**: 3 attempts.
- **Failure Privacy Guarantee**: On verification failure, the agent returns a standardized generic message (*"The information provided does not match our records"*). It **NEVER** reveals which specific field failed, nor does it reveal the stored expected values.
- **Terminal Lockout**: Reaching 3 failed attempts transitions the conversation to `VERIFICATION_FAILED` and terminates the session.

---

## 4. PCI-DSS Compliance & Card Data Security

Payment card security is handled with extreme rigor across `agent.py`, `state.py`, and `validators.py`:

1. **Immediate Purging**: Raw card numbers (`card_number`) and CVVs (`cvv`) are temporarily held in state only until `process_payment()` executes. Immediately after the API call finishes (success or failure), `state.clear_card_data()` purges raw card data.
2. **Log & History Scrubbing**: Raw card numbers and CVVs are scrubbed via regex from conversation history before being passed to the LLM or logger. Only masked strings (e.g., `****0366`) are retained for user presentation.
3. **Deterministic Card Validation**:
   - **Luhn Algorithm**: Full 16-digit card number validation.
   - **CVV Validation**: 3 digits for Visa/Mastercard, 4 digits for Amex.
   - **Expiry Date Validation**: Verified against current system month/year; past dates rejected.

---

## 5. API Integration & Error Handling (`tools.py`)

The agent integrates with external backend endpoints:
- `POST /api/lookup-account`: Fetches account details by account ID.
- `POST /api/process-payment`: Processes card transactions.

### Error Classification & Recovery
- **User-Fixable Errors** (`invalid_card`, `invalid_cvv`, `invalid_expiry`, `invalid_amount`, `insufficient_balance`): The agent informs the user with a friendly error message, resets the affected state field, and allows the user to re-enter corrected information up to `MAX_PAYMENT_ATTEMPTS` (3 attempts).
- **Terminal Server Errors** (`account_not_found` 404, network timeouts, 500 errors): Handled gracefully with explicit user messaging without crashing the agent.

---

## 6. LLM Extraction & Multi-Tier Fallback (`extractor.py`)

To maximize reliability and performance, extraction uses a 3-tier fallback architecture:

1. **Primary**: **Google Gemini 3.5 Flash** (via `google-genai` SDK) using structured JSON output mode (`response_mime_type="application/json"`).
2. **Secondary Fallback**: **Ollama Local LLM** (`llama3.2:3b`) running on `http://localhost:11434`.
3. **Tertiary Fallback**: **Pure Regex Extractor** for offline or API-less execution.

---

## 7. Automated Evaluation & Test Suite (`evaluation.py` & `tests/`)

The repository includes a comprehensive 2-layer test suite:

1. **Unit Test Suite (`tests/test_validators.py`)**:
   - **103 unit tests** covering account ID formats, name comparison edge cases, leap-year DOBs, Aadhaar length checks, pincode formats, Luhn algorithm, CVV checks, card masking, and expiry dates.

2. **Integration Test Suite (`tests/test_agent_scenarios.py`)**:
   - **7 complete end-to-end conversation trajectories** testing happy paths, verification lockouts, 404 recovery, partial payments, card purging, and fixable error retries.

3. **Automated Evaluation Benchmark (`evaluation.py`)**:
   - **7 benchmark evaluation cases** measuring state machine accuracy, state data purity, and security compliance.
   - **Achieved Evaluation Score: 7/7 (100.0%)**.

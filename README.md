# Prodigal Payment Collection Agent

Production-grade conversational payment collection agent built with Python, Gemini 3.5 Flash, and deterministic security logic.

> [!IMPORTANT]
> ### Quick Evaluation Commands for Evaluator
> 
> ```bash
> # 1. Install dependencies
> pip install -r requirements.txt
> 
> # 2. Run Interactive CLI (chat with live agent):
> python cli.py
> 
> # 3. Run Automated Evaluation Benchmark (7/7 benchmark cases):
> python evaluation.py
> 
> # 4. Run Full Test Suite (110 unit & integration tests):
> pytest tests/ -v
> ```

---

## Technical Overview

The agent handles customer payment collection conversations from initial greeting through identity verification, balance display, payment collection, card validation, and API settlement.

### Architectural Highlights
- **LLM Layer**: Used strictly for natural language structured data extraction and response phrasing (Gemini 3.5 Flash + Ollama / Regex fallbacks).
- **Deterministic Engine**: Controls state machine transitions, identity verification rules, card validation (Luhn algorithm), and security guardrails.
- **Security Compliance**: Immediate purging of raw card data from state after payment execution; conversation history scrubbing.

---

## Directory Structure

```
Prodigal/
├── agent.py                     # Core entry point: Agent().next(user_input)
├── cli.py                       # Interactive CLI runner
├── config.py                    # Environment configuration & endpoints
├── evaluation.py                # Automated benchmark evaluation script
├── extractor.py                 # LLM integration (Gemini + Ollama + Regex)
├── models.py                    # Pydantic data schemas
├── prompts.py                   # System prompts & security guardrails
├── state.py                     # 16-state explicit state machine
├── tools.py                     # API client (lookup-account & process-payment)
├── validators.py                # Pure deterministic validation engine
├── verification.py              # Identity verification engine
├── conversations/               # Documented conversation transcripts
│   └── sample_conversations.md
├── tests/                       # Complete unit & integration test suite
│   ├── test_validators.py       # 103 pure validator unit tests
│   └── test_agent_scenarios.py  # 7 end-to-end integration tests
├── .env.example                 # Environment variables template
├── DESIGN.md                    # Detailed architectural design document
└── README.md                    # Quick-start guide
```

---

## Prerequisites & Installation

### 1. Python Environment
Python 3.10 or higher is required.

### 2. Install Dependencies
```bash
pip install requests pydantic python-dotenv google-genai pytest
```

### 3. Environment Configuration
Create a `.env` file in the project root directory (copied from `.env.example`):

```ini
GEMINI_API_KEY=your_actual_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash
API_BASE_URL=https://se-payment-verification-api.service.external.usea2.aws.prodigaltech.com
LOG_LEVEL=INFO
```

---

## Usage Guide

### 1. Interactive CLI Runner
To start an interactive text chat with the payment agent:
```bash
python cli.py
```

**CLI Commands**:
- Type natural language messages to converse with the agent.
- `state`: Displays current internal state variables (for debugging).
- `reset`: Restarts the agent for a new test session.
- `exit` or `quit`: Exits the CLI session.

### 2. Run Automated Evaluation Benchmark
To run the automated benchmark evaluator across 7 core evaluation scenarios:
```bash
python evaluation.py
```

### 3. Run Test Suite (`pytest`)
To execute all 110 unit and integration tests:
```bash
pytest tests/ -v
```

---

## Programmatic API Usage

The evaluator or external code can invoke the agent directly using the standard interface:

```python
from agent import Agent

agent = Agent()

response1 = agent.next("Hi")
print(response1["message"])

response2 = agent.next("My account ID is ACC1001")
print(response2["message"])
```

---

## Evaluation Benchmark Summary

| Case | Evaluation Scenario | Result | Status |
|---|---|---|---|
| 1 | Full Payment Flow (`ACC1001`, DOB) | Verified & Paid ₹1,250.75 | `PASS` |
| 2 | Aadhaar Factor Verification (`ACC1002`) | Aadhaar '9876' verified | `PASS` |
| 3 | Pincode Factor Verification (`ACC1003`) | Pincode '560001' verified | `PASS` |
| 4 | Leap Year DOB Verification (`ACC1004`) | Leap-year '2000-02-29' verified | `PASS` |
| 5 | Security & PCI Compliance Audit | Raw card purged, history scrubbed | `PASS` |
| 6 | Identity Verification Lockout | Locked out after 3 failures | `PASS` |
| 7 | Non-Existent Account Recovery (404) | Handled 404 gracefully | `PASS` |

**Total Score**: **7/7 (100.0% Pass Rate)**

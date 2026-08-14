"""
Configuration constants for the payment collection agent.
Loads environment variables and defines default settings.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# --- API Configuration ---
API_BASE_URL = os.getenv(
    "API_BASE_URL",
    "https://se-payment-verification-api.service.external.usea2.aws.prodigaltech.com"
).rstrip("/")

LOOKUP_ACCOUNT_ENDPOINT = f"{API_BASE_URL}/api/lookup-account"
PROCESS_PAYMENT_ENDPOINT = f"{API_BASE_URL}/api/process-payment"

# --- LLM Configuration ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")

# --- Retry Limits ---
MAX_VERIFICATION_ATTEMPTS = 3
MAX_PAYMENT_ATTEMPTS = 3

# --- HTTP Settings ---
API_TIMEOUT_SECONDS = 10

# --- Logging ---
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

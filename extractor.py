"""
LLM-based structured extraction and response generation.

Uses a single LLM call per conversation turn to:
1. Extract structured data from messy natural language input
2. Generate a conversational response message

Primary: Google Gemini 2.0 Flash (via google-genai SDK)
Fallback: Ollama local model (llama3.2:3b / phi3:mini)

SECURITY:
- Conversation history is scrubbed of sensitive card data before being sent to the LLM.
- The LLM never sees stored verification data (DOB, Aadhaar, pincode).
- Card data extraction is handled but never logged.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
)
from models import ExtractedData, LLMResponse
from prompts import build_system_prompt, build_conversation_messages
from state import AgentStage, ConversationState

logger = logging.getLogger(__name__)


class Extractor:
    """
    LLM-powered extraction and response generation.

    Handles:
    - Gemini API calls with structured JSON output
    - Ollama fallback when Gemini is unavailable
    - JSON parsing with robust error recovery
    """

    def __init__(self) -> None:
        self._gemini_client = None
        self._gemini_available = False
        self._ollama_available = False

        self._init_gemini()
        self._init_ollama()

        if not self._gemini_available and not self._ollama_available:
            logger.warning(
                "No LLM provider available. The agent will use basic fallback extraction."
            )

    # --- Initialization ---

    def _init_gemini(self) -> None:
        """Initialize the Gemini client."""
        if not GEMINI_API_KEY:
            logger.info("No GEMINI_API_KEY set — Gemini will not be available")
            return

        try:
            from google import genai
            self._gemini_client = genai.Client(api_key=GEMINI_API_KEY)
            self._gemini_available = True
            logger.info("Gemini client initialized (model: %s)", GEMINI_MODEL)
        except ImportError:
            logger.warning("google-genai package not installed — Gemini unavailable")
        except Exception as exc:
            logger.warning("Failed to initialize Gemini client: %s", exc)

    def _init_ollama(self) -> None:
        """Check if Ollama is reachable."""
        try:
            import requests
            resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=2)
            if resp.status_code == 200:
                self._ollama_available = True
                logger.info("Ollama available at %s (model: %s)", OLLAMA_BASE_URL, OLLAMA_MODEL)
            else:
                logger.info("Ollama not responding (status %d)", resp.status_code)
        except Exception:
            logger.info("Ollama not available at %s", OLLAMA_BASE_URL)

    # --- Main Entry Point ---

    def extract_and_respond(
        self,
        user_input: str,
        state: ConversationState,
    ) -> LLMResponse:
        """
        Extract structured data and generate a response in a single LLM call.

        Args:
            user_input: The raw user message.
            state: Current conversation state (for context).

        Returns:
            LLMResponse containing extracted data and response message.
        """
        # Build the dynamic system prompt based on current stage
        context = state.to_context_dict()
        system_prompt = build_system_prompt(state.stage, context=context)

        # Build message list with conversation history
        messages = build_conversation_messages(
            system_prompt=system_prompt,
            conversation_history=state.conversation_history,
            current_user_message=user_input,
        )

        # Try Gemini first, then Ollama, then basic fallback
        llm_response = None

        if self._gemini_available:
            llm_response = self._call_gemini(messages)

        if llm_response is None and self._ollama_available:
            logger.info("Falling back to Ollama")
            llm_response = self._call_ollama(messages)

        if llm_response is None:
            logger.warning("All LLM providers failed — using basic fallback")
            llm_response = self._basic_fallback(user_input, state)

        return llm_response

    # --- Gemini ---

    def _call_gemini(self, messages: list[dict[str, str]]) -> LLMResponse | None:
        """
        Call Gemini 2.0 Flash via the google-genai SDK.

        Returns LLMResponse on success, None on failure.
        """
        try:
            from google import genai
            from google.genai import types

            # Build contents for Gemini
            # Gemini uses a slightly different message format
            system_instruction = None
            contents = []

            for msg in messages:
                if msg["role"] == "system":
                    system_instruction = msg["content"]
                elif msg["role"] == "user":
                    contents.append(
                        types.Content(
                            role="user",
                            parts=[types.Part(text=msg["content"])],
                        )
                    )
                elif msg["role"] == "assistant":
                    contents.append(
                        types.Content(
                            role="model",
                            parts=[types.Part(text=msg["content"])],
                        )
                    )

            # Configure generation
            gen_config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.3,  # Low temperature for consistent extraction
                max_output_tokens=1024,
                response_mime_type="application/json",
            )

            response = self._gemini_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=gen_config,
            )

            if response and response.text:
                return self._parse_llm_output(response.text)
            else:
                logger.warning("Gemini returned empty response")
                return None

        except Exception as exc:
            logger.error("Gemini API call failed: %s", exc)
            return None

    # --- Ollama ---

    def _call_ollama(self, messages: list[dict[str, str]]) -> LLMResponse | None:
        """
        Call Ollama local model as fallback.

        Returns LLMResponse on success, None on failure.
        """
        try:
            import requests

            # Ollama uses the same message format as OpenAI
            payload = {
                "model": OLLAMA_MODEL,
                "messages": messages,
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.3,
                    "num_predict": 1024,
                },
            }

            resp = requests.post(
                f"{OLLAMA_BASE_URL}/api/chat",
                json=payload,
                timeout=30,
            )

            if resp.status_code == 200:
                data = resp.json()
                content = data.get("message", {}).get("content", "")
                if content:
                    return self._parse_llm_output(content)

            logger.warning("Ollama returned status %d", resp.status_code)
            return None

        except Exception as exc:
            logger.error("Ollama call failed: %s", exc)
            return None

    # --- JSON Parsing ---

    def _parse_llm_output(self, raw_text: str) -> LLMResponse | None:
        """
        Parse the LLM's JSON output into an LLMResponse.

        Handles:
        - Clean JSON
        - JSON wrapped in markdown code blocks
        - Partial or malformed JSON (best-effort recovery)
        """
        try:
            # Try direct parse first
            data = self._extract_json(raw_text)

            if data is None:
                logger.warning("Could not parse LLM output as JSON")
                # Try to at least extract the message
                return LLMResponse(
                    extracted=ExtractedData(),
                    message=raw_text.strip(),
                )

            # Extract the structured fields
            extracted_dict = data.get("extracted", {})
            message = data.get("message", "")

            # Build ExtractedData, handling type issues gracefully
            extracted = self._build_extracted_data(extracted_dict)

            return LLMResponse(extracted=extracted, message=message)

        except Exception as exc:
            logger.error("Failed to parse LLM output: %s", exc)
            return LLMResponse(
                extracted=ExtractedData(),
                message=raw_text.strip() if raw_text else "",
            )

    def _extract_json(self, text: str) -> dict | None:
        """
        Extract JSON from text, handling markdown code blocks and other wrappers.
        """
        # Strip whitespace
        text = text.strip()

        # Try direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Try extracting from markdown code block
        json_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # Try finding the first { ... } block
        brace_match = re.search(r"\{.*\}", text, re.DOTALL)
        if brace_match:
            try:
                return json.loads(brace_match.group(0))
            except json.JSONDecodeError:
                pass

        return None

    def _build_extracted_data(self, data: dict) -> ExtractedData:
        """
        Build an ExtractedData model from a dictionary, handling type issues.
        """
        cleaned = {}

        # String fields — ensure they're strings or None
        for field in [
            "account_id", "full_name", "dob", "aadhaar_last4",
            "pincode", "card_number", "cvv", "cardholder_name", "intent",
        ]:
            val = data.get(field)
            if val is not None and val != "":
                cleaned[field] = str(val).strip()

        # Normalize card number — remove spaces and dashes
        if cleaned.get("card_number"):
            cleaned["card_number"] = (
                cleaned["card_number"].replace(" ", "").replace("-", "")
            )

        # Normalize account ID
        if cleaned.get("account_id"):
            cleaned["account_id"] = (
                cleaned["account_id"].strip().upper().replace(" ", "")
            )

        # Float field — amount
        amount = data.get("amount")
        if amount is not None:
            try:
                cleaned["amount"] = float(amount)
            except (ValueError, TypeError):
                pass

        # Integer fields — expiry month/year
        for field in ["expiry_month", "expiry_year"]:
            val = data.get(field)
            if val is not None:
                try:
                    cleaned[field] = int(val)
                except (ValueError, TypeError):
                    pass

        # Boolean field — confirmation
        confirmation = data.get("confirmation")
        if confirmation is not None:
            if isinstance(confirmation, bool):
                cleaned["confirmation"] = confirmation
            elif isinstance(confirmation, str):
                cleaned["confirmation"] = confirmation.lower() in ("true", "yes")

        try:
            return ExtractedData(**cleaned)
        except Exception as exc:
            logger.warning("Failed to build ExtractedData: %s", exc)
            return ExtractedData()

    # --- Basic Fallback (no LLM) ---

    def _basic_fallback(
        self,
        user_input: str,
        state: ConversationState,
    ) -> LLMResponse:
        """
        Basic regex-based extraction when no LLM is available.

        This is a minimal fallback — it handles the most common patterns
        but won't understand natural language as well as an LLM.
        """
        extracted = ExtractedData()
        text = user_input.strip()

        # Extract account ID
        acc_match = re.search(r"ACC\s*(\d{4})", text, re.IGNORECASE)
        if acc_match:
            extracted.account_id = f"ACC{acc_match.group(1)}"

        # Extract potential name (if stage is awaiting name, treat entire input as name)
        if state.stage == AgentStage.AWAITING_NAME and not acc_match:
            # Title-case the input as a name
            potential_name = " ".join(text.split())
            if potential_name and not potential_name.isdigit():
                extracted.full_name = potential_name.title()

        # Extract DOB patterns
        dob_match = re.search(
            r"(\d{4})-(\d{2})-(\d{2})", text
        )
        if dob_match:
            extracted.dob = dob_match.group(0)

        # Extract 4-digit number (potential Aadhaar)
        if state.stage == AgentStage.AWAITING_SECONDARY_FACTOR:
            four_digit = re.search(r"\b(\d{4})\b", text)
            if four_digit and not dob_match:
                extracted.aadhaar_last4 = four_digit.group(1)

        # Extract 6-digit number (potential pincode)
        six_digit = re.search(r"\b(\d{6})\b", text)
        if six_digit:
            extracted.pincode = six_digit.group(1)

        # Extract amount
        amount_match = re.search(r"[\u20b9₹]?\s*(\d+(?:\.\d{1,2})?)", text)
        if amount_match and state.stage == AgentStage.AWAITING_AMOUNT:
            try:
                extracted.amount = float(amount_match.group(1))
            except ValueError:
                pass

        # Generate basic response based on stage
        message = self._generate_fallback_response(state)

        return LLMResponse(extracted=extracted, message=message)

    def _generate_fallback_response(self, state: ConversationState) -> str:
        """Generate a basic response when no LLM is available."""
        stage = state.stage

        if stage == AgentStage.GREETING:
            return "Hello! I'm here to help you with your payment. Could you please provide your account ID?"
        elif stage == AgentStage.AWAITING_ACCOUNT_ID:
            return "Could you please provide your account ID? It should be in the format ACC followed by 4 digits (e.g., ACC....)."
        elif stage == AgentStage.AWAITING_NAME:
            return "Please provide your full name as registered on the account."
        elif stage == AgentStage.AWAITING_SECONDARY_FACTOR:
            return "For verification, please provide one of: your date of birth (YYYY-MM-DD), Aadhaar last 4 digits, or pincode."
        elif stage == AgentStage.AWAITING_AMOUNT:
            balance = state.get_effective_balance()
            return f"How much would you like to pay? Your outstanding balance is ₹{balance:,.2f}."
        elif stage == AgentStage.COLLECTING_CARD:
            missing = state.get_missing_card_fields()
            return f"Please provide your {', '.join(missing)}." if missing else "I have all your card details."
        elif stage == AgentStage.CONFIRMING_PAYMENT:
            amount = state.payment_amount or 0
            card = state.masked_card or "****"
            return f"I'll process a payment of ₹{amount:,.2f} using card {card}. Shall I proceed?"
        elif stage == AgentStage.CLOSED:
            return "Thank you for your time. Have a great day!"
        elif stage == AgentStage.VERIFICATION_FAILED:
            return "I'm unable to verify your identity. Please contact customer support for assistance."
        else:
            return "How can I help you?"

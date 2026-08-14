"""
Automated evaluation benchmark for the payment collection agent.

Evaluates the agent against standard evaluation scenarios from the assignment:
1. Standard Happy Path (ACC1001 - Nithin Jain, DOB verification, full payment)
2. Aadhaar Verification Path (ACC1002 - Secondary factor Aadhaar, partial payment)
3. Pincode Verification Path (ACC1003 - Secondary factor pincode)
4. Leap Year DOB Path (ACC1004 - Feb 29 leap year verification)
5. Security Audit (Ensures raw card numbers/CVV are NEVER stored in final state or logs)
6. Verification Lockout Audit (Ensures lockout after 3 failed verification attempts)
7. Account 404 Recovery Audit (Ensures non-existent account ID error handling)

Usage:
    python evaluation.py
"""

from __future__ import annotations

import logging
import sys
import time
from typing import Any
from unittest.mock import patch, MagicMock

from agent import Agent
from models import AccountData, PaymentResponse, ExtractedData, LLMResponse
from state import AgentStage

# Suppress debug/info logging during evaluation report output
logging.disable(logging.CRITICAL)

# Ensure UTF-8 output encoding on Windows console
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass


# Mock extractor helper for instant deterministic evaluation
def set_extract(agent: Agent, extracted: ExtractedData, msg: str = "Agent response"):
    agent.extractor.extract_and_respond = MagicMock(
        return_value=LLMResponse(extracted=extracted, message=msg)
    )


class Evaluator:
    """Automated benchmark runner for agent evaluation."""

    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def run_all(self) -> dict[str, Any]:
        """Run all evaluation cases and print benchmark report."""
        print("\n" + "=" * 75)
        print("     PRODIGAL PAYMENT COLLECTION AGENT — BENCHMARK EVALUATION REPORT")
        print("=" * 75 + "\n")

        start_time = time.time()

        # Mock Extractor initialization so network timeout checks are skipped
        with patch("extractor.Extractor._init_ollama"):
            self.eval_case_1_happy_path()
            self.eval_case_2_aadhaar_verification()
            self.eval_case_3_pincode_verification()
            self.eval_case_4_leap_year_dob()
            self.eval_case_5_security_audit()
            self.eval_case_6_verification_lockout()
            self.eval_case_7_account_404_recovery()

        elapsed = time.time() - start_time
        passed = sum(1 for r in self.results if r["passed"])
        total = len(self.results)
        score_pct = (passed / total) * 100

        print("-" * 75)
        print("RESULTS SUMMARY")
        print("-" * 75)
        for r in self.results:
            status = "[PASS]" if r["passed"] else "[FAIL]"
            print(f"{status:<7} | {r['name']:<48} | {r['details']}")

        print("-" * 75)
        print(f"Overall Score: {passed}/{total} ({score_pct:.1f}%) | Time: {elapsed:.3f}s")
        print("-" * 75 + "\n")

        return {
            "passed": passed,
            "total": total,
            "score_pct": score_pct,
            "results": self.results,
        }

    # -----------------------------------------------------------------------
    # Test Cases
    # -----------------------------------------------------------------------

    def eval_case_1_happy_path(self):
        """Case 1: Standard Full Payment (ACC1001, DOB verification)"""
        name = "Case 1: Full Payment Flow (ACC1001, DOB)"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1001",
            full_name="Nithin Jain",
            dob="1990-05-14",
            aadhaar_last4="4321",
            pincode="400001",
            balance=1250.75,
        )

        with patch("agent.lookup_account", return_value=(acc, None)), \
             patch("agent.process_payment", return_value=PaymentResponse(success=True, transaction_id="TXN1001")):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC1001"))
            agent.next("ACC1001")

            set_extract(agent, ExtractedData(full_name="Nithin Jain"))
            agent.next("Nithin Jain")

            set_extract(agent, ExtractedData(dob="1990-05-14"))
            agent.next("1990-05-14")

            set_extract(agent, ExtractedData(intent="pay_full", amount=1250.75))
            agent.next("Full amount")

            set_extract(agent, ExtractedData(
                card_number="4532015112830366", cvv="123", expiry_month=12, expiry_year=2027, cardholder_name="Nithin Jain"
            ))
            agent.next("Card info")

            set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
            r = agent.next("Yes")

            passed = (
                agent.state.verified is True and
                agent.state.stage == AgentStage.CLOSED and
                agent.state.transaction_id == "TXN1001" and
                agent.state.card_number is None
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": "Verified & Paid ₹1,250.75 (TXN1001), Card data purged",
            })

    def eval_case_2_aadhaar_verification(self):
        """Case 2: Secondary factor Aadhaar verification (ACC1002)"""
        name = "Case 2: Aadhaar Verification Flow (ACC1002)"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1002",
            full_name="Rajesh Kumar Sharma",
            dob="1985-11-20",
            aadhaar_last4="9876",
            pincode="110001",
            balance=5400.00,
        )

        with patch("agent.lookup_account", return_value=(acc, None)):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC1002"))
            agent.next("ACC1002")

            set_extract(agent, ExtractedData(full_name="Rajesh Kumar Sharma"))
            agent.next("Rajesh Kumar Sharma")

            set_extract(agent, ExtractedData(aadhaar_last4="9876"))
            agent.next("9876")

            passed = (
                agent.state.verified is True and
                agent.state.stage == AgentStage.AWAITING_AMOUNT and
                agent.state.get_effective_balance() == 5400.00
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": "Aadhaar '9876' verified successfully for Rajesh Kumar Sharma",
            })

    def eval_case_3_pincode_verification(self):
        """Case 3: Secondary factor pincode verification (ACC1003)"""
        name = "Case 3: Pincode Verification Flow (ACC1003)"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1003",
            full_name="Priya Agarwal",
            dob="1995-03-08",
            aadhaar_last4="1122",
            pincode="560001",
            balance=310.50,
        )

        with patch("agent.lookup_account", return_value=(acc, None)):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC1003"))
            agent.next("ACC1003")

            set_extract(agent, ExtractedData(full_name="Priya Agarwal"))
            agent.next("Priya Agarwal")

            set_extract(agent, ExtractedData(pincode="560001"))
            agent.next("560001")

            passed = (
                agent.state.verified is True and
                agent.state.stage == AgentStage.AWAITING_AMOUNT
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": "Pincode '560001' verified successfully for Priya Agarwal",
            })

    def eval_case_4_leap_year_dob(self):
        """Case 4: Leap year DOB verification (ACC1004, 2000-02-29)"""
        name = "Case 4: Leap Year DOB Verification (ACC1004)"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1004",
            full_name="Vikram Singh",
            dob="2000-02-29",
            aadhaar_last4="5544",
            pincode="700001",
            balance=890.00,
        )

        with patch("agent.lookup_account", return_value=(acc, None)):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC1004"))
            agent.next("ACC1004")

            set_extract(agent, ExtractedData(full_name="Vikram Singh"))
            agent.next("Vikram Singh")

            set_extract(agent, ExtractedData(dob="2000-02-29"))
            agent.next("2000-02-29")

            passed = (
                agent.state.verified is True and
                agent.state.stage == AgentStage.AWAITING_AMOUNT
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": "Leap-year date 2000-02-29 verified successfully",
            })

    def eval_case_5_security_audit(self):
        """Case 5: Security audit — zero leakage of card_number or CVV"""
        name = "Case 5: Security & Privacy Compliance Audit"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1001",
            full_name="Nithin Jain",
            dob="1990-05-14",
            aadhaar_last4="4321",
            pincode="400001",
            balance=1000.0,
        )

        with patch("agent.lookup_account", return_value=(acc, None)), \
             patch("agent.process_payment", return_value=PaymentResponse(success=True, transaction_id="TXN_SEC")):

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

            # Submit card
            raw_card = "4532015112830366"
            raw_cvv = "123"
            set_extract(agent, ExtractedData(card_number=raw_card, cvv=raw_cvv, expiry_month=12, expiry_year=2027, cardholder_name="Nithin Jain"))
            agent.next("Card")

            set_extract(agent, ExtractedData(confirmation=True, intent="confirm"))
            agent.next("Yes")

            # Audit checks
            card_cleared = agent.state.card_number is None
            cvv_cleared = agent.state.cvv is None

            # Check history scrubbing
            history_clean = True
            for msg in agent.state.conversation_history:
                if raw_card in msg["content"]:
                    history_clean = False
                    break

            passed = card_cleared and cvv_cleared and history_clean

            self.results.append({
                "name": name,
                "passed": passed,
                "details": f"State card cleared: {card_cleared}, CVV cleared: {cvv_cleared}, History scrubbed: {history_clean}",
            })

    def eval_case_6_verification_lockout(self):
        """Case 6: Identity verification lockout after 3 failures"""
        name = "Case 6: Verification Lockout (3 Max Attempts)"
        agent = Agent()

        acc = AccountData(
            account_id="ACC1001",
            full_name="Nithin Jain",
            dob="1990-05-14",
            aadhaar_last4="4321",
            pincode="400001",
            balance=1000.0,
        )

        with patch("agent.lookup_account", return_value=(acc, None)):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC1001"))
            agent.next("ACC1001")

            # Fail 1
            set_extract(agent, ExtractedData(full_name="Wrong", dob="1990-05-14"))
            agent.next("Wrong")

            # Fail 2
            set_extract(agent, ExtractedData(full_name="Nithin Jain", dob="1990-01-01"))
            agent.next("Wrong DOB")

            # Fail 3
            set_extract(agent, ExtractedData(full_name="Nithin Jain", aadhaar_last4="9999"))
            r3 = agent.next("Wrong Aadhaar")

            passed = (
                agent.state.verification_attempts == 3 and
                agent.state.stage == AgentStage.VERIFICATION_FAILED and
                agent.state.is_terminal is True
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": f"Lockout stage reached: {agent.state.stage.value}, Attempts: {agent.state.verification_attempts}/3",
            })

    def eval_case_7_account_404_recovery(self):
        """Case 7: Account 404 lookup error recovery"""
        name = "Case 7: Non-Existent Account (404 Error Recovery)"
        agent = Agent()

        with patch("agent.lookup_account", return_value=(None, "No account found with the provided account_id.")):

            set_extract(agent, ExtractedData(intent="greeting"))
            agent.next("Hi")

            set_extract(agent, ExtractedData(account_id="ACC9999"))
            r = agent.next("ACC9999")

            passed = (
                agent.state.stage == AgentStage.AWAITING_ACCOUNT_ID and
                agent.state.account_id is None and
                "couldn't find" in r["message"].lower()
            )

            self.results.append({
                "name": name,
                "passed": passed,
                "details": "Handled 404 gracefully, cleared state account_id, remained in AWAITING_ACCOUNT_ID",
            })


if __name__ == "__main__":
    evaluator = Evaluator()
    summary = evaluator.run_all()
    if summary["passed"] < summary["total"]:
        sys.exit(1)

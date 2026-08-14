"""
Interactive CLI runner for the payment collection agent.

Provides a clean, minimal command-line interface to converse with the agent.

Usage:
    python cli.py

Commands:
    exit / quit  - End the CLI session
    reset        - Restart the conversation with a fresh Agent state
    state        - View current internal agent state (debug mode)
"""

from __future__ import annotations

import sys
from agent import Agent


def main() -> None:
    print("=" * 60)
    print("      PRODIGAL PAYMENT COLLECTION AGENT CLI")
    print("=" * 60)
    print("Type your messages to chat with the agent.")
    print("Commands: 'reset' (restart), 'state' (debug view), 'exit' (quit)\n")

    agent = Agent()

    # Initial turn — start the conversation
    first_response = agent.next("Hi")
    print(f"Agent: {first_response['message']}\n")

    while True:
        try:
            user_input = input("Customer > ").strip()

            if not user_input:
                continue

            # Handle special CLI commands
            cmd = user_input.lower()
            if cmd in {"exit", "quit", "q"}:
                print("\nExiting CLI. Goodbye!")
                break

            if cmd == "reset":
                agent = Agent()
                print("\n--- Conversation reset ---\n")
                first_response = agent.next("Hi")
                print(f"Agent: {first_response['message']}\n")
                continue

            if cmd == "state":
                print(f"\n[DEBUG STATE]: {agent.state}")
                print(f"  Stage: {agent.state.stage.value}")
                print(f"  Account ID: {agent.state.account_id}")
                print(f"  Verified: {agent.state.verified}")
                print(f"  Effective Balance: {agent.state.get_effective_balance()}")
                print(f"  Payment Amount: {agent.state.payment_amount}")
                print(f"  Missing Card Fields: {agent.state.get_missing_card_fields()}")
                print(f"  Verification Attempts: {agent.state.verification_attempts}/3")
                print(f"  Payment Attempts: {agent.state.payment_attempts}/3\n")
                continue

            # Process turn with agent
            response = agent.next(user_input)
            print(f"\nAgent: {response['message']}\n")

            # Check if conversation is closed
            if agent.state.is_terminal:
                print("--- Session Ended ---")
                retry = input("Start another test session? (yes/no) > ").strip().lower()
                if retry in {"y", "yes"}:
                    agent = Agent()
                    print("\n--- New Session ---\n")
                    first_response = agent.next("Hi")
                    print(f"Agent: {first_response['message']}\n")
                else:
                    print("Goodbye!")
                    break

        except (KeyboardInterrupt, EOFError):
            print("\nExiting CLI. Goodbye!")
            break


if __name__ == "__main__":
    main()

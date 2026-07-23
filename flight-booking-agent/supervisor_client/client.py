"""
Supervisor client — demonstrates how an external supervisor agent calls
the Flight Booking Agent via the A2A protocol.

Usage:
    python -m supervisor_client.client
    python -m supervisor_client.client "Book a flight from NYC to London on 2025-09-01 for 2 passengers"
"""
from __future__ import annotations

import asyncio
import json
import sys

import httpx
from a2a.client import A2ACardResolver, create_client
from a2a.types import (
    Message,
    Part,
    Role,
    SendMessageRequest,
    StreamResponse,
    TaskState,
)
from google.protobuf import json_format

AGENT_BASE_URL = "http://localhost:8000"


async def send_message_to_agent(
    client,
    text: str,
    task_id: str | None = None,
    context_id: str | None = None,
) -> tuple[str | None, str | None, bool, dict | None]:
    """
    Send a message to the flight booking agent and stream the response.

    Returns (task_id, context_id, input_required, final_details).
    """
    msg = Message(role=Role.ROLE_USER)
    part = Part(text=text)
    msg.parts.append(part)

    if task_id:
        msg.task_id = task_id
    if context_id:
        msg.context_id = context_id

    request = SendMessageRequest(message=msg)

    print(f"\n[Supervisor] Sending: {text!r}")
    print("-" * 60)

    returned_task_id = task_id
    returned_context_id = context_id
    input_required = False
    final_details = None
    agent_message = None

    async for response in client.send_message(request):
        response_dict = json_format.MessageToDict(response)

        if "result" in response_dict:
            result = response_dict["result"]

            # Task object (first event)
            if "id" in result and "status" in result:
                returned_task_id = result.get("id", returned_task_id)
                returned_context_id = result.get("contextId", returned_context_id)

            # Status update event
            if "status" in result:
                status = result["status"]
                state = status.get("state", "")
                print(f"[Agent] Status: {state}")

                if status.get("message"):
                    parts = status["message"].get("parts", [])
                    for p in parts:
                        if "text" in p:
                            agent_message = p["text"]
                            print(f"[Agent] Message: {agent_message}")

                if state == "TASK_STATE_INPUT_REQUIRED":
                    input_required = True
                elif state == "TASK_STATE_COMPLETED":
                    input_required = False

            # Artifact update event
            if "artifact" in result:
                artifact = result["artifact"]
                print(f"[Agent] Artifact received: {artifact.get('name', 'unknown')}")
                for p in artifact.get("parts", []):
                    if p.get("mediaType") == "application/json":
                        try:
                            final_details = json.loads(p["text"])
                        except (json.JSONDecodeError, KeyError):
                            pass
                    elif "text" in p and not p.get("mediaType"):
                        print(f"[Agent] Summary: {p['text']}")

    return returned_task_id, returned_context_id, input_required, final_details


async def run_supervisor_session(initial_message: str) -> None:
    """Run a full multi-turn booking session as the supervisor agent."""
    async with httpx.AsyncClient() as http_client:
        print(f"[Supervisor] Connecting to Flight Booking Agent at {AGENT_BASE_URL}")

        # Discover the agent via its AgentCard
        resolver = A2ACardResolver(http_client, AGENT_BASE_URL)
        agent_card = await resolver.get_agent_card()
        print(f"[Supervisor] Discovered agent: {agent_card.name}")
        print(f"[Supervisor] Skills: {[s.name for s in agent_card.skills]}")

        # Create A2A client
        client = create_client(agent_card)

        task_id = None
        context_id = None
        current_message = initial_message

        # Multi-turn loop: keep sending messages until booking is complete
        while True:
            task_id, context_id, input_required, final_details = await send_message_to_agent(
                client, current_message, task_id, context_id
            )

            if final_details:
                print("\n" + "=" * 60)
                print("[Supervisor] Booking complete! Structured details:")
                print(json.dumps(final_details, indent=2))
                print("=" * 60)
                break

            if input_required:
                # In a real supervisor, this would be handled programmatically.
                # For this demo, prompt the user interactively.
                print("\n[Supervisor] Agent needs more information.")
                user_reply = input("[You] Enter reply: ").strip()
                if not user_reply:
                    print("[Supervisor] No input provided. Exiting.")
                    break
                current_message = user_reply
            else:
                print("[Supervisor] Session ended without completion.")
                break


def main() -> None:
    initial = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else (
        "I need to book a flight from New York (JFK) to London (LHR) "
        "departing on 2025-09-15, returning 2025-09-22, "
        "2 passengers in economy class. "
        "Passengers: John Smith and Jane Smith. "
        "Contact: john.smith@example.com"
    )
    asyncio.run(run_supervisor_session(initial))


if __name__ == "__main__":
    main()

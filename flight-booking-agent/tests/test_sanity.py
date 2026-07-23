"""
Sanity tests against a running server (local or Docker).

Run with:
    pytest tests/test_sanity.py -v
    pytest tests/test_sanity.py -v --base-url http://localhost:8000

The server must already be running before executing these tests.
"""
from __future__ import annotations

import json
import pytest
import httpx

BASE_URL = "http://localhost:8000"

# ── helpers ──────────────────────────────────────────────────────────────────

def get(path: str) -> httpx.Response:
    return httpx.get(f"{BASE_URL}{path}", timeout=10)


def post_jsonrpc(message_text: str) -> list[dict]:
    """Send a SendStreamingMessage request and collect all SSE events."""
    import uuid
    payload = {
        "jsonrpc": "2.0",
        "id": "sanity-test-1",
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "messageId": str(uuid.uuid4()),
                "role": "ROLE_USER",
                "parts": [{"text": message_text}],
            }
        },
    }
    events = []
    with httpx.stream(
        "POST",
        f"{BASE_URL}/",
        json=payload,
        headers={
            "Content-Type": "application/json",
            "A2A-Version": "1.0",
        },
        timeout=60,
    ) as response:
        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        for line in response.iter_lines():
            line = line.strip()
            if line.startswith("data:"):
                raw = line[len("data:"):].strip()
                if raw:
                    try:
                        events.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
    return events


def post_jsonrpc_sync(message_text: str) -> dict:
    """Send a non-streaming SendMessage and return the JSON-RPC result."""
    import uuid
    payload = {
        "jsonrpc": "2.0",
        "id": "sanity-sync-1",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": str(uuid.uuid4()),
                "role": "ROLE_USER",
                "parts": [{"text": message_text}],
            }
        },
    }
    resp = httpx.post(
        f"{BASE_URL}/",
        json=payload,
        headers={"Content-Type": "application/json", "x-a2a-version": "1.0"},
        timeout=60,
    )
    assert resp.status_code == 200
    return resp.json()


def extract_states(events: list[dict]) -> list[str]:
    """Pull all task state strings out of a list of SSE events.

    Handles both event shapes the SDK emits:
      {"result": {"task":         {"status": {"state": "..."}}}}
      {"result": {"statusUpdate": {"status": {"state": "..."}}}}
    """
    states = []
    for event in events:
        result = event.get("result", {})
        # Task object (first event)
        task_status = result.get("task", {}).get("status", {})
        if task_status.get("state"):
            states.append(task_status["state"])
        # Subsequent status update events
        update_status = result.get("statusUpdate", {}).get("status", {})
        if update_status.get("state"):
            states.append(update_status["state"])
    return states


# ── tests ─────────────────────────────────────────────────────────────────────

class TestHealth:
    def test_health_returns_200(self):
        resp = get("/health")
        assert resp.status_code == 200

    def test_health_body(self):
        resp = get("/health")
        body = resp.json()
        assert body["status"] == "ok"
        assert body["agent"] == "flight-booking-agent"


class TestAgentCard:
    def test_agent_card_returns_200(self):
        resp = get("/.well-known/agent-card.json")
        assert resp.status_code == 200

    def test_agent_card_content_type(self):
        resp = get("/.well-known/agent-card.json")
        assert "application/json" in resp.headers.get("content-type", "")

    def test_agent_card_has_required_fields(self):
        card = get("/.well-known/agent-card.json").json()
        assert card.get("name") == "Flight Booking Agent"
        assert "skills" in card
        assert len(card["skills"]) > 0

    def test_agent_card_skill_id(self):
        card = get("/.well-known/agent-card.json").json()
        skill_ids = [s["id"] for s in card["skills"]]
        assert "collect_flight_booking" in skill_ids

    def test_agent_card_streaming_capability(self):
        card = get("/.well-known/agent-card.json").json()
        caps = card.get("capabilities", {})
        assert caps.get("streaming") is True


class TestJsonRpcEndpoint:
    def test_post_returns_200(self):
        """A well-formed JSON-RPC SendMessage request must return 200."""
        import uuid
        payload = {
            "jsonrpc": "2.0",
            "id": "t1",
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "role": "ROLE_USER",
                    "parts": [{"text": "hello"}],
                }
            },
        }
        resp = httpx.post(
            f"{BASE_URL}/",
            json=payload,
            headers={"Content-Type": "application/json", "x-a2a-version": "1.0"},
            timeout=60,
        )
        assert resp.status_code == 200

    def test_invalid_json_returns_error(self):
        """Sending malformed JSON must not crash the server."""
        resp = httpx.post(
            f"{BASE_URL}/",
            content=b"not valid json{{",
            headers={"Content-Type": "application/json", "x-a2a-version": "1.0"},
            timeout=10,
        )
        # Server should return 4xx or a JSON-RPC error, not 500
        assert resp.status_code in (400, 422, 200)


class TestAgentBehaviour:
    def test_partial_message_returns_working_then_input_required(self):
        """
        A vague message (missing most fields) must produce:
          WORKING  →  INPUT_REQUIRED
        The agent should ask for the missing details.
        """
        events = post_jsonrpc("I want to book a flight.")
        states = extract_states(events)

        assert "TASK_STATE_WORKING" in states, f"Expected WORKING in {states}"
        assert "TASK_STATE_INPUT_REQUIRED" in states, f"Expected INPUT_REQUIRED in {states}"
        assert "TASK_STATE_COMPLETED" not in states, f"Should NOT be completed yet: {states}"

    def test_input_required_event_has_question_text(self):
        """The INPUT_REQUIRED event must carry a question for the supervisor."""
        events = post_jsonrpc("I want to fly somewhere.")
        for event in events:
            status = event.get("result", {}).get("statusUpdate", {}).get("status", {})
            if status.get("state") == "TASK_STATE_INPUT_REQUIRED":
                parts = status.get("message", {}).get("parts", [])
                text = " ".join(p.get("text", "") for p in parts)
                assert len(text) > 0, "INPUT_REQUIRED must include a question"
                return
        pytest.fail("No INPUT_REQUIRED event found in response")

    def test_complete_message_returns_completed_with_artifact(self):
        """
        A message with all required fields must produce:
          WORKING  →  Artifact  →  COMPLETED
        """
        full_message = (
            "Book a round trip flight from New York JFK to London LHR. "
            "Departing 2025-09-15, returning 2025-09-22. "
            "2 passengers in economy class. "
            "Passenger names: John Smith and Jane Smith. "
            "Contact email: john.smith@example.com"
        )
        events = post_jsonrpc(full_message)
        states = extract_states(events)

        assert "TASK_STATE_WORKING" in states, f"Expected WORKING in {states}"
        assert "TASK_STATE_COMPLETED" in states, f"Expected COMPLETED in {states}"

        # Check artifact is present (SDK emits under "artifactUpdate" key)
        artifact_events = [
            e for e in events
            if "artifactUpdate" in e.get("result", {})
        ]
        assert len(artifact_events) > 0, "Expected at least one artifact event"

        # Check artifact has JSON data part
        artifact = artifact_events[0]["result"]["artifactUpdate"]["artifact"]
        parts = artifact.get("parts", [])
        json_parts = [p for p in parts if p.get("mediaType") == "application/json"]
        assert len(json_parts) > 0, "Artifact must contain a JSON data part"

        # Validate the JSON part contains expected fields
        details = json.loads(json_parts[0]["text"])
        assert "JFK" in details.get("origin", "").upper() or "NEW YORK" in details.get("origin", "").upper()
        assert "LHR" in details.get("destination", "").upper() or "LONDON" in details.get("destination", "").upper()
        assert details.get("passengers") == 2
        assert details.get("cabin_class") == "economy"

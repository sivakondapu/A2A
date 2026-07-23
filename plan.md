# A2A Flight Booking Agent — Implementation Plan

## Overview

Build a Python-based Flight Booking Agent that communicates with a Supervisor Agent
via the Google A2A protocol. The agent exposes an AgentCard, accepts tasks from the
supervisor, collects flight booking details through an LLM conversation, summarizes
them, and returns structured results.

---

## Architecture

```
Supervisor Agent (external app)
        │
        │  1. GET  /.well-known/agent.json   → discover AgentCard
        │  2. POST /                          → send task (JSON-RPC 2.0)
        │  3. GET  /                          → poll or SSE stream for result
        ▼
Flight Booking Agent (this app)
  ┌──────────────────────────────────────────┐
  │  FastAPI server (via a2a-sdk)            │
  │  ┌────────────────────────────────────┐  │
  │  │  AgentCard                         │  │
  │  │  - name, description, skills       │  │
  │  │  - input/output modes              │  │
  │  └────────────────────────────────────┘  │
  │  ┌────────────────────────────────────┐  │
  │  │  Task Handler                      │  │
  │  │  - LangGraph conversation flow     │  │
  │  │  - Collect booking details         │  │
  │  │  - Validate & summarize            │  │
  │  │  - Return structured artifact      │  │
  │  └────────────────────────────────────┘  │
  └──────────────────────────────────────────┘
```

---

## Project Structure

```
flight-booking-agent/
├── agent/
│   ├── __init__.py
│   ├── agent.py            # LangGraph agent logic
│   ├── prompts.py          # System & extraction prompts
│   └── schemas.py          # Pydantic models for flight booking
├── a2a/
│   ├── __init__.py
│   ├── agent_card.py       # AgentCard definition
│   ├── task_handler.py     # A2A task handler (bridges A2A ↔ agent)
│   └── server.py           # FastAPI app + a2a-sdk wiring
├── tests/
│   ├── test_agent.py
│   ├── test_task_handler.py
│   └── test_supervisor_client.py   # Simulated supervisor calls
├── supervisor_client/
│   └── client.py           # Sample supervisor client for testing
├── .env
├── requirements.txt
└── README.md
```

---

## Technology Stack

| Component | Library | Version |
|---|---|---|
| A2A protocol | `a2a-sdk` | latest |
| Web server | `FastAPI` + `uvicorn` | latest |
| LLM | `anthropic` (Claude) | latest |
| Agent framework | `langchain-anthropic` + `langgraph` | latest |
| Data validation | `pydantic` v2 | >=2.0 |
| Config/secrets | `python-dotenv` | latest |
| Testing | `pytest` + `httpx` | latest |

---

## Implementation Phases

### Phase 1 — Project Setup

- [ ] Create project directory and virtual environment
- [ ] Install dependencies (`a2a-sdk`, `anthropic`, `langgraph`, `langchain-anthropic`, `fastapi`, `uvicorn`, `pydantic`, `python-dotenv`)
- [ ] Create `.env` with `ANTHROPIC_API_KEY`
- [ ] Scaffold directory structure

### Phase 2 — Data Schema

Define Pydantic models in `agent/schemas.py`:

```python
class FlightBookingDetails(BaseModel):
    origin: str                    # departure city/airport code
    destination: str               # arrival city/airport code
    departure_date: str            # YYYY-MM-DD
    return_date: Optional[str]     # YYYY-MM-DD (None for one-way)
    passengers: int                # number of passengers
    cabin_class: str               # economy / business / first
    passenger_names: list[str]     # full names
    contact_email: str
    summary: str                   # human-readable summary
```

### Phase 3 — LangGraph Agent

Build the conversation flow in `agent/agent.py`:

- **State**: tracks collected fields and conversation history
- **Nodes**:
  - `collect_details` — ask user for missing fields one at a time
  - `validate_details` — check all required fields are present
  - `summarize` — generate a natural-language summary
  - `finalize` — return structured `FlightBookingDetails`
- **Edges**: loop between collect/validate until complete, then summarize → finalize
- **Model**: Claude Sonnet (`claude-sonnet-4-6`) with structured output

**Conversation flow:**
```
START → collect_details ←→ validate_details
                                │ (all fields collected)
                                ▼
                           summarize → finalize → END
```

### Phase 4 — AgentCard

Define in `a2a/agent_card.py`:

```json
{
  "name": "Flight Booking Agent",
  "description": "Collects and summarizes flight booking details",
  "url": "http://localhost:8000",
  "version": "1.0.0",
  "capabilities": {
    "streaming": true
  },
  "skills": [
    {
      "id": "collect_flight_booking",
      "name": "Collect Flight Booking Details",
      "description": "Gathers origin, destination, dates, passengers, cabin class, and contact info. Returns a structured summary.",
      "inputModes": ["text"],
      "outputModes": ["text", "data"]
    }
  ]
}
```

### Phase 5 — A2A Task Handler

Build `a2a/task_handler.py`:

- Implement `AgentExecutor` interface from `a2a-sdk`
- Translate incoming A2A `Task` → LangGraph agent invocation
- Stream intermediate updates back via SSE (status updates)
- On completion, package `FlightBookingDetails` as an A2A `Artifact`
- Handle errors and return appropriate A2A error responses

### Phase 6 — FastAPI Server

Wire everything in `a2a/server.py`:

- Mount `a2a-sdk` routes onto FastAPI app
- Serve `AgentCard` at `GET /.well-known/agent.json`
- Handle `POST /` for task submission (JSON-RPC 2.0)
- Support SSE streaming for task status updates
- Run with `uvicorn` on port `8000`

### Phase 7 — Supervisor Client (for testing)

Build `supervisor_client/client.py`:

- Discover the Flight Booking Agent via its AgentCard URL
- Submit a task: `"Book a flight from New York to London"`
- Poll or stream for the result
- Print the structured `FlightBookingDetails` artifact

### Phase 8 — Testing

- Unit test the LangGraph agent with mock LLM responses
- Integration test the task handler end-to-end
- Test the supervisor client against the running server
- Test AgentCard is served correctly and validates against schema

---

## A2A Communication Flow (Sequence)

```
Supervisor                          Flight Booking Agent
    │                                        │
    │── GET /.well-known/agent.json ────────>│
    │<─ AgentCard JSON ──────────────────────│
    │                                        │
    │── POST / (tasks/send) ────────────────>│
    │   { task_id, message: "Book flight" }  │
    │                                        │
    │   [Agent runs LangGraph flow]          │
    │                                        │
    │<─ SSE: status=working ─────────────────│
    │<─ SSE: status=working (collecting...) ─│
    │<─ SSE: status=completed ───────────────│
    │   artifact: FlightBookingDetails JSON  │
    │                                        │
```

---

## Key Design Decisions

1. **Single-turn task**: The supervisor sends one task message; the agent internally
   manages multi-turn conversation to collect all details, then returns one final artifact.
   This keeps the A2A interface simple.

2. **Structured artifact**: The response includes both a `text` part (human-readable summary)
   and a `data` part (machine-readable JSON), so the supervisor can use either.

3. **Streaming**: Use SSE to send progress updates while the agent collects details,
   improving responsiveness for the supervisor.

4. **Stateless server**: Each task is independent; conversation state lives inside the
   LangGraph run, not in the server.

---

## Environment Variables

```env
ANTHROPIC_API_KEY=sk-ant-...
AGENT_HOST=0.0.0.0
AGENT_PORT=8000
AGENT_BASE_URL=http://localhost:8000
```

---

## Running the Agent

```bash
# Install dependencies
pip install -r requirements.txt

# Start the agent server
uvicorn a2a.server:app --host 0.0.0.0 --port 8000 --reload

# In another terminal, run the supervisor client
python supervisor_client/client.py
```

---

## Dependencies (requirements.txt)

```
a2a-sdk
anthropic
langchain-anthropic
langgraph
langchain-core
fastapi
uvicorn[standard]
pydantic>=2.0
python-dotenv
httpx
pytest
pytest-asyncio
```

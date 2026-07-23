# Flight Booking Agent

An A2A-compatible agent that collects flight booking details through a multi-turn
conversation, validates the information, and returns a structured summary to a
supervisor agent.

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment

```bash
copy .env.example .env
# Edit .env and set your ANTHROPIC_API_KEY
```

### 3. Start the agent server

```bash
python -m server.main
# Server runs at http://localhost:8000
```

### 4. Run the supervisor client (in a second terminal)

```bash
# Uses a full booking message (no follow-up questions needed)
python -m supervisor_client.client

# Or with a partial message (agent will ask for missing details)
python -m supervisor_client.client "Book a flight from JFK to LHR"
```

## A2A Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/.well-known/agent-card.json` | GET | Discover agent capabilities (AgentCard) |
| `/` | POST | Send task (JSON-RPC 2.0) |
| `/health` | GET | Health check |

## Project Structure

```
flight-booking-agent/
├── agent/
│   ├── schemas.py       # Pydantic models: FlightBookingDetails, ExtractionResult
│   ├── prompts.py       # Claude prompts for extraction, questions, summary
│   └── agent.py         # LangGraph graph: extract → validate → ask/summarize
├── server/
│   ├── agent_card.py    # AgentCard definition
│   ├── task_handler.py  # A2A AgentExecutor implementation
│   └── main.py          # FastAPI app + A2A route wiring
├── supervisor_client/
│   └── client.py        # Sample supervisor that calls this agent via A2A
└── tests/
    ├── test_schemas.py
    ├── test_agent.py
    └── test_task_handler.py
```

## Running Tests

```bash
python -m pytest tests/ -v
```

## How It Works

1. Supervisor discovers agent via `GET /.well-known/agent-card.json`
2. Supervisor sends a task via `POST /` (JSON-RPC 2.0)
3. Agent runs a LangGraph flow:
   - Extracts any flight details already in the message
   - If all 7 required fields are present → returns a structured `FlightBookingDetails` artifact with status `COMPLETED`
   - If fields are missing → returns a follow-up question with status `INPUT_REQUIRED`
4. Supervisor replies to the same task (same `task_id` / `context_id`)
5. Loop continues until all details are collected

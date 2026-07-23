# Flight Booking Agent — End-to-End Workflow

This document explains exactly what happens from the moment the Supervisor Agent sends
a request, through every layer of the system, to the final response being returned.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Phase 0 — Agent Discovery (one-time)](#2-phase-0--agent-discovery-one-time)
3. [Phase 1 — Supervisor Sends a Task](#3-phase-1--supervisor-sends-a-task)
4. [Phase 2 — A2A Server Receives the Request](#4-phase-2--a2a-server-receives-the-request)
5. [Phase 3 — Task Handler Runs](#5-phase-3--task-handler-runs)
6. [Phase 4 — OpenAI Tool-Calling Agent](#6-phase-4--openai-tool-calling-agent)
7. [Phase 5 — Two Possible Outcomes](#7-phase-5--two-possible-outcomes)
8. [Phase 6 — Multi-Turn: Supervisor Replies](#8-phase-6--multi-turn-supervisor-replies)
9. [Complete Sequence Diagram](#9-complete-sequence-diagram)
10. [Data Flow Across Layers](#10-data-flow-across-layers)
11. [State That Persists Between Turns](#11-state-that-persists-between-turns)
12. [Key Files Quick Reference](#12-key-files-quick-reference)

---

## 1. System Overview

Two independent applications communicate over the **Google A2A protocol**:

```
┌──────────────────────────┐          ┌──────────────────────────────────────┐
│   Supervisor Agent       │  HTTP    │   Flight Booking Agent               │
│   (external app)         │ ──────>  │   (this project)                     │
│                          │          │                                      │
│   supervisor_client/     │  <──────  │   FastAPI + A2A SDK                  │
│   client.py              │   SSE    │   OpenAI gpt-4o  (tool calling)      │
└──────────────────────────┘          └──────────────────────────────────────┘
```

The protocol is built on three things:
- **JSON-RPC 2.0** — how tasks are sent (HTTP POST)
- **Server-Sent Events (SSE)** — how responses stream back in real time
- **AgentCard** — a JSON manifest served at a well-known URL so the supervisor can
  discover what this agent does before sending anything

---

## 2. Phase 0 — Agent Discovery (one-time)

Before sending a task the supervisor fetches the AgentCard to learn the agent's
capabilities and endpoint URL.

```
Supervisor                              Flight Booking Agent
    │                                           │
    │── GET /.well-known/agent-card.json ──────>│
    │                                           │
    │         server/agent_card.py              │
    │         create_agent_card() returns:      │
    │           name:     "Flight Booking Agent"│
    │           skills:   collect_flight_booking│
    │           streaming: true                 │
    │           url:      http://localhost:8000 │
    │                                           │
    │<── AgentCard JSON ────────────────────────│
```

**Code path:**

| File | Role |
|---|---|
| [`server/agent_card.py`](../server/agent_card.py) | Builds the `AgentCard` protobuf with name, skills, and endpoint |
| [`server/main.py`](../server/main.py) | Mounts it at `GET /.well-known/agent-card.json` |
| [`supervisor_client/client.py`](../supervisor_client/client.py) | Uses `A2ACardResolver` to fetch and parse it, then calls `create_client()` |

---

## 3. Phase 1 — Supervisor Sends a Task

The supervisor wraps the user message in an A2A `SendMessageRequest` and POSTs it.

**What the supervisor builds:**

```python
# supervisor_client/client.py
msg = Message(role=ROLE_USER)
msg.parts.append(Part(text="Book a flight from JFK to LHR..."))
request = SendMessageRequest(message=msg)
```

**Wire format (first turn):**

```json
{
  "jsonrpc": "2.0",
  "method": "message/send",
  "params": {
    "message": {
      "role": "ROLE_USER",
      "parts": [{ "text": "Book a flight from JFK to LHR departing Sept 15..." }]
    }
  }
}
```

**Wire format (follow-up turn)** — same `task_id` and `context_id` are echoed back
so the server knows this message belongs to an existing conversation:

```json
{
  "message": {
    "task_id":    "t-abc123",
    "context_id": "ctx-xyz789",
    "role":       "ROLE_USER",
    "parts": [{ "text": "2 passengers, economy class" }]
  }
}
```

---

## 4. Phase 2 — A2A Server Receives the Request

The request passes through the A2A SDK layer before any of our code runs.

```
HTTP POST /
    │
    ▼
FastAPI  (server/main.py)
    │
    ▼
JsonRpcDispatcher  [a2a-sdk]
    │  Parses the JSON-RPC envelope
    │  Validates the protocol version header
    │
    ▼
DefaultRequestHandlerV2  [a2a-sdk]
    │  If task_id present  → loads existing task from InMemoryTaskStore
    │  If no task_id       → creates a new task, assigns task_id + context_id
    │  Creates an EventQueue for this execution
    │
    ▼
FlightBookingExecutor.execute(context, event_queue)   ← our code starts here
```

The SDK hands our executor two objects:

| Object | Contents |
|---|---|
| `RequestContext` | Current message, task_id, context_id, full conversation history from `InMemoryTaskStore` |
| `EventQueue` | Async queue — we write events in, the SDK streams them to the supervisor as SSE |

**Wiring code:** [`server/main.py`](../server/main.py) connects `DefaultRequestHandlerV2`,
`FlightBookingExecutor`, `InMemoryTaskStore`, and `InMemoryQueueManager` at startup.

---

## 5. Phase 3 — Task Handler Runs

`FlightBookingExecutor.execute()` in [`server/task_handler.py`](../server/task_handler.py)
does three things in order:

### Step 3a — Emit WORKING immediately

```python
await event_queue.enqueue_event(
    _build_status_event(task_id, context_id, TASK_STATE_WORKING)
)
```

The supervisor sees this instantly via SSE — before any LLM call happens.

### Step 3b — Rebuild the full conversation

```python
conversation = _extract_conversation_history(context)
```

`_extract_conversation_history()` produces the message list the model needs:

1. Reads `context.current_task.history` — all messages saved by the SDK across every
   previous turn for this task
2. Converts each message's `Part.text` fields into `{"role": ..., "content": ...}` dicts
3. Appends the **current** user message from `context.get_user_input()`

Example result on turn 2:
```python
[
  {"role": "user",      "content": "I want to fly from JFK to London"},
  {"role": "assistant", "content": "What date, how many passengers, and cabin class?"},
  {"role": "user",      "content": "September 15, 2 passengers, economy"},
]
```

### Step 3c — Call the agent

```python
result = run_booking_agent(conversation)
```

Execution passes to `agent/agent.py`. The task handler waits for the result and
emits the appropriate events (Phase 5).

---

## 6. Phase 4 — OpenAI Tool-Calling Agent

`run_booking_agent()` in [`agent/agent.py`](../agent/agent.py) is a single function —
**one OpenAI API call per turn**. No graph, no orchestration, no intermediate steps.

### The tool definition

A `submit_booking_details` function is registered with the model. Its JSON schema
declares every field the booking requires:

```python
SUBMIT_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_booking_details",
        "parameters": {
            "type": "object",
            "properties": {
                "origin":          {"type": "string"},
                "destination":     {"type": "string"},
                "departure_date":  {"type": "string"},        # YYYY-MM-DD
                "return_date":     {"type": "string"},        # optional
                "passengers":      {"type": "integer"},
                "cabin_class":     {"enum": ["economy","business","first"]},
                "passenger_names": {"type": "array", "items": {"type": "string"}},
                "contact_email":   {"type": "string"},
                "summary":         {"type": "string"},        # model writes this
            },
            "required": ["origin","destination","departure_date","passengers",
                         "cabin_class","passenger_names","contact_email","summary"]
        }
    }
}
```

### The API call

```python
response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "system", "content": SYSTEM_PROMPT}] + conversation,
    tools=[SUBMIT_TOOL],
    tool_choice="auto",
)
```

### What the model decides — autonomously

The model reads the entire conversation and decides by itself:

```
    All required fields present in the conversation?
               /                       \
             YES                        NO
              │                          │
  Calls submit_booking_details      Returns a plain-text question
  with all fields + a summary       asking for the missing fields
  finish_reason = "tool_calls"      finish_reason = "stop"
```

There is no separate extraction pass, no Python completeness check, no second call
to write a summary. The model handles all of it in one shot.

### Result returned to the task handler

```python
choice = response.choices[0]

if choice.finish_reason == "tool_calls":
    final_details = json.loads(choice.message.tool_calls[0].function.arguments)
    return {"all_collected": True,  "next_question": None, "final_details": final_details}

return {"all_collected": False, "next_question": choice.message.content, "final_details": None}
```

---

## 7. Phase 5 — Two Possible Outcomes

Back in the task handler, the agent result determines which events are emitted.

### Outcome A — Fields missing → `INPUT_REQUIRED`

```python
await event_queue.enqueue_event(
    _build_status_event(
        task_id, context_id,
        TASK_STATE_INPUT_REQUIRED,
        message_text=result["next_question"]
    )
)
```

SSE payload the supervisor receives:
```json
{
  "result": {
    "status": {
      "state": "TASK_STATE_INPUT_REQUIRED",
      "message": {
        "parts": [{ "text": "What date would you like to travel, and how many passengers?" }]
      }
    }
  }
}
```

The supervisor reads the question text, sends another message (Phase 1 again), and
the loop continues on the same task.

### Outcome B — All fields collected → `COMPLETED`

Two events are emitted back-to-back:

**Event 1 — Artifact** (the structured result):
```python
await event_queue.enqueue_event(
    _build_artifact_event(task_id, context_id, summary, details)
)
```

The artifact has two parts so the supervisor can use whichever it needs:
- `text` part — the human-readable summary the model wrote
- `data` part — the complete `FlightBookingDetails` as JSON (`media_type: application/json`)

```json
{
  "artifact": {
    "artifactId": "flight-booking-result",
    "name": "Flight Booking Details",
    "parts": [
      {"text": "Round trip from JFK to LHR on Sep 15–22, 2 economy passengers."},
      {"text": "{\"origin\":\"JFK\",\"destination\":\"LHR\",...}", "mediaType": "application/json"}
    ]
  }
}
```

**Event 2 — COMPLETED status:**
```python
await event_queue.enqueue_event(
    _build_status_event(task_id, context_id, TASK_STATE_COMPLETED, summary)
)
```

Session ends. The supervisor has the full structured booking.

---

## 8. Phase 6 — Multi-Turn: Supervisor Replies

`INPUT_REQUIRED` does not end the session. The supervisor sends the missing
information as a new message on the **same task** (same `task_id`):

```
Turn 1  Supervisor → "I want to fly from JFK to London"
        Agent      ← INPUT_REQUIRED: "What date, how many passengers, and cabin class?"

Turn 2  Supervisor → "Sept 15, 2 passengers, economy"         (same task_id)
        Agent      ← INPUT_REQUIRED: "Passenger names and contact email?"

Turn 3  Supervisor → "John Smith & Jane Smith, john@example.com"  (same task_id)
        Agent      ← COMPLETED + Artifact (full FlightBookingDetails JSON)
```

On every turn `DefaultRequestHandlerV2` loads the accumulated history from
`InMemoryTaskStore` and puts it in `RequestContext`. The task handler rebuilds the
full conversation so the model always sees every message from the beginning — that
is how it knows which fields are already provided.

---

## 9. Complete Sequence Diagram

```
Supervisor Agent          FastAPI + A2A SDK        OpenAI gpt-4o
      │                          │                       │
      │─GET /.well-known/agent-card.json─>│              │
      │<─── AgentCard JSON ──────────────│              │
      │                          │                       │
      │─ POST / "Book JFK→LHR" ─>│                       │
      │                          │─ create Task          │
      │                          │─ execute()            │
      │<── SSE: WORKING ─────────│                       │
      │                          │─ chat.completions.create() ─>│
      │                          │  [system + 1 user msg]       │
      │                          │  tools=[submit_booking_details]│
      │                          │<─ text: "Date? Pax? Class?" ─│
      │<── SSE: INPUT_REQUIRED ──│                       │
      │    "Date? Pax? Class?"   │                       │
      │                          │                       │
      │─ POST / "Sept 15, 2, economy" ─>│  (same task_id)│
      │                          │─ load history         │
      │                          │─ execute()            │
      │<── SSE: WORKING ─────────│                       │
      │                          │─ chat.completions.create() ─>│
      │                          │  [system + 3-turn history]   │
      │                          │<─ text: "Names & email?" ───│
      │<── SSE: INPUT_REQUIRED ──│                       │
      │    "Names & email?"      │                       │
      │                          │                       │
      │─ POST / "John Smith, john@…" ─>│  (same task_id) │
      │                          │─ load history         │
      │                          │─ execute()            │
      │<── SSE: WORKING ─────────│                       │
      │                          │─ chat.completions.create() ─>│
      │                          │  [system + 5-turn history]   │
      │                          │  all fields now present      │
      │                          │<─ tool_call: submit_booking_details({…})─│
      │<── SSE: Artifact ────────│                       │
      │    (text + JSON)         │                       │
      │<── SSE: COMPLETED ───────│                       │
      │                          │                       │
   [Done] Supervisor has FlightBookingDetails JSON
```

---

## 10. Data Flow Across Layers

```
Layer                         Input                        Output
──────────────────────────────────────────────────────────────────────────────
supervisor_client/client.py   User intent string           FlightBookingDetails dict

a2a-sdk                       HTTP POST (JSON-RPC)         SSE stream of events
DefaultRequestHandlerV2                                    (Task, StatusUpdate, Artifact)

server/task_handler.py        RequestContext               EventQueue events:
FlightBookingExecutor         (message + history)          WORKING → ARTIFACT + COMPLETED
                                                           or INPUT_REQUIRED

agent/agent.py                conversation list            {all_collected,
run_booking_agent()           [{role, content}, ...]       next_question,
                                                           final_details}

OpenAI gpt-4o                 system prompt +              tool_call → structured JSON
(tool calling)                conversation history +       or text → follow-up question
                              submit_booking_details schema

agent/schemas.py              raw dict from tool args      FlightBookingDetails (validated)
```

---

## 11. State That Persists Between Turns

`InMemoryTaskStore` (a2a-sdk) holds everything needed to resume a task:

| Field | What it holds |
|---|---|
| `task.id` | Unique identifier — links all messages across turns |
| `task.context_id` | Groups related tasks |
| `task.history` | Every `Message` object (user + agent) from all turns |
| `task.status` | Current state: `WORKING`, `INPUT_REQUIRED`, `COMPLETED`, … |
| `task.artifacts` | Artifacts already emitted for this task |

When the supervisor sends a follow-up with the same `task_id`, the SDK loads the
stored task into `RequestContext.current_task`. The task handler reads `task.history`
to reconstruct the full conversation for the model.

> **Production note:** `InMemoryTaskStore` is in-memory only — a server restart loses
> all task history. Replace it with a database-backed store for production deployments.

---

## 12. Key Files Quick Reference

| File | What it does |
|---|---|
| [`server/main.py`](../server/main.py) | FastAPI app; wires all A2A SDK components together |
| [`server/agent_card.py`](../server/agent_card.py) | Defines agent identity, skills, and capabilities |
| [`server/task_handler.py`](../server/task_handler.py) | `FlightBookingExecutor` — bridges A2A ↔ OpenAI; emits SSE events |
| [`agent/agent.py`](../agent/agent.py) | Single `run_booking_agent()` call using OpenAI tool calling |
| [`agent/schemas.py`](../agent/schemas.py) | `FlightBookingDetails` Pydantic model for output validation |
| [`supervisor_client/client.py`](../supervisor_client/client.py) | Sample supervisor: discovers agent, sends tasks, handles multi-turn loop |

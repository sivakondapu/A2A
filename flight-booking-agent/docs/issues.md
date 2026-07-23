# Issues Faced and Fixed

A chronological log of every issue encountered during development and dockerisation,
what caused it, and how it was resolved.

---

## Issue 1 — `a2a/` folder shadowed the installed SDK package

**Phase:** Project setup  
**File affected:** Project directory structure

### What happened
When any file wrote `import a2a`, Python resolved the import to the local `a2a/`
folder inside the project instead of the installed `a2a-sdk` package.

### Why it happened
Python always searches the project root directory first in `sys.path`. A local
folder named `a2a/` with an `__init__.py` is a valid Python package and takes
priority over any installed package with the same name.

### Fix
Renamed the local `a2a/` folder to `server/`. The installed SDK is now found
correctly and our server-side code lives under a non-conflicting name.

---

## Issue 2 — `add_a2a_routes_to_fastapi` crashed with `AttributeError`

**Phase:** FastAPI server wiring  
**File affected:** `server/main.py`

### What happened
```
AttributeError: 'google._upb._message.FieldDescriptor' object has no attribute 'is_repeated'
```
The SDK helper `add_a2a_routes_to_fastapi()` failed during its internal OpenAPI
schema generation step.

### Why it happened
A bug in the SDK's `_proto_schema.py` — it called `.is_repeated` on a protobuf
`FieldDescriptor` object which does not expose that attribute in the installed
protobuf version.

### Fix
Bypassed `add_a2a_routes_to_fastapi()` entirely. The routes it creates are plain
Starlette `Route` objects, so we registered them directly with `app.add_route()`:

```python
for route in create_agent_card_routes(agent_card):
    app.add_route(route.path, route.endpoint, methods=list(route.methods or ["GET"]))
for route in create_jsonrpc_routes(request_handler, rpc_url="/"):
    app.add_route(route.path, route.endpoint, methods=list(route.methods or ["POST"]))
```

---

## Issue 3 — LangGraph was replaced with OpenAI tool calling

**Phase:** Agent design  
**Files affected:** `agent/agent.py`, `agent/prompts.py`, `agent/schemas.py`, `requirements.txt`

### What happened
The original implementation used a LangGraph graph with three nodes
(`extract_details` → `ask_for_missing` / `summarize`). This required three
separate Claude API calls per turn and an explicit Python function to check
which fields were missing.

### Why it was changed
The design was unnecessarily complex. OpenAI tool calling achieves the same
result in one API call per turn:
- Define `submit_booking_details` as a tool with the full schema
- The model autonomously decides whether to ask for missing fields or call the tool
- When the tool is called, the model also writes the summary itself

### Fix
Replaced the entire LangGraph graph with a single `run_booking_agent()` function
(70 lines vs 184). Removed `langchain-anthropic`, `langgraph`, `langchain-core`,
and `anthropic` from `requirements.txt`. Added `openai`.

---

## Issue 4 — `sse_starlette` missing inside Docker container

**Phase:** Dockerisation  
**File affected:** `requirements.txt`

### What happened
Container exited immediately with:
```
ModuleNotFoundError: No module named 'sse_starlette'
```

### Why it happened
`sse_starlette` is an optional dependency of `a2a-sdk`, grouped under the
`http-server` extras. It was installed on the host machine as a transitive
dependency of something else but was not pulled in by `pip install a2a-sdk`
alone inside the clean Docker image.

### Fix
Added `a2a-sdk[http-server]` to `requirements.txt` alongside `a2a-sdk`:
```
a2a-sdk
a2a-sdk[http-server]
```

---

## Issue 5 — Wrong JSON-RPC method name in sanity tests

**Phase:** Sanity testing  
**File affected:** `tests/test_sanity.py`

### What happened
```json
{"error": {"code": -32601, "message": "Method not found"}}
```
The sanity test sent `"method": "message/send"` and received a method-not-found
error.

### Why it happened
`message/send` is the A2A protocol v0.3 method name. The SDK v1.1.0 uses
gRPC-style method names:
- `SendMessage` — synchronous, returns a single JSON response
- `SendStreamingMessage` — streaming, returns SSE

### Fix
Changed the test helper to use `SendStreamingMessage` for SSE tests and
`SendMessage` for the single-response test:
```python
"method": "SendStreamingMessage"
```

---

## Issue 6 — Wrong A2A version header name

**Phase:** Sanity testing  
**File affected:** `tests/test_sanity.py`

### What happened
```json
{"error": {"code": -32009, "message": "A2A version '0.3' is not supported by this handler. Expected version '1.0'."}}
```
Even after fixing the method name, the SDK treated every request as v0.3.

### Why it happened
The SDK reads the version from a request header named `A2A-Version`
(defined in `a2a.utils.constants.VERSION_HEADER`). If this header is absent,
the SDK defaults to `PROTOCOL_VERSION_0_3 = "0.3"`. The tests were sending
`x-a2a-version: 1.0` — a completely different header name — so the SDK never
saw the version and defaulted to 0.3.

### Fix
Changed the header to the correct name:
```python
headers={"Content-Type": "application/json", "A2A-Version": "1.0"}
```

---

## Issue 7 — `messageId` required field missing from request

**Phase:** Sanity testing  
**File affected:** `tests/test_sanity.py`

### What happened
```json
{"error": {"code": -32602, "message": "Validation failed",
  "data": [{"field": "message.message_id", "message": "Field is required."}]}}
```

### Why it happened
The A2A protocol v1.0 `Message` proto has `message_id` as a required field.
The test helpers were not including it.

### Fix
Added a UUID-generated `messageId` to every outgoing message:
```python
import uuid
"message": {
    "messageId": str(uuid.uuid4()),
    "role": "ROLE_USER",
    "parts": [{"text": message_text}],
}
```

---

## Issue 8 — Agent executor must emit a `Task` object before any status events

**Phase:** Sanity testing / A2A protocol compliance  
**File affected:** `server/task_handler.py`

### What happened
```json
{"error": {"code": -32006,
  "message": "Agent should enqueue Task before TaskStatusUpdateEvent event"}}
```

### Why it happened
The A2A streaming protocol requires the executor to enqueue a `Task` object as
the very first event. This establishes the task in the stream and gives the
client a task ID and context ID to track. Emitting a `TaskStatusUpdateEvent`
before the `Task` object violates the protocol.

### Fix
Added a `Task` enqueue at the top of `FlightBookingExecutor.execute()` before
any status event:

```python
initial_task = Task(id=task_id, context_id=context_id)
initial_task.status.CopyFrom(TaskStatus(state=TaskState.TASK_STATE_WORKING))
await event_queue.enqueue_event(initial_task)
```

---

## Issue 9 — SSE event structure mismatch in test parser

**Phase:** Sanity testing  
**File affected:** `tests/test_sanity.py`

### What happened
Tests reported `states = []` even though the SSE stream was delivering events
correctly. The events were being collected but `extract_states()` returned an
empty list.

### Why it happened
The test parser looked for `result.status.state` but the SDK wraps events
differently:

| Event type | Actual JSON key path |
|---|---|
| Initial task | `result.task.status.state` |
| Status updates | `result.statusUpdate.status.state` |
| Artifact | `result.artifactUpdate.artifact` |

### Fix
Rewrote `extract_states()` to check both paths:
```python
task_status = result.get("task", {}).get("status", {})
update_status = result.get("statusUpdate", {}).get("status", {})
```
Updated artifact lookup to use `result["artifactUpdate"]["artifact"]` and
`INPUT_REQUIRED` message lookup to use `result["statusUpdate"]["status"]["message"]`.

---

## Issue 10 — Origin field assertion too strict

**Phase:** Sanity testing  
**File affected:** `tests/test_sanity.py`

### What happened
```
AssertionError: assert 'NEW YORK JFK' in ('JFK', 'NEW YORK')
```
The model returned `"New York JFK"` as the origin value, which is a valid and
natural response to the input `"New York (JFK)"`.

### Why it happened
The test assertion used an exact-match check against a fixed set of strings,
not accounting for the model having freedom in how it formats the origin field.

### Fix
Changed to a substring check:
```python
assert "JFK" in details.get("origin", "").upper() or \
       "NEW YORK" in details.get("origin", "").upper()
```

---

## Summary

| # | Issue | Root cause | Fix |
|---|---|---|---|
| 1 | `a2a/` folder shadowed SDK | Python `sys.path` priority | Renamed to `server/` |
| 2 | `add_a2a_routes_to_fastapi` crashed | SDK bug in proto schema generation | Used `app.add_route()` directly |
| 3 | LangGraph too complex | Over-engineered design | Replaced with single OpenAI tool-call |
| 4 | `sse_starlette` missing in Docker | Not pulled in by bare `a2a-sdk` install | Added `a2a-sdk[http-server]` |
| 5 | Wrong JSON-RPC method name | SDK v1.0 uses gRPC-style names | Changed to `SendStreamingMessage` |
| 6 | Wrong version header name | Header is `A2A-Version`, not `x-a2a-version` | Fixed header name in tests |
| 7 | `messageId` missing from request | Required field in v1.0 proto | Added `uuid4()` generated ID |
| 8 | `Task` must be emitted first | A2A streaming protocol requirement | Added `Task` enqueue before status events |
| 9 | SSE event structure mismatch | SDK wraps under `task`/`statusUpdate`/`artifactUpdate` | Fixed parser key paths |
| 10 | Origin assertion too strict | Model formats field freely | Changed to substring check |

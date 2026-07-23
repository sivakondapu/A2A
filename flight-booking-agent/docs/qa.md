# Flight Booking Agent — Q&A

Answers to all questions discussed during development, collected in one place
for future reference.

---

## Table of Contents

1. [Why did we rename the `a2a/` folder to `server/`?](#1-why-did-we-rename-the-a2a-folder-to-server)
2. [Why did we replace LangGraph with OpenAI tool calling?](#2-why-did-we-replace-langgraph-with-openai-tool-calling)
3. [What route URLs do the two loops in `main.py` create?](#3-what-route-urls-do-the-two-loops-in-mainpy-create)
4. [Is `request_handler` a reserved word?](#4-is-request_handler-a-reserved-word)
5. [If the variable name doesn't matter, how does the system know which handler to execute?](#5-if-the-variable-name-doesnt-matter-how-does-the-system-know-which-handler-to-execute)
6. [Why do we explicitly check `finish_reason` in `agent.py`? Is the model not capable of deciding on its own?](#6-why-do-we-explicitly-check-finish_reason-in-agentpy-is-the-model-not-capable-of-deciding-on-its-own)
7. [So we are just reading the model's decision and forwarding it to the supervisor — is that right?](#7-so-we-are-just-reading-the-models-decision-and-forwarding-it-to-the-supervisor--is-that-right)
8. [How does the EventQueue work in the background and what is its role?](#8-how-does-the-eventqueue-work-in-the-background-and-what-is-its-role)
9. [What does `_build_status_event` do?](#9-what-does-_build_status_event-do)

---

## 1. Why did we rename the `a2a/` folder to `server/`?

**Question:** The plan had an `a2a/` folder — why was it renamed to `server/`?

**Answer:**

The installed A2A SDK package is also named `a2a`. Python resolves imports by
searching `sys.path` — and the project's root directory is always first. So when
any file wrote `import a2a`, Python would find the local `a2a/` folder before the
installed SDK package, silently ignoring the SDK entirely.

Renaming the folder to `server/` removes the conflict. The folder contains the
server-side wiring (AgentCard, TaskHandler, FastAPI app) and `server/` is a more
descriptive name anyway.

```
Before (broken):
  import a2a  →  finds  flight-booking-agent/a2a/__init__.py  ← wrong

After (correct):
  import a2a  →  finds  site-packages/a2a/__init__.py         ← SDK
  from server import ...  →  finds  flight-booking-agent/server/  ← our code
```

---

## 2. Why did we replace LangGraph with OpenAI tool calling?

**Question:** The original implementation used LangGraph. Why was it replaced?

**Answer:**

LangGraph was overkill for this use case. The original graph had three nodes:

```
extract_details  →  ask_for_missing  →  END   (input required)
extract_details  →  summarize        →  END   (completed)
```

This required **three separate Claude API calls per turn**:
1. One call to extract fields from the conversation into JSON
2. One call to generate a follow-up question (if fields were missing)
3. One call to write a human-readable summary (if complete)

Plus it needed an explicit Python function (`missing_fields()`) to check
which fields were still absent — logic that the model can do itself.

**With OpenAI tool calling**, all of that collapses into **one call per turn**:

- Define `submit_booking_details` as a tool with the full schema
- Tell the model: *"call this tool when you have everything, otherwise ask"*
- The model autonomously decides which fields are missing, asks for them
  conversationally, and when complete, calls the tool with all fields
  **and** writes the summary — all in a single response

Result: simpler code (70 lines vs 184), fewer API calls, and the model's
natural language ability handles the conversation better than a scripted graph.

---

## 3. What route URLs do the two loops in `main.py` create?

**Question:** What URLs are registered by this code?

```python
for route in create_agent_card_routes(agent_card):
    app.add_route(route.path, route.endpoint, methods=list(route.methods or ["GET"]))
for route in create_jsonrpc_routes(request_handler, rpc_url="/"):
    app.add_route(route.path, route.endpoint, methods=list(route.methods or ["POST"]))
```

**Answer:**

Exactly two routes are registered:

| URL | Method | Purpose |
|---|---|---|
| `/.well-known/agent-card.json` | GET | Agent discovery — returns the AgentCard JSON |
| `/` | POST | Task submission — receives JSON-RPC 2.0 requests, streams SSE responses |

The path `/.well-known/agent-card.json` is the default constant inside
`create_agent_card_routes`. The path `/` comes directly from the `rpc_url="/"`
argument passed to `create_jsonrpc_routes`.

You can verify this — when the app starts, printing `app.routes` shows:

```
/.well-known/agent-card.json   ← loop 1
/                              ← loop 2
/health                        ← our own health check
/openapi.json, /docs, /redoc   ← FastAPI built-ins
```

---

## 4. Is `request_handler` a reserved word?

**Question:** Do we have to name the variable `request_handler`, or can we use any name?

**Answer:**

`request_handler` is just a regular Python variable name — not a reserved word,
not a special A2A keyword. You can call it anything:

```python
# All of these are identical
handler = DefaultRequestHandlerV2(...)
my_handler = DefaultRequestHandlerV2(...)
request_handler = DefaultRequestHandlerV2(...)
rh = DefaultRequestHandlerV2(...)
```

The name only has scope inside the `create_app()` function. What matters is not
the name but the object it holds — see Q5.

---

## 5. If the variable name doesn't matter, how does the system know which handler to execute?

**Question:** If we can name the variable anything, how does the system identify
which handler to call when a request arrives?

**Answer:**

The system identifies the handler by **object reference**, not by variable name.
When Python evaluates an expression like `create_jsonrpc_routes(request_handler, ...)`,
it doesn't pass the string `"request_handler"` — it passes the actual object in
memory that the variable points to.

The chain works like this:

```
1. You create the object
   request_handler = DefaultRequestHandlerV2(agent_executor=executor, ...)

2. You pass the object to create_jsonrpc_routes()
   The SDK receives the object itself, not its name
   It creates: JsonRpcDispatcher(request_handler=<that object>)

3. The Route stores a direct reference to dispatcher.handle_requests method
   Route(path="/", endpoint=dispatcher.handle_requests)

4. When POST / arrives, FastAPI calls dispatcher.handle_requests()
   which calls request_handler.handle_send_message()
   which calls executor.execute()  ← your FlightBookingExecutor
```

The name `request_handler` disappears after the function runs. What persists
inside the Route object is a direct pointer to the method in memory.

Think of it like a phone number: the name in your contacts doesn't affect who
picks up. What matters is the number (the object reference) itself.

---

## 6. Why do we explicitly check `finish_reason` in `agent.py`? Is the model not capable of deciding on its own?

**Question:** We check `if choice.finish_reason == "tool_calls"` to detect whether
all fields are collected. Doesn't this mean we are handling the missing fields
explicitly, rather than letting the model decide?

**Answer:**

The model **is** deciding entirely on its own — we are only reading its decision.

There is zero logic in `agent.py` about which fields are missing. No field list,
no completeness check, no Python rules. The model reads the full conversation,
figures out what is still needed, and either:

- Calls `submit_booking_details` (all fields present), or
- Returns a text question (fields still missing)

The `finish_reason` check is purely a **format translation**:

```python
# NOT: "is the booking complete?" — the model already decided that
# YES: "what did the model return, and how do I pass it to the task handler?"

if choice.finish_reason == "tool_calls":
    # model said: I have everything → extract the structured data
else:
    # model said: I need more info  → extract the question text
```

The reason we need even this small check is a **boundary problem**: the model
cannot directly write to the A2A `EventQueue`. Something must translate the model's
output (text or tool call) into A2A protocol events (`INPUT_REQUIRED` or `COMPLETED`).
That translation is the only job of those five lines.

---

## 7. So we are just reading the model's decision and forwarding it to the supervisor — is that right?

**Question:** So technically, we tell the agent to call the tool only when it has
all the details — and we take that output to decide what to communicate to the
supervisor agent?

**Answer:**

Yes, exactly right.

```
We tell the model:
  "Collect all fields. When you have everything, call submit_booking_details.
   Until then, just ask questions."

                      ↓

Model runs autonomously, decides on its own:

  Has everything  →  calls submit_booking_details({...all fields + summary...})
  Missing fields  →  returns a text question

                      ↓

We read that decision (finish_reason check):

  tool_calls  →  tell supervisor: COMPLETED + here is the structured data
  stop        →  tell supervisor: INPUT_REQUIRED + here is the question
```

We set the rules once (in the system prompt and tool definition). The model
enforces those rules turn by turn. We just observe the outcome and forward it
in the correct A2A format. That is the entire job of the last 5 lines of `agent.py`.

---

## 8. How does the EventQueue work in the background and what is its role?

**Question:** How does the EventQueue work and what role does it play?

**Answer:**

The `EventQueue` is the pipe that connects your agent code to the live HTTP
response streaming back to the supervisor.

**The full picture:**

```
Your code (task_handler.py)       A2A SDK internals          Supervisor
───────────────────────────       ─────────────────          ──────────

await event_queue
  .enqueue_event(WORKING)   ───>  async queue in memory  →   SSE chunk 1

await event_queue
  .enqueue_event(ARTIFACT)  ───>  SDK reads continuously  →   SSE chunk 2
                                  and serialises each
await event_queue                 event to JSON as it
  .enqueue_event(COMPLETED) ───>  arrives               →   SSE chunk 3
                                                             (connection closes)
```

**Key points:**

1. **You never open or close the HTTP response.** The SDK opened it before calling
   `execute()` and keeps it open until your method returns.

2. **Events stream immediately.** The moment you call `enqueue_event(WORKING)`,
   the supervisor receives that SSE chunk — you don't wait until the end.

3. **It decouples your logic from the transport.** Your executor knows nothing
   about HTTP, SSE, or JSON serialisation. It just drops events into the queue.

4. **Order is guaranteed.** Events arrive at the supervisor in exactly the order
   you enqueue them — `WORKING` first, then `ARTIFACT`, then `COMPLETED`.

5. **The SDK creates it — you never instantiate it.** `DefaultRequestHandlerV2`
   creates one `EventQueue` per request and injects it into `execute()`. Once
   your method returns, the SDK closes the HTTP connection.

In one sentence: **EventQueue is a write-only async buffer that lets your agent
push status updates and results at any point during execution, while the SDK
takes care of streaming them live to the supervisor.**

---

## 9. What does `_build_status_event` do?

**Question:** What does the `_build_status_event` helper function do?

**Answer:**

It builds a **status update packet** to tell the supervisor what state the task
is currently in. Nothing more.

**The function signature:**

```python
def _build_status_event(
    task_id: str,
    context_id: str,
    state: TaskState.ValueType,       # WORKING / COMPLETED / INPUT_REQUIRED / FAILED
    message_text: str | None = None   # optional text to attach
) -> TaskStatusUpdateEvent:
```

**What it builds, step by step:**

```python
# Step 1 — create a status with the given state
status = TaskStatus(state=TASK_STATE_INPUT_REQUIRED)

# Step 2 — if a message text was provided, wrap it in A2A Message format
Part(text="What date would you like to travel?")
  → Message(role=ROLE_AGENT, parts=[that part])
    → attached to status.message

# Step 3 — wrap in a TaskStatusUpdateEvent (the type the EventQueue expects)
TaskStatusUpdateEvent(task_id=..., context_id=..., status=status)
```

**What the supervisor does with the `state` field:**

| State | Supervisor behaviour |
|---|---|
| `WORKING` | "Agent is processing — keep the connection open" |
| `INPUT_REQUIRED` | "Read the message text — it's a question I need to answer" |
| `COMPLETED` | "Done — look for the artifact event that came just before this" |
| `FAILED` | "Something went wrong — read the message text for the error" |
| `CANCELED` | "Task was canceled" |

`_build_status_event` exists purely to avoid repeating that 3-step assembly
every time a status needs to be sent. It is a private helper (hence the `_`
prefix) with no logic of its own.

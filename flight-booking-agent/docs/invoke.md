# Testing the Flight Booking Agent

**Base URL:** `https://34euxmcqnp.ap-south-1.awsapprunner.com`

---

## Method names (JSON-RPC)

The A2A SDK registers these exact method names — case-sensitive:

| Method | Transport | Use in |
|--------|-----------|--------|
| `SendMessage` | Regular JSON response | **Postman** |
| `SendStreamingMessage` | SSE stream | curl |

Use `SendMessage` in Postman — it returns a plain JSON response once the agent finishes, no streaming required.

---

## 1 — Health check

**GET** `https://34euxmcqnp.ap-south-1.awsapprunner.com/health`

```json
{"status": "ok", "agent": "flight-booking-agent"}
```

---

## 2 — Agent card

**GET** `https://34euxmcqnp.ap-south-1.awsapprunner.com/.well-known/agent-card.json`

---

## 3 — Postman setup (SendMessage)

| Field | Value |
|-------|-------|
| Method | `POST` |
| URL | `https://34euxmcqnp.ap-south-1.awsapprunner.com/flight` |
| Header `Content-Type` | `application/json` |
| Header `A2A-Version` | `1.0` |
| Body | raw → JSON |

### First message

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-001",
      "role": "ROLE_USER",
      "parts": [{ "text": "hello I want to book a flight" }]
    }
  }
}
```

### Response — agent asks for details

```json
{
  "id": 1,
  "jsonrpc": "2.0",
  "result": {
    "task": {
      "id": "<task_id>",
      "contextId": "<context_id>",
      "status": {
        "state": "TASK_STATE_INPUT_REQUIRED",
        "message": {
          "parts": [{ "text": "Sure! Could you share your origin, destination, travel date, number of passengers, and cabin class?" }]
        }
      }
    }
  }
}
```

> Copy `id` (task_id) and `contextId` (context_id) — paste them into every follow-up message.

---

## 4 — Multi-turn conversation

### Turn 2 — provide flight details

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-002",
      "taskId": "<paste task_id here>",
      "contextId": "<paste context_id here>",
      "role": "ROLE_USER",
      "parts": [{ "text": "Hyderabad to Delhi, August 10 2025, 2 passengers, economy" }]
    }
  }
}
```

### Turn 3 — provide names and email

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-003",
      "taskId": "<paste task_id here>",
      "contextId": "<paste context_id here>",
      "role": "ROLE_USER",
      "parts": [{ "text": "Ravi Kumar and Priya Kumar, ravi.kumar@example.com" }]
    }
  }
}
```

### Final response — booking complete

```json
{
  "id": 3,
  "jsonrpc": "2.0",
  "result": {
    "task": {
      "id": "<task_id>",
      "contextId": "<context_id>",
      "status": {
        "state": "TASK_STATE_COMPLETED",
        "message": {
          "parts": [{ "text": "Economy flight from HYD to DEL on Aug 10 for 2 passengers." }]
        }
      },
      "artifacts": [{
        "artifactId": "flight-booking-result",
        "name": "Flight Booking Details",
        "parts": [
          { "text": "Economy flight from HYD to DEL on Aug 10 for 2 passengers." },
          { "text": "{\"origin\":\"HYD\",\"destination\":\"DEL\",\"departure_date\":\"2025-08-10\",\"passengers\":2,\"cabin_class\":\"economy\",\"passenger_names\":[\"Ravi Kumar\",\"Priya Kumar\"],\"contact_email\":\"ravi.kumar@example.com\"}", "mediaType": "application/json" }
        ]
      }]
    }
  }
}
```

---

## 5 — One-shot (all details upfront)

Provide everything in one message — agent completes in a single round-trip:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-001",
      "role": "ROLE_USER",
      "parts": [{ "text": "Book economy class from Hyderabad (HYD) to Delhi (DEL) on August 10 2025 for 2 passengers. Names: Ravi Kumar and Priya Kumar. Email: ravi.kumar@example.com" }]
    }
  }
}
```

---

## 6 — curl with SSE streaming (optional)

If you want to see events stream in real time, use `SendStreamingMessage` via curl:

```bash
curl -X POST https://34euxmcqnp.ap-south-1.awsapprunner.com/flight \
  -H "Content-Type: application/json" \
  -H "A2A-Version: 1.0" \
  -H "Accept: text/event-stream" \
  --no-buffer \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "SendStreamingMessage",
    "params": {
      "message": {
        "role": "ROLE_USER",
        "parts": [{ "text": "hello I want to book a flight" }]
      }
    }
  }'
```

---

## Fields the agent collects

| Field | Example |
|-------|---------|
| Origin | `HYD` or `Hyderabad` |
| Destination | `DEL` or `Delhi` |
| Departure date | `August 10 2025` or `2025-08-10` |
| Return date | optional |
| Passengers | `2` |
| Cabin class | `economy` / `business` / `first` |
| Passenger names | `Ravi Kumar, Priya Kumar` |
| Contact email | `ravi.kumar@example.com` |

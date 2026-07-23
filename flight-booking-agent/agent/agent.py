from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI

SYSTEM_PROMPT = """You are a flight booking assistant. Collect the following details from the user:

Required:
- origin         — departure city or airport code
- destination    — arrival city or airport code
- departure_date — in YYYY-MM-DD format
- passengers     — number of passengers (1–9)
- cabin_class    — economy, business, or first
- passenger_names — full name of every passenger as a list
- contact_email  — contact email address

Optional:
- return_date — in YYYY-MM-DD format (omit for one-way trips)

Ask for missing information naturally. Once you have ALL required fields, call
submit_booking_details — do not call it before then."""

SUBMIT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "submit_booking_details",
        "description": "Submit the complete, validated flight booking details.",
        "parameters": {
            "type": "object",
            "properties": {
                "origin":          {"type": "string"},
                "destination":     {"type": "string"},
                "departure_date":  {"type": "string", "description": "YYYY-MM-DD"},
                "return_date":     {"type": "string", "description": "YYYY-MM-DD, omit for one-way"},
                "passengers":      {"type": "integer", "minimum": 1, "maximum": 9},
                "cabin_class":     {"type": "string", "enum": ["economy", "business", "first"]},
                "passenger_names": {"type": "array", "items": {"type": "string"}},
                "contact_email":   {"type": "string"},
                "summary":         {"type": "string", "description": "2-3 sentence human-readable booking summary"},
            },
            "required": [
                "origin", "destination", "departure_date",
                "passengers", "cabin_class", "passenger_names",
                "contact_email", "summary",
            ],
        },
    },
}


def run_booking_agent(conversation: list[dict[str, str]]) -> dict[str, Any]:
    """
    Run one turn of the booking agent.

    Passes the full conversation history to the model. The model either:
      - Returns a text message asking for missing fields  → input_required
      - Calls submit_booking_details with all fields      → completed

    Returns:
        {
          "all_collected": bool,
          "next_question": str | None,
          "final_details": dict | None,
        }
    """
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + conversation

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        tools=[SUBMIT_TOOL],
        tool_choice="auto",
    )

    choice = response.choices[0]

    if choice.finish_reason == "tool_calls":
        raw = choice.message.tool_calls[0].function.arguments
        final_details = json.loads(raw)
        return {
            "all_collected": True,
            "next_question": None,
            "final_details": final_details,
        }

    return {
        "all_collected": False,
        "next_question": choice.message.content,
        "final_details": None,
    }

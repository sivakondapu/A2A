from __future__ import annotations

import json
import logging

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import (
    Artifact,
    Part,
    Role,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)

from agent.agent import run_booking_agent

logger = logging.getLogger(__name__)


def _build_status_event(
    task_id: str, context_id: str, state: TaskState.ValueType, message_text: str | None = None
) -> TaskStatusUpdateEvent:
    status = TaskStatus(state=state)
    if message_text:
        msg_part = Part(text=message_text)
        from a2a.types import Message
        msg = Message(role=Role.ROLE_AGENT)
        msg.parts.append(msg_part)
        status.message.CopyFrom(msg)
    return TaskStatusUpdateEvent(
        task_id=task_id,
        context_id=context_id,
        status=status,
    )


def _build_artifact_event(
    task_id: str, context_id: str, text_summary: str, details_json: dict
) -> TaskArtifactUpdateEvent:
    artifact = Artifact(
        artifact_id="flight-booking-result",
        name="Flight Booking Details",
        description="Collected and validated flight booking information",
    )

    text_part = Part(text=text_summary)
    artifact.parts.append(text_part)

    data_part = Part(text=json.dumps(details_json, indent=2), media_type="application/json")
    artifact.parts.append(data_part)

    return TaskArtifactUpdateEvent(
        task_id=task_id,
        context_id=context_id,
        artifact=artifact,
        last_chunk=True,
    )


def _extract_conversation_history(context: RequestContext) -> list[dict[str, str]]:
    """Rebuild the full conversation from task history + current message."""
    conversation: list[dict[str, str]] = []

    task = context.current_task
    if task and task.history:
        for msg in task.history:
            role = "user" if msg.role == Role.ROLE_USER else "assistant"
            text_parts = [p.text for p in msg.parts if p.HasField("text")]
            if text_parts:
                conversation.append({"role": role, "content": " ".join(text_parts)})

    user_input = context.get_user_input()
    if user_input:
        conversation.append({"role": "user", "content": user_input})

    return conversation


class FlightBookingExecutor(AgentExecutor):
    """A2A AgentExecutor for the flight booking agent."""

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task_id = context.task_id or ""
        context_id = context.context_id or ""

        # A2A protocol requires a Task object to be emitted first before any
        # TaskStatusUpdateEvent — it establishes the task in the stream.
        initial_task = Task(id=task_id, context_id=context_id)
        initial_task.status.CopyFrom(TaskStatus(state=TaskState.TASK_STATE_WORKING))
        await event_queue.enqueue_event(initial_task)

        await event_queue.enqueue_event(
            _build_status_event(task_id, context_id, TaskState.TASK_STATE_WORKING)
        )

        try:
            conversation = _extract_conversation_history(context)
            logger.info("Running booking agent with %d conversation turns", len(conversation))

            result = run_booking_agent(conversation)

            if result["all_collected"] and result["final_details"]:
                details = result["final_details"]
                summary = details.get("summary", "Flight booking details collected.")

                await event_queue.enqueue_event(
                    _build_artifact_event(task_id, context_id, summary, details)
                )
                await event_queue.enqueue_event(
                    _build_status_event(
                        task_id,
                        context_id,
                        TaskState.TASK_STATE_COMPLETED,
                        summary,
                    )
                )

            else:
                question = result.get("next_question") or "Could you please provide more details?"
                await event_queue.enqueue_event(
                    _build_status_event(
                        task_id,
                        context_id,
                        TaskState.TASK_STATE_INPUT_REQUIRED,
                        question,
                    )
                )

        except Exception as exc:
            logger.exception("Error in FlightBookingExecutor: %s", exc)
            await event_queue.enqueue_event(
                _build_status_event(
                    task_id,
                    context_id,
                    TaskState.TASK_STATE_FAILED,
                    f"An error occurred: {exc}",
                )
            )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        task_id = context.task_id or ""
        context_id = context.context_id or ""
        await event_queue.enqueue_event(
            _build_status_event(task_id, context_id, TaskState.TASK_STATE_CANCELED)
        )

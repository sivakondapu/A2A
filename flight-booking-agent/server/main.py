from __future__ import annotations

import logging
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI

from a2a.server.events import InMemoryQueueManager
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore

from server.agent_card import create_agent_card
from server.task_handler import FlightBookingExecutor

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Flight Booking Agent",
        description="A2A-compatible agent that collects and summarizes flight booking details",
        version="1.0.0",
    )

    agent_card = create_agent_card()
    executor = FlightBookingExecutor()
    task_store = InMemoryTaskStore()
    queue_manager = InMemoryQueueManager()

    request_handler = DefaultRequestHandlerV2(
        agent_executor=executor,
        task_store=task_store,
        agent_card=agent_card,
        queue_manager=queue_manager,
    )

    # Mount A2A routes directly (bypasses the broken OpenAPI schema generator in add_a2a_routes_to_fastapi)
    for route in create_agent_card_routes(agent_card):
        app.add_route(route.path, route.endpoint, methods=list(route.methods or ["GET"]))
    for route in create_jsonrpc_routes(request_handler, rpc_url="/flight"):
        app.add_route(route.path, route.endpoint, methods=list(route.methods or ["POST"]))

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "agent": "flight-booking-agent"}

    return app


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("AGENT_HOST", "0.0.0.0")
    port = int(os.environ.get("AGENT_PORT", "8000"))
    uvicorn.run("server.main:app", host=host, port=port, reload=True)

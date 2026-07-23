import os

from a2a.types import AgentCapabilities, AgentCard, AgentSkill


def create_agent_card() -> AgentCard:
    base_url = os.environ.get("AGENT_BASE_URL", "http://localhost:8000")

    skill = AgentSkill(
        id="collect_flight_booking",
        name="Collect Flight Booking Details",
        description=(
            "Collects all required flight booking information from the user "
            "(origin, destination, dates, passengers, cabin class, passenger names, "
            "contact email) and returns a structured summary."
        ),
        tags=["flight", "booking", "travel"],
        examples=[
            "Book a flight from New York to London on July 15 for 2 passengers",
            "I need a business class ticket from SFO to HND",
        ],
        input_modes=["text"],
        output_modes=["text", "data"],
    )

    capabilities = AgentCapabilities(
        streaming=True,
    )

    card = AgentCard(
        name="Flight Booking Agent",
        description=(
            "An AI agent that collects flight booking details through a conversation, "
            "validates the information, and returns a structured booking summary."
        ),
        version="1.0.0",
        capabilities=capabilities,
        default_input_modes=["text"],
        default_output_modes=["text", "data"],
    )
    card.skills.append(skill)

    from a2a.types import AgentInterface
    iface = AgentInterface(url=f"{base_url}/flight")
    card.supported_interfaces.append(iface)

    return card

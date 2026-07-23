from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, field_validator


class FlightBookingDetails(BaseModel):
    origin: str
    destination: str
    departure_date: str
    return_date: Optional[str] = None
    passengers: int
    cabin_class: str
    passenger_names: list[str]
    contact_email: str
    summary: str

    @field_validator("cabin_class")
    @classmethod
    def validate_cabin_class(cls, v: str) -> str:
        allowed = {"economy", "business", "first"}
        if v.lower() not in allowed:
            raise ValueError(f"cabin_class must be one of {allowed}")
        return v.lower()

    @field_validator("passengers")
    @classmethod
    def validate_passengers(cls, v: int) -> int:
        if v < 1 or v > 9:
            raise ValueError("passengers must be between 1 and 9")
        return v

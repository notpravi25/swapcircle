"""Pydantic schemas for Module F – Exchange History and Impact Tracker."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from communication.shared.enums import ExchangeStatus, ExchangeType


class ExchangeEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: UUID
    exchange_id: UUID
    sequence_number: int
    event_type: str
    actor_id: UUID | None
    event_metadata: dict
    is_private_dispute_event: bool
    created_at: datetime


class ExchangeTimelineResponse(BaseModel):
    exchange_id: UUID
    exchange_status: ExchangeStatus
    events: list[ExchangeEventResponse]


class ParticipantHistoryEntry(BaseModel):
    exchange_id: UUID
    exchange_type: ExchangeType
    exchange_status: ExchangeStatus
    offered_item_id: UUID
    received_item_id: UUID
    created_at: datetime
    completed_at: datetime | None


class ItemReuseHistoryResponse(BaseModel):
    item_id: UUID
    completed_reuse_count: int
    completed_exchange_ids: list[UUID]


class EnvironmentalEstimate(BaseModel):
    """Clearly labelled approximate estimates (never presented as measured facts)."""

    is_estimate: bool = True
    disclaimer: str = (
        "Environmental impact values are approximate estimates based on average item reuse "
        "assumptions and are not measured environmental facts."
    )
    estimated_waste_avoided_kg: float
    estimated_co2_saved_kg: float


class CommunityImpactResponse(BaseModel):
    total_completed_exchanges: int
    total_circular_exchanges: int
    total_reused_items: int
    unique_participants_in_completed_exchanges: int
    environmental_estimate: EnvironmentalEstimate


class UserImpactResponse(BaseModel):
    user_id: UUID
    completed_exchanges: int
    cancelled_exchanges: int | None = None
    reused_items_contributed: int
    environmental_estimate: EnvironmentalEstimate


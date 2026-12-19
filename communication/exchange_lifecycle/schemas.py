"""Pydantic request and response schemas for Exchange Lifecycle endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from communication.contracts.ports import CandidateParticipantInput
from communication.shared.enums import (
    AcceptanceStatus,
    ExchangeStatus,
    ExchangeType,
    ReservationState,
)


class CreateProposalRequest(BaseModel):
    """Proposal creation payload sourced from Member 3's matching engine output."""

    exchange_type: ExchangeType
    participants: list[CandidateParticipantInput] = Field(..., min_length=2)
    confirmation_deadline: datetime | None = None
    compatibility_score: float | None = Field(default=None, ge=0.0, le=100.0)
    auto_open: bool = True


class RejectProposalRequest(BaseModel):
    reason: str = Field(default="Participant declined exchange proposal", min_length=3, max_length=500)


class CancelExchangeRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class ExpiryEventRequest(BaseModel):
    reason: str = Field(default="Confirmation or reservation deadline elapsed", max_length=500)


class HandoverFailureRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=1000)


class ParticipantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    participant_id: UUID
    user_id: UUID
    offered_item_id: UUID
    received_item_id: UUID
    acceptance_status: AcceptanceStatus
    accepted_at: datetime | None
    availability_confirmation: bool
    availability_confirmed_at: datetime | None
    handover_confirmation: bool
    handover_confirmed_at: datetime | None
    receipt_confirmation: bool
    receipt_confirmed_at: datetime | None


class CancellationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    cancellation_id: UUID
    cancelled_by: UUID
    reason: str
    stage_at_cancellation: str
    reservation_release_status: str
    cancelled_at: datetime


class ExchangeDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exchange_id: UUID
    exchange_type: ExchangeType
    participant_count: int
    exchange_status: ExchangeStatus
    reservation_status: ReservationState
    reservation_ids: list[str]
    confirmation_deadline: datetime | None
    compatibility_score: float | None
    partial_handover_detected: bool
    completion_processed: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    participants: list[ParticipantResponse]
    cancellation: CancellationResponse | None = None


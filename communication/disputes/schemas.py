"""Pydantic schemas for Module E – Disputes, Misconduct, and Appeals."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from communication.shared.enums import (
    AppealStatus,
    DisputeCategory,
    DisputeStatus,
    MisconductAction,
)


class SubmitDisputeRequest(BaseModel):
    exchange_id: UUID
    reported_user_id: UUID | None = None
    dispute_category: DisputeCategory
    description: str = Field(..., min_length=10, max_length=3000)


class SubmitDisputeResponseRequest(BaseModel):
    response_text: str = Field(..., min_length=5, max_length=3000)


class UpdateDisputeStatusRequest(BaseModel):
    status: DisputeStatus


class AdminDisputeDecisionRequest(BaseModel):
    outcome_status: DisputeStatus = Field(..., description="RESOLVED or REJECTED")
    decision_reason: str = Field(..., min_length=5, max_length=3000)
    verify_misconduct: bool = False
    misconduct_user_id: UUID | None = None
    misconduct_action: MisconductAction = MisconductAction.NONE


class SubmitAppealRequest(BaseModel):
    explanation: str = Field(..., min_length=10, max_length=3000)


class ResolveAppealRequest(BaseModel):
    appeal_status: AppealStatus = Field(..., description="UPHELD, OVERTURNED, or REJECTED")
    resolution_reason: str = Field(..., min_length=5, max_length=2000)


class DisputeEvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    evidence_id: UUID
    dispute_id: UUID
    submitted_by: UUID
    storage_path: str
    evidence_type: str
    content_type: str
    size_bytes: int
    description: str | None
    signed_url: str | None = None
    created_at: datetime


class DisputeParticipantReplyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    response_id: UUID
    dispute_id: UUID
    responder_id: UUID
    response_text: str
    created_at: datetime


class MisconductRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    misconduct_id: UUID
    user_id: UUID
    exchange_id: UUID
    dispute_id: UUID
    category: str
    verified_reason: str
    action_taken: MisconductAction
    administrator_id: UUID
    moderation_audit_ref: UUID | None
    is_active: bool
    created_at: datetime


class UserAppealResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    appeal_id: UUID
    misconduct_id: UUID
    dispute_id: UUID
    user_id: UUID
    explanation: str
    appeal_status: AppealStatus
    reviewed_by: UUID | None
    resolution_reason: str | None
    created_at: datetime
    resolved_at: datetime | None


class DisputeDetailResponse(BaseModel):
    dispute_id: UUID
    exchange_id: UUID
    reporter_id: UUID
    reported_user_id: UUID | None
    dispute_category: DisputeCategory
    description: str
    dispute_status: DisputeStatus
    admin_decision_reason: str | None
    decided_by_admin_id: UUID | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    evidence: list[DisputeEvidenceResponse]
    responses: list[DisputeParticipantReplyResponse]
    misconduct_records: list[MisconductRecordResponse]


class PublicMisconductRecordResponse(BaseModel):
    """Sanitized public misconduct entry (never exposes internal admin/dispute/audit IDs)."""

    model_config = ConfigDict(from_attributes=True)

    category: str
    verified_reason: str
    action_taken: MisconductAction
    created_at: datetime


class PublicMisconductSummaryResponse(BaseModel):
    """Neutral public profile misconduct view (never exposes unverified reports or internal IDs)."""

    user_id: UUID
    profile_flag: str
    active_verified_misconduct_count: int
    verified_records: list[PublicMisconductRecordResponse]


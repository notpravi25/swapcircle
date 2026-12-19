from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import AccountStatus, AvailabilityStatus, VerificationStatus


class AdminStatsResponse(BaseModel):
    total_users: int
    active_users: int
    restricted_accounts: int
    total_items: int
    listings_awaiting_verification: int
    active_reservations: int
    completed_exchanges: int
    cancelled_exchanges: int
    expired_exchanges: int
    disputed_exchanges: int


class AdminUserStatusRequest(BaseModel):
    account_status: AccountStatus
    reason: str = Field(..., min_length=5, max_length=500)


class AdminListingModerationRequest(BaseModel):
    verification_status: VerificationStatus | None = None
    availability_status: AvailabilityStatus | None = None
    reason: str = Field(..., min_length=5, max_length=500)


class AdminVerificationEvidenceResponse(BaseModel):
    """Admin-only view of restricted geotag evidence (Doc Sec. 4.4)."""

    verification_id: str
    image_id: str
    item_id: str
    signed_original_url: str
    extracted_latitude: float | None
    extracted_longitude: float | None
    distance_km: float | None
    verification_result: str
    verification_reason: str
    verified_at: datetime


class AdminAuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    audit_id: str
    administrator_id: str
    action_type: str
    affected_entity_type: str
    affected_entity_id: str
    reason: str
    previous_value: dict[str, Any] | None
    updated_value: dict[str, Any] | None
    created_at: datetime


class PlatformConfigUpdateRequest(BaseModel):
    configs: dict[str, Any]
    reason: str = Field(..., min_length=5, max_length=500)


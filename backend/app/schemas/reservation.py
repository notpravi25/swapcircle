from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ReservationCreateRequest(BaseModel):
    exchange_id: str = Field(..., min_length=1, max_length=36)
    item_ids: list[str] = Field(..., min_length=2, max_length=20)


class ReservationValidateRequest(BaseModel):
    item_ids: list[str] = Field(..., min_length=1, max_length=20)


class ReservationValidateResponse(BaseModel):
    eligible: bool
    unavailable_item_ids: list[str] = Field(default_factory=list)
    unverified_item_ids: list[str] = Field(default_factory=list)
    already_reserved_item_ids: list[str] = Field(default_factory=list)
    missing_item_ids: list[str] = Field(default_factory=list)


class ReservationRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reservation_id: str
    exchange_id: str
    item_id: str
    owner_id: str
    reservation_status: str
    created_at: datetime
    expires_at: datetime
    released_at: datetime | None


class ReservationBatchResponse(BaseModel):
    exchange_id: str
    reservation_status: str
    expires_at: datetime | None
    reservations: list[ReservationRecordResponse]


class ReservationReleaseRequest(BaseModel):
    reason: str = Field(default="Cancelled prior to handover.", max_length=500)


class ExpiryJobResponse(BaseModel):
    expired_exchange_count: int
    released_reservation_count: int
    processed_exchange_ids: list[str]


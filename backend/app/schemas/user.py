from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import LocationType


class LocationUpsertRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    locality: str = Field(..., min_length=2, max_length=160)
    location_type: LocationType = LocationType.REGISTERED


class LocationPrivateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    location_id: str
    locality: str
    location_type: str
    updated_at: datetime


class UserUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    profile_image_path: str | None = Field(default=None, max_length=500)


class UserMeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    display_name: str
    profile_image_path: str | None
    verification_status: str
    account_status: str
    role: str
    locality: str | None = None
    created_at: datetime
    updated_at: datetime


class UserPublicProfileResponse(BaseModel):
    """Public profile serializer. Intentionally excludes exact GPS, email, and auth IDs."""

    user_id: str
    display_name: str
    profile_image_path: str | None
    verification_status: str
    locality: str | None = None
    completed_exchange_count: int = 0
    account_created_at: datetime


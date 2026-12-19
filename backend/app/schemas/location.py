"""Pydantic schemas for Location Discovery APIs (Section 6 & Section 23).

IMPORTANT PRIVACY INVARIANT (Section 6.3 & 29):
Response schemas MUST NEVER include `latitude`, `longitude`, or home addresses.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class SearchLocationRequest(BaseModel):
    """Set user's active search location via browser GPS or manual locality."""

    mode: Literal["gps", "manual"]
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    locality_query: Optional[str] = Field(default=None, min_length=2, max_length=120)

    @model_validator(mode="after")
    def check_mode_fields(self) -> "SearchLocationRequest":
        if self.mode == "gps":
            if self.latitude is None or self.longitude is None:
                raise ValueError("latitude and longitude are required when mode='gps'")
        elif self.mode == "manual":
            if not self.locality_query or not self.locality_query.strip():
                raise ValueError("locality_query is required when mode='manual'")
        return self


class SearchLocationResponse(BaseModel):
    """Confirmation of resolved search area without exposing raw GPS coordinates."""

    location_id: str
    general_locality: str
    default_radius_km: float


class ManualLookupResponse(BaseModel):
    """Resolved locality suggestion without exposing exact coordinates publicly."""

    query: str
    resolved_locality: str
    supported_radii_km: list[int]


class PublicOwnerSummary(BaseModel):
    """Public-safe owner snippet shown on discovery cards."""

    user_id: str
    display_name: str
    avg_rating: Optional[float] = None
    review_count: int = 0


class DiscoveredItemOut(BaseModel):
    """Nearby item card payload (strictly free of exact coordinates)."""

    item_id: str
    item_name: str
    category: str
    description: str
    condition: str
    defects: Optional[str] = None
    verification_status: str
    availability_status: str
    general_locality: str
    approximate_distance_km: float
    owner: PublicOwnerSummary


class DiscoveryResponse(BaseModel):
    """Paginated nearby item discovery response."""

    search_locality: str
    radius_km: float
    supported_radii_km: list[int]
    total: int
    page: int
    limit: int
    items: list[DiscoveredItemOut]

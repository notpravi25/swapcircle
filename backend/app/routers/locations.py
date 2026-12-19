"""Location discovery API router (Section 6 & Section 23)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.assumed_interfaces import (
    AuthenticatedUser,
    MatchingDataRepository,
    get_current_user,
    get_repository,
)
from app.schemas.location import (
    DiscoveryResponse,
    ManualLookupResponse,
    SearchLocationRequest,
    SearchLocationResponse,
)
from app.services.location_service import LocationService

router = APIRouter(prefix="/api/v1/locations", tags=["Locations"])


def _get_location_service(
    repo: MatchingDataRepository = Depends(get_repository),
) -> LocationService:
    return LocationService(repo)


@router.post("/search-context", response_model=SearchLocationResponse)
def submit_search_location(
    payload: SearchLocationRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: LocationService = Depends(_get_location_service),
) -> SearchLocationResponse:
    """Submit browser GPS coordinates or manual locality selection (never returns raw GPS)."""
    return service.set_search_location(current_user.user_id, payload)


@router.get("/lookup", response_model=ManualLookupResponse)
def manual_location_lookup(
    q: str = Query(..., min_length=2, max_length=120, description="Area or locality name"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: LocationService = Depends(_get_location_service),
) -> ManualLookupResponse:
    """Resolve a manual locality name into a public-safe locality confirmation."""
    _ = current_user
    return service.lookup_manual_locality(q)


@router.get("/discover", response_model=DiscoveryResponse)
def discover_nearby_items(
    radius_km: Optional[float] = Query(default=None, description="Search radius in km (default 20)"),
    category: Optional[str] = Query(default=None, description="Optional category filter"),
    condition: Optional[str] = Query(default=None, description="Optional condition filter"),
    q: Optional[str] = Query(default=None, description="Keyword search on item name/description"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: LocationService = Depends(_get_location_service),
) -> DiscoveryResponse:
    """Discover eligible items within radius_km without exposing exact coordinates."""
    return service.discover_nearby_items(
        user_id=current_user.user_id,
        radius_km=radius_km,
        category=category,
        condition=condition,
        search_query=q,
        page=page,
        limit=limit,
    )

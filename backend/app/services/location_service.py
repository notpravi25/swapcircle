"""Location discovery and geocoding service (Section 6).

Handles:
- Browser GPS search context persistence
- Manual locality lookup via geocoding (local fallback + optional Nominatim)
- Nearby eligible item discovery with 20 km default radius
- Strict GPS coordinate stripping and distance rounding
"""

from __future__ import annotations

from typing import Optional

import httpx
from fastapi import HTTPException, status

from app.core.assumed_interfaces import MatchingDataRepository
from app.core.config import settings
from app.schemas.location import (
    DiscoveredItemOut,
    DiscoveryResponse,
    ManualLookupResponse,
    PublicOwnerSummary,
    SearchLocationRequest,
    SearchLocationResponse,
)
from app.services import _engine as _  # noqa: F401
from graph_builder import are_users_blocked, is_item_eligible
from location import (
    ALLOWED_RADIUS_OPTIONS_KM,
    haversine_km,
    sanitize_distance_km,
    validate_coordinates,
)
from models import Coordinates

# Fast, offline-safe fallback locality coordinates for development & tests.
_LOCAL_LOCALITY_DIRECTORY: dict[str, tuple[Coordinates, str]] = {
    "indiranagar": (Coordinates(12.9716, 77.6412), "Indiranagar, Bengaluru"),
    "indiranagar, bengaluru": (Coordinates(12.9716, 77.6412), "Indiranagar, Bengaluru"),
    "koramangala": (Coordinates(12.9352, 77.6245), "Koramangala, Bengaluru"),
    "koramangala, bengaluru": (Coordinates(12.9352, 77.6245), "Koramangala, Bengaluru"),
    "whitefield": (Coordinates(12.9698, 77.7499), "Whitefield, Bengaluru"),
    "whitefield, bengaluru": (Coordinates(12.9698, 77.7499), "Whitefield, Bengaluru"),
    "hebbal": (Coordinates(13.0358, 77.5970), "Hebbal, Bengaluru"),
    "hebbal, bengaluru": (Coordinates(13.0358, 77.5970), "Hebbal, Bengaluru"),
    "devanahalli": (Coordinates(13.2500, 77.7000), "Devanahalli"),
}


class LocationService:
    """Coordinates location context updates and spatial discovery."""

    def __init__(self, repo: MatchingDataRepository) -> None:
        self.repo = repo

    def geocode_locality(self, locality_query: str) -> tuple[Coordinates, str]:
        """Resolve a manual locality string into private internal coordinates."""
        cleaned = locality_query.strip().lower()
        if cleaned in _LOCAL_LOCALITY_DIRECTORY:
            return _LOCAL_LOCALITY_DIRECTORY[cleaned]

        for key, value in _LOCAL_LOCALITY_DIRECTORY.items():
            if cleaned in key:
                return value

        if settings.enable_live_geocoding:
            try:
                resp = httpx.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={"q": locality_query, "format": "json", "limit": 1},
                    headers={"User-Agent": settings.geocoding_user_agent},
                    timeout=settings.geocoding_timeout_sec,
                )
                resp.raise_for_status()
                results = resp.json()
                if results:
                    lat = float(results[0]["lat"])
                    lon = float(results[0]["lon"])
                    display = str(results[0].get("display_name", locality_query)).split(",")[0]
                    return validate_coordinates(lat, lon), display
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"Geocoding service temporarily unavailable: {exc}",
                ) from exc

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Could not resolve locality '{locality_query}'. Please try a known neighborhood or use browser GPS.",
        )

    def set_search_location(
        self, user_id: str, payload: SearchLocationRequest
    ) -> SearchLocationResponse:
        """Persist user's search location without exposing raw coordinates."""
        if payload.mode == "gps":
            try:
                coords = validate_coordinates(payload.latitude, payload.longitude)  # type: ignore[arg-type]
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=str(exc),
                ) from exc
            general_locality = "Current selected area"
        else:
            coords, general_locality = self.geocode_locality(payload.locality_query or "")

        location_id = self.repo.save_search_location(user_id, coords, general_locality)
        return SearchLocationResponse(
            location_id=location_id,
            general_locality=general_locality,
            default_radius_km=settings.default_radius_km,
        )

    def lookup_manual_locality(self, query: str) -> ManualLookupResponse:
        """Validate a manual locality query and return public-safe locality text."""
        _, resolved_locality = self.geocode_locality(query)
        return ManualLookupResponse(
            query=query,
            resolved_locality=resolved_locality,
            supported_radii_km=list(ALLOWED_RADIUS_OPTIONS_KM),
        )

    def discover_nearby_items(
        self,
        user_id: str,
        radius_km: Optional[float] = None,
        category: Optional[str] = None,
        condition: Optional[str] = None,
        search_query: Optional[str] = None,
        page: int = 1,
        limit: int = 20,
    ) -> DiscoveryResponse:
        """Return nearby eligible items with approximate distances (no exact coordinates)."""
        effective_radius = radius_km if radius_km is not None else settings.default_radius_km
        if effective_radius <= 0 or effective_radius > settings.max_radius_km:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"radius_km must be between 1 and {settings.max_radius_km}",
            )

        origin_context = self.repo.get_search_location(user_id)
        if origin_context is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Search location is not set. Provide GPS coordinates or select a locality first.",
            )
        origin_coords, search_locality = origin_context

        requester = self.repo.get_user(user_id)
        users_by_id = {u.user_id: u for u in self.repo.list_eligible_users()}
        eligible_items = self.repo.list_eligible_items()

        matched: list[tuple[float, DiscoveredItemOut]] = []
        q_norm = search_query.strip().lower() if search_query else None
        cat_norm = category.strip().lower() if category else None
        cond_norm = condition.strip().lower() if condition else None

        for item in eligible_items:
            if item.owner_id == user_id:
                continue
            owner = users_by_id.get(item.owner_id)
            if not is_item_eligible(item, owner) or owner is None or owner.location is None:
                continue
            if requester is not None and are_users_blocked(requester, owner):
                continue
            if cat_norm and item.category_id.lower() != cat_norm:
                continue
            if cond_norm and item.condition.value.lower() != cond_norm:
                continue
            if q_norm and (
                q_norm not in item.item_name.lower() and q_norm not in item.description.lower()
            ):
                continue

            exact_km = haversine_km(origin_coords, owner.location)
            if exact_km > effective_radius:
                continue

            approx_km = sanitize_distance_km(exact_km) or 1.0
            matched.append(
                (
                    exact_km,
                    DiscoveredItemOut(
                        item_id=item.item_id,
                        item_name=item.item_name,
                        category=item.category_id,
                        description=item.description,
                        condition=item.condition.value,
                        defects=item.defects,
                        verification_status=item.verification_status.value,
                        availability_status=item.availability_status.value,
                        general_locality=owner.general_locality,
                        approximate_distance_km=approx_km,
                        owner=PublicOwnerSummary(
                            user_id=owner.user_id,
                            display_name=owner.display_name,
                            avg_rating=owner.avg_rating,
                            review_count=owner.review_count,
                        ),
                    ),
                )
            )

        matched.sort(key=lambda pair: (pair[0], pair[1].item_name))
        total = len(matched)
        start = (page - 1) * limit
        end = start + limit
        page_items = [item_out for _, item_out in matched[start:end]]

        return DiscoveryResponse(
            search_locality=search_locality,
            radius_km=effective_radius,
            supported_radii_km=list(ALLOWED_RADIUS_OPTIONS_KM),
            total=total,
            page=page,
            limit=limit,
            items=page_items,
        )

"""Location helpers, Haversine distance calculations, and coordinate privacy guards.

Implements Section 6 (Location-Based Item Discovery & Location-Aware Matching):
- Default 20 km radius, suggested presets {5, 10, 20, 30, 50} km.
- Exact GPS coordinates are used internally for filtering/pairwise evaluation and
  must NEVER be returned in public responses.
- Distances returned to users are rounded to prevent precise trilateration.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional

from models import Coordinates, HandoverHop, UserProfile

EARTH_RADIUS_KM = 6371.0088
ALLOWED_RADIUS_OPTIONS_KM: tuple[int, ...] = (5, 10, 20, 30, 50)
DEFAULT_SEARCH_RADIUS_KM: float = 20.0


def validate_coordinates(latitude: float, longitude: float) -> Coordinates:
    """Validate WGS84 latitude and longitude bounds."""
    if not (-90.0 <= latitude <= 90.0):
        raise ValueError(f"Latitude must be between -90 and 90, got {latitude}")
    if not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"Longitude must be between -180 and 180, got {longitude}")
    if math.isnan(latitude) or math.isnan(longitude):
        raise ValueError("Coordinates cannot be NaN")
    return Coordinates(latitude=float(latitude), longitude=float(longitude))


def haversine_km(origin: Coordinates, target: Coordinates) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    lat1 = math.radians(origin.latitude)
    lon1 = math.radians(origin.longitude)
    lat2 = math.radians(target.latitude)
    lon2 = math.radians(target.longitude)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def sanitize_distance_km(distance_km: Optional[float]) -> Optional[float]:
    """Round distance to 0.5 km steps with a 1.0 km privacy floor to prevent trilateration."""
    if distance_km is None:
        return None
    if distance_km < 1.0:
        return 1.0
    return round(distance_km * 2.0) / 2.0


def is_within_radius(
    origin: Coordinates, target: Coordinates, radius_km: float = DEFAULT_SEARCH_RADIUS_KM
) -> bool:
    """Return True if target falls within radius_km of origin."""
    if radius_km <= 0:
        raise ValueError("radius_km must be positive")
    return haversine_km(origin, target) <= radius_km


def compute_pairwise_distance_km(
    user_a: Optional[UserProfile], user_b: Optional[UserProfile]
) -> Optional[float]:
    """Compute internal handover distance between two users if both have coordinates."""
    if user_a is None or user_b is None:
        return None
    if user_a.location is None or user_b.location is None:
        return None
    return haversine_km(user_a.location, user_b.location)


def evaluate_cycle_distances(
    hops: Iterable[HandoverHop],
    users_by_id: dict[str, UserProfile],
) -> tuple[tuple[HandoverHop, ...], Optional[float], Optional[float], Optional[float]]:
    """Compute pairwise handover distances for every leg in a cycle.

    Returns:
        (updated_hops_with_sanitized_km, max_leg_km, avg_leg_km, total_km)
    """
    updated_hops: list[HandoverHop] = []
    exact_legs: list[float] = []

    for hop in hops:
        giver = users_by_id.get(hop.giver_user_id)
        receiver = users_by_id.get(hop.receiver_user_id)
        exact_km = compute_pairwise_distance_km(giver, receiver)
        if exact_km is not None:
            exact_legs.append(exact_km)

        updated_hops.append(
            HandoverHop(
                giver_user_id=hop.giver_user_id,
                giver_display_name=hop.giver_display_name,
                receiver_user_id=hop.receiver_user_id,
                receiver_display_name=hop.receiver_display_name,
                item_id=hop.item_id,
                item_name=hop.item_name,
                item_condition=hop.item_condition,
                match_quality=hop.match_quality,
                approximate_distance_km=sanitize_distance_km(exact_km),
            )
        )

    if not exact_legs:
        return tuple(updated_hops), None, None, None

    total_km = round(sum(exact_legs), 2)
    max_leg_km = round(max(exact_legs), 2)
    avg_leg_km = round(total_km / len(exact_legs), 2)
    return tuple(updated_hops), max_leg_km, avg_leg_km, total_km

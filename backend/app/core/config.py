"""Configuration settings for Member 3 modules (Location & Matching Engine)."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class MatchingSettings:
    """Runtime settings (mirrors admin-configurable platform rules in Section 17.6)."""

    default_radius_km: float = float(os.getenv("SWAPCIRCLE_DEFAULT_RADIUS_KM", "20.0"))
    max_radius_km: float = float(os.getenv("SWAPCIRCLE_MAX_RADIUS_KM", "50.0"))
    max_cycle_length: int = int(os.getenv("SWAPCIRCLE_MAX_CYCLE_LENGTH", "4"))
    strict_handover_radius: bool = (
        os.getenv("SWAPCIRCLE_STRICT_HANDOVER_RADIUS", "false").lower() == "true"
    )
    max_handover_distance_km: float = float(
        os.getenv("SWAPCIRCLE_MAX_HANDOVER_DISTANCE_KM", "20.0")
    )
    max_cycles_per_user: int = int(os.getenv("SWAPCIRCLE_MAX_CYCLES_PER_USER", "25"))
    geocoding_user_agent: str = os.getenv(
        "SWAPCIRCLE_GEOCODING_USER_AGENT", "SwapCircle/1.0 (student-project)"
    )
    geocoding_timeout_sec: float = float(os.getenv("SWAPCIRCLE_GEOCODING_TIMEOUT", "4.0"))
    enable_live_geocoding: bool = (
        os.getenv("SWAPCIRCLE_ENABLE_LIVE_GEOCODING", "false").lower() == "true"
    )


settings = MatchingSettings()

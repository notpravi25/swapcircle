"""Unified configuration settings for SwapCircle backend (Member 2 core + Member 3 matching)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, field_validator

# Load backend/.env if present without overriding explicit environment variables.
_ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
if _ENV_PATH.is_file():
    load_dotenv(_ENV_PATH, override=False)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseModel):
    """Member 2 core backend & infrastructure settings."""

    app_name: str = "SwapCircle API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database
    database_url: str = "sqlite:///./swapcircle_dev.db"

    # Supabase Auth & API
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = "dev-local-jwt-secret-change-in-production"
    supabase_jwks_url: str = ""
    supabase_jwt_audience: str = "authenticated"
    allow_dev_auth: bool = False

    # Storage
    storage_backend: str = "local"  # "local" | "supabase"
    local_storage_dir: str = "./local_storage"
    public_image_base_url: str = "http://127.0.0.1:8000/api/v1/media/public"
    supabase_public_bucket: str = "item-public-images"
    supabase_private_bucket: str = "item-verification-originals"
    supabase_dispute_bucket: str = "dispute-evidence"

    # Internal scheduled jobs
    cron_job_secret: str = "dev-cron-secret-change-in-production"

    # Rate limiting (Doc Sec. 29)
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 120
    upload_rate_limit_per_minute: int = 20

    # Default platform configuration values (overridable via platform_configs table)
    default_search_radius_km: int = 20
    geotag_tolerance_km: float = 20.0
    max_image_size_mb: int = 8
    reservation_expiry_hours: int = 48
    max_cycle_length: int = 5

    @field_validator("storage_backend")
    @classmethod
    def validate_storage_backend(cls, value: str) -> str:
        lowered = value.lower()
        if lowered not in {"local", "supabase"}:
            raise ValueError("STORAGE_BACKEND must be 'local' or 'supabase'.")
        return lowered

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_name=os.getenv("APP_NAME", "SwapCircle API"),
            app_env=os.getenv("APP_ENV", "development"),
            api_v1_prefix=os.getenv("API_V1_PREFIX", "/api/v1"),
            cors_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"),
            database_url=os.getenv("DATABASE_URL", "sqlite:///./swapcircle_dev.db"),
            supabase_url=os.getenv("SUPABASE_URL", ""),
            supabase_anon_key=os.getenv("SUPABASE_ANON_KEY", ""),
            supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
            supabase_jwt_secret=os.getenv(
                "SUPABASE_JWT_SECRET", "dev-local-jwt-secret-change-in-production"
            ),
            supabase_jwks_url=os.getenv("SUPABASE_JWKS_URL", ""),
            supabase_jwt_audience=os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated"),
            allow_dev_auth=_env_bool("ALLOW_DEV_AUTH", False),
            storage_backend=os.getenv("STORAGE_BACKEND", "local"),
            local_storage_dir=os.getenv("LOCAL_STORAGE_DIR", "./local_storage"),
            public_image_base_url=os.getenv(
                "PUBLIC_IMAGE_BASE_URL", "http://127.0.0.1:8000/api/v1/media/public"
            ),
            supabase_public_bucket=os.getenv("SUPABASE_PUBLIC_BUCKET", "item-public-images"),
            supabase_private_bucket=os.getenv(
                "SUPABASE_PRIVATE_BUCKET", "item-verification-originals"
            ),
            supabase_dispute_bucket=os.getenv("SUPABASE_DISPUTE_BUCKET", "dispute-evidence"),
            cron_job_secret=os.getenv("CRON_JOB_SECRET", "dev-cron-secret-change-in-production"),
            rate_limit_enabled=_env_bool("RATE_LIMIT_ENABLED", True),
            rate_limit_per_minute=int(os.getenv("RATE_LIMIT_PER_MINUTE", "120")),
            upload_rate_limit_per_minute=int(os.getenv("UPLOAD_RATE_LIMIT_PER_MINUTE", "20")),
            default_search_radius_km=int(os.getenv("DEFAULT_SEARCH_RADIUS_KM", "20")),
            geotag_tolerance_km=float(os.getenv("GEOTAG_TOLERANCE_KM", "20.0")),
            max_image_size_mb=int(os.getenv("MAX_IMAGE_SIZE_MB", "8")),
            reservation_expiry_hours=int(os.getenv("RESERVATION_EXPIRY_HOURS", "48")),
            max_cycle_length=int(os.getenv("MAX_CYCLE_LENGTH", "5")),
        )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_image_size_bytes(self) -> int:
        return self.max_image_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()


@dataclass(frozen=True)
class MatchingSettings:
    """Member 3 matching & location runtime settings (mirrors Section 17.6 rules)."""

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


# Preserves Member 3's `from app.core.config import settings` import
settings = MatchingSettings()

"""Configuration settings for SwapCircle Member 4 modules."""

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_ENVIRONMENTS: set[str] = {"development", "test", "staging", "production"}
DEV_AUTH_ALLOWED_ENVIRONMENTS: set[str] = {"development", "test"}


class Member4Settings(BaseSettings):
    """Environment-driven settings that fail closed by default.

    Development header authentication is DISABLED by default and is strictly
    forbidden in staging and production environments.
    """

    environment: str = "production"
    database_url: str = "sqlite:///./swapcircle_member4_dev.db"
    allow_dev_header_auth: bool = False
    supabase_url: str = ""
    supabase_storage_chat_bucket: str = "chat-attachments"
    supabase_storage_dispute_bucket: str = "dispute-evidence"
    max_image_size_bytes: int = 5 * 1024 * 1024  # 5 MB
    default_confirmation_deadline_hours: int = 48

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("environment")
    @classmethod
    def _normalize_environment(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ALLOWED_ENVIRONMENTS:
            raise ValueError(
                f"Unsupported environment '{value}'. Allowed: {sorted(ALLOWED_ENVIRONMENTS)}."
            )
        return normalized

    @model_validator(mode="after")
    def _reject_unsafe_dev_auth(self) -> "Member4Settings":
        validate_runtime_security(self)
        return self


def validate_runtime_security(cfg: Member4Settings) -> None:
    """Fail fast if unsafe development header authentication is enabled outside dev/test."""
    if cfg.allow_dev_header_auth and cfg.environment not in DEV_AUTH_ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            f"Unsafe configuration: allow_dev_header_auth=True is forbidden in "
            f"environment='{cfg.environment}'. Disable ALLOW_DEV_HEADER_AUTH and "
            "configure Member 2's trusted Supabase JWT authentication."
        )


settings = Member4Settings()

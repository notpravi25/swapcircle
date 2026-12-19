"""Authentication and authorization hooks for Member 4 routers and WebSockets.

Member 2 owns Supabase Auth JWT verification and role management.
By default, dev header authentication is DISABLED (fail-closed).
When integrating into Member 2's FastAPI backend, override ``get_current_user``
and ``get_ws_authenticator`` using FastAPI ``app.dependency_overrides``.
"""

from collections.abc import Callable
from uuid import UUID

from fastapi import Depends, Header
from pydantic import BaseModel

from communication.shared.config import (
    DEV_AUTH_ALLOWED_ENVIRONMENTS,
    settings,
    validate_runtime_security,
)
from communication.shared.enums import UserRole
from communication.shared.exceptions import ForbiddenError, UnauthorizedError


class CurrentUser(BaseModel):
    """Authenticated principal supplied by Member 2's trusted auth layer."""

    user_id: UUID
    role: UserRole = UserRole.USER
    display_name: str | None = None
    is_active: bool = True

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    @property
    def is_service(self) -> bool:
        return self.role == UserRole.SERVICE


def _is_dev_header_auth_permitted() -> bool:
    """Return True only when dev header auth is explicitly opted into in dev/test."""
    validate_runtime_security(settings)
    return (
        settings.allow_dev_header_auth
        and settings.environment in DEV_AUTH_ALLOWED_ENVIRONMENTS
    )


def ensure_active_user(user: CurrentUser) -> CurrentUser:
    """Reject inactive or restricted accounts consistently across REST & WebSockets."""
    if not user.is_active:
        raise ForbiddenError("Account is inactive or restricted.")
    return user


def get_current_user(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_user_name: str | None = Header(default=None, alias="X-User-Name"),
) -> CurrentUser:
    """Fail-closed default authentication dependency.

    In production and staging, this always rejects with 401 unless Member 2
    overrides ``get_current_user`` with trusted Supabase JWT verification.
    """
    if not _is_dev_header_auth_permitted():
        raise UnauthorizedError(
            "Authentication required. Configure Member 2's trusted Supabase JWT verifier."
        )
    if not x_user_id:
        raise UnauthorizedError("Missing authentication credentials.")
    try:
        parsed_id = UUID(x_user_id)
    except ValueError as exc:
        raise UnauthorizedError("Invalid authentication credentials.") from exc

    role = UserRole.USER
    if x_user_role:
        try:
            role = UserRole(x_user_role.upper())
        except ValueError as exc:
            raise UnauthorizedError("Invalid role claim.") from exc

    return ensure_active_user(
        CurrentUser(user_id=parsed_id, role=role, display_name=x_user_name)
    )


def get_active_user(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Dependency enforcing that the authenticated principal is active (even when overridden)."""
    return ensure_active_user(current_user)


def get_optional_active_user(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_user_name: str | None = Header(default=None, alias="X-User-Name"),
) -> CurrentUser | None:
    """Optional auth dependency for endpoints that return extra fields only to authorized callers."""
    if not x_user_id or not _is_dev_header_auth_permitted():
        return None
    try:
        return get_current_user(
            x_user_id=x_user_id, x_user_role=x_user_role, x_user_name=x_user_name
        )
    except UnauthorizedError:
        return None


def require_admin(current_user: CurrentUser = Depends(get_active_user)) -> CurrentUser:
    """Guard ensuring only active, trusted administrators can invoke admin endpoints."""
    if not current_user.is_admin:
        raise ForbiddenError("Administrator privileges are required for this operation.")
    return current_user


def authenticate_ws_token(token: str | None) -> CurrentUser:
    """Fail-closed default WebSocket token authenticator.

    In dev/test mode (when explicitly opted in), accepts ``dev:<user_uuid>``
    and NEVER accepts arbitrary role overrides from clients.
    In production, Member 2 overrides ``get_ws_authenticator`` with Supabase JWT verification.
    """
    if not _is_dev_header_auth_permitted():
        raise UnauthorizedError(
            "WebSocket authentication required. Configure Member 2's trusted JWT verifier."
        )
    if not token:
        raise UnauthorizedError("Missing WebSocket authentication token.")

    raw = token.removeprefix("Bearer ").removeprefix("dev:").strip()
    try:
        user_id = UUID(raw)
    except ValueError as exc:
        raise UnauthorizedError("Invalid WebSocket authentication token.") from exc

    return ensure_active_user(CurrentUser(user_id=user_id, role=UserRole.USER))


WsAuthenticator = Callable[[str | None], CurrentUser]


def get_ws_authenticator() -> WsAuthenticator:
    """Injectable FastAPI dependency for WebSocket token verification.

    Member 2 overrides this dependency in ``app.dependency_overrides`` to plug in
    Supabase JWT validation for WebSockets.
    """
    return authenticate_ws_token

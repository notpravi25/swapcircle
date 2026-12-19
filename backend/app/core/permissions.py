import hmac

from fastapi import Depends, Header, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import AccountStatus, EmailVerificationStatus, UserRole
from app.core.exceptions import SwapCircleError
from app.core.security import AuthenticatedIdentity, decode_supabase_jwt
from app.database.connection import get_db
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def get_auth_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedIdentity:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise SwapCircleError(
            code="AUTHENTICATION_REQUIRED",
            message="Bearer access token is required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return decode_supabase_jwt(credentials.credentials)


def get_or_sync_user(db: Session, identity: AuthenticatedIdentity) -> User:
    user = db.query(User).filter(User.auth_user_id == identity.auth_user_id).first()
    if user is not None:
        return user

    default_name = identity.display_name_hint or (
        identity.email.split("@")[0] if identity.email else "SwapCircle User"
    )
    user = User(
        auth_user_id=identity.auth_user_id,
        display_name=default_name[:120],
        verification_status=(
            EmailVerificationStatus.VERIFIED.value
            if identity.email_verified
            else EmailVerificationStatus.UNVERIFIED.value
        ),
        account_status=AccountStatus.ACTIVE.value,
        role=UserRole.USER.value,
    )
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        existing = db.query(User).filter(User.auth_user_id == identity.auth_user_id).first()
        if existing is None:
            raise
        return existing
    return user


def get_current_user(
    identity: AuthenticatedIdentity = Depends(get_auth_identity),
    db: Session = Depends(get_db),
) -> User:
    return get_or_sync_user(db, identity)


def require_active_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.account_status != AccountStatus.ACTIVE.value:
        raise SwapCircleError(
            code="ACCOUNT_RESTRICTED",
            message=f"Your account is currently {current_user.account_status} and cannot perform this action.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return current_user


def require_admin(current_user: User = Depends(require_active_user)) -> User:
    if current_user.role != UserRole.ADMIN.value:
        raise SwapCircleError(
            code="FORBIDDEN",
            message="Administrator privileges are required.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return current_user


def require_cron_secret(x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret")) -> None:
    expected = get_settings().cron_job_secret
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, expected):
        raise SwapCircleError(
            code="AUTHENTICATION_REQUIRED",
            message="Valid internal job secret is required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )


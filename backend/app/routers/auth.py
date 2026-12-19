from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.permissions import get_auth_identity, get_or_sync_user
from app.core.security import AuthenticatedIdentity
from app.database.connection import get_db
from app.models.user import UserLocation
from app.schemas.user import UserMeResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/sync", response_model=UserMeResponse, status_code=status.HTTP_200_OK)
def sync_authenticated_user(
    identity: AuthenticatedIdentity = Depends(get_auth_identity),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    """Idempotently create or fetch the local SwapCircle profile matching a Supabase Auth JWT."""
    user = get_or_sync_user(db, identity)
    locality: str | None = None
    if user.registered_location_id:
        loc = (
            db.query(UserLocation.locality)
            .filter(UserLocation.location_id == user.registered_location_id)
            .first()
        )
        locality = loc[0] if loc else None

    return UserMeResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        profile_image_path=user.profile_image_path,
        verification_status=user.verification_status,
        account_status=user.account_status,
        role=user.role,
        locality=locality,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


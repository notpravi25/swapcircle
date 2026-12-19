from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.enums import ACTIVE_EXCHANGE_BLOCKING_STATUSES, AccountStatus, ExchangeStatus, LocationType
from app.core.exceptions import SwapCircleError
from app.core.permissions import get_current_user, require_active_user
from app.database.connection import get_db
from app.models.exchange import ExchangeCycle, ExchangeParticipant
from app.models.user import User, UserLocation
from app.schemas.user import (
    LocationPrivateResponse,
    LocationUpsertRequest,
    UserMeResponse,
    UserPublicProfileResponse,
    UserUpdateRequest,
)

router = APIRouter(prefix="/users", tags=["Users"])


def _get_user_locality(db: Session, user: User) -> str | None:
    if not user.registered_location_id:
        return None
    loc = (
        db.query(UserLocation.locality)
        .filter(UserLocation.location_id == user.registered_location_id)
        .first()
    )
    return loc[0] if loc else None


@router.get("/me", response_model=UserMeResponse)
def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    return UserMeResponse(
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        profile_image_path=current_user.profile_image_path,
        verification_status=current_user.verification_status,
        account_status=current_user.account_status,
        role=current_user.role,
        locality=_get_user_locality(db, current_user),
        created_at=current_user.created_at,
        updated_at=current_user.updated_at,
    )


@router.patch("/me", response_model=UserMeResponse)
def update_my_profile(
    payload: UserUpdateRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(current_user, key, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(current_user)
    return UserMeResponse(
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        profile_image_path=current_user.profile_image_path,
        verification_status=current_user.verification_status,
        account_status=current_user.account_status,
        role=current_user.role,
        locality=_get_user_locality(db, current_user),
        created_at=current_user.created_at,
        updated_at=current_user.updated_at,
    )


@router.put("/me/location", response_model=LocationPrivateResponse)
def upsert_my_location(
    payload: LocationUpsertRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> LocationPrivateResponse:
    """Stores private coordinates for discovery & geotag comparison; returns locality only."""
    existing = (
        db.query(UserLocation)
        .filter(
            UserLocation.user_id == current_user.user_id,
            UserLocation.location_type == payload.location_type.value,
        )
        .first()
    )
    if existing:
        existing.latitude = payload.latitude
        existing.longitude = payload.longitude
        existing.locality = payload.locality.strip()
        loc = existing
    else:
        loc = UserLocation(
            user_id=current_user.user_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            locality=payload.locality.strip(),
            location_type=payload.location_type.value,
        )
        db.add(loc)
        db.flush()

    if payload.location_type == LocationType.REGISTERED:
        current_user.registered_location_id = loc.location_id

    db.commit()
    db.refresh(loc)
    return LocationPrivateResponse.model_validate(loc)


@router.get("/{user_id}/public", response_model=UserPublicProfileResponse)
def get_public_profile(user_id: str, db: Session = Depends(get_db)) -> UserPublicProfileResponse:
    """Public profile endpoint: strictly omits exact GPS coordinates, addresses, and auth IDs."""
    user = db.query(User).filter(User.user_id == user_id).first()
    if user is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="User profile not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    completed_count = (
        db.query(ExchangeParticipant)
        .join(ExchangeCycle, ExchangeCycle.exchange_id == ExchangeParticipant.exchange_id)
        .filter(
            ExchangeParticipant.user_id == user.user_id,
            ExchangeCycle.exchange_status == ExchangeStatus.COMPLETED.value,
        )
        .count()
    )

    return UserPublicProfileResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        profile_image_path=user.profile_image_path,
        verification_status=user.verification_status,
        locality=_get_user_locality(db, user),
        completed_exchange_count=completed_count,
        account_created_at=user.created_at,
    )


@router.post("/me/deactivate", response_model=UserMeResponse)
def deactivate_my_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    blocking = (
        db.query(ExchangeParticipant)
        .join(ExchangeCycle, ExchangeCycle.exchange_id == ExchangeParticipant.exchange_id)
        .filter(
            ExchangeParticipant.user_id == current_user.user_id,
            ExchangeCycle.exchange_status.in_(ACTIVE_EXCHANGE_BLOCKING_STATUSES),
        )
        .first()
    )
    if blocking is not None:
        raise SwapCircleError(
            code="CONFLICT",
            message="Cannot deactivate account while participating in a reserved, active handover, or disputed exchange.",
            status_code=status.HTTP_409_CONFLICT,
        )

    current_user.account_status = AccountStatus.DEACTIVATED.value
    db.commit()
    db.refresh(current_user)
    return UserMeResponse(
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        profile_image_path=current_user.profile_image_path,
        verification_status=current_user.verification_status,
        account_status=current_user.account_status,
        role=current_user.role,
        locality=_get_user_locality(db, current_user),
        created_at=current_user.created_at,
        updated_at=current_user.updated_at,
    )


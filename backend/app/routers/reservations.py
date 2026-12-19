from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.exceptions import SwapCircleError
from app.core.permissions import get_current_user, require_active_user, require_cron_secret
from app.database.connection import get_db
from app.models.exchange import ExchangeParticipant, Reservation
from app.schemas.reservation import (
    ExpiryJobResponse,
    ReservationBatchResponse,
    ReservationCreateRequest,
    ReservationRecordResponse,
    ReservationReleaseRequest,
    ReservationValidateRequest,
    ReservationValidateResponse,
)
from app.models.user import User
from app.services import reservation_service

router = APIRouter(tags=["Reservations"])


def _assert_participant_or_admin(db: Session, exchange_id: str, user: User) -> None:
    if user.role == UserRole.ADMIN.value:
        return
    participant = (
        db.query(ExchangeParticipant)
        .filter(
            ExchangeParticipant.exchange_id == exchange_id,
            ExchangeParticipant.user_id == user.user_id,
        )
        .first()
    )
    if participant is None:
        raise SwapCircleError(
            code="FORBIDDEN",
            message="Only exchange participants or administrators can access this reservation.",
            status_code=status.HTTP_403_FORBIDDEN,
        )


@router.post("/reservations/validate", response_model=ReservationValidateResponse)
def validate_reservation_eligibility(
    payload: ReservationValidateRequest,
    _user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ReservationValidateResponse:
    return reservation_service.validate_items_eligibility(db, payload.item_ids)


@router.post(
    "/reservations",
    response_model=ReservationBatchResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_reservations(
    payload: ReservationCreateRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ReservationBatchResponse:
    _assert_participant_or_admin(db, payload.exchange_id, current_user)
    records = reservation_service.reserve_cycle_items(
        db,
        exchange_id=payload.exchange_id,
        item_ids=payload.item_ids,
        require_all_confirmed=True,
    )
    return ReservationBatchResponse(
        exchange_id=payload.exchange_id,
        reservation_status=records[0].reservation_status,
        expires_at=records[0].expires_at,
        reservations=[ReservationRecordResponse.model_validate(r) for r in records],
    )


@router.get("/reservations/{exchange_id}", response_model=ReservationBatchResponse)
def get_exchange_reservations(
    exchange_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReservationBatchResponse:
    _assert_participant_or_admin(db, exchange_id, current_user)
    records = (
        db.query(Reservation)
        .filter(Reservation.exchange_id == exchange_id)
        .order_by(Reservation.created_at.asc())
        .all()
    )
    if not records:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="No reservations found for this exchange.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return ReservationBatchResponse(
        exchange_id=exchange_id,
        reservation_status=records[0].reservation_status,
        expires_at=records[0].expires_at,
        reservations=[ReservationRecordResponse.model_validate(r) for r in records],
    )


@router.post("/reservations/{exchange_id}/release", response_model=ReservationBatchResponse)
def release_exchange_reservations(
    exchange_id: str,
    _payload: ReservationReleaseRequest,
    current_user: User = Depends(require_active_user),
    db: Session = Depends(get_db),
) -> ReservationBatchResponse:
    _assert_participant_or_admin(db, exchange_id, current_user)
    records = reservation_service.release_reservations(
        db, exchange_id=exchange_id, mark_exchange_cancelled=True
    )
    return ReservationBatchResponse(
        exchange_id=exchange_id,
        reservation_status=records[0].reservation_status if records else "released",
        expires_at=records[0].expires_at if records else None,
        reservations=[ReservationRecordResponse.model_validate(r) for r in records],
    )


@router.post(
    "/internal/jobs/expire-reservations",
    response_model=ExpiryJobResponse,
    dependencies=[Depends(require_cron_secret)],
    tags=["Internal Jobs"],
)
def trigger_reservation_expiry_job(db: Session = Depends(get_db)) -> ExpiryJobResponse:
    exchange_ids, count = reservation_service.process_expired_reservations(db)
    return ExpiryJobResponse(
        expired_exchange_count=len(exchange_ids),
        released_reservation_count=count,
        processed_exchange_ids=exchange_ids,
    )


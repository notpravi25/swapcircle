from datetime import timedelta

from fastapi import status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import (
    RELEASABLE_EXCHANGE_STATUSES,
    AcceptanceStatus,
    AvailabilityStatus,
    ExchangeStatus,
    ReservationStatus,
    VerificationStatus,
)
from app.core.exceptions import SwapCircleError
from app.database.base import utc_now
from app.models.exchange import ExchangeCycle, ExchangeParticipant, Reservation
from app.models.item import Item
from app.schemas.reservation import ReservationValidateResponse
from app.services.item_service import get_config_int


def _lock_items_sorted(db: Session, item_ids: list[str]) -> dict[str, Item]:
    """Lock items in ascending item_id order to prevent circular deadlocks."""
    sorted_ids = sorted(set(item_ids))
    query = db.query(Item).filter(Item.item_id.in_(sorted_ids)).order_by(Item.item_id.asc())
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        query = query.with_for_update()
    rows = query.all()
    return {row.item_id: row for row in rows}


def validate_items_eligibility(db: Session, item_ids: list[str]) -> ReservationValidateResponse:
    unique_ids = sorted(set(item_ids))
    items = db.query(Item).filter(Item.item_id.in_(unique_ids)).all()
    by_id = {item.item_id: item for item in items}

    missing = [iid for iid in unique_ids if iid not in by_id]
    unavailable = [
        iid for iid in unique_ids
        if iid in by_id and by_id[iid].availability_status != AvailabilityStatus.AVAILABLE.value
    ]
    unverified = [
        iid for iid in unique_ids
        if iid in by_id and by_id[iid].verification_status != VerificationStatus.VERIFIED.value
    ]
    active_reserved_rows = (
        db.query(Reservation.item_id)
        .filter(
            Reservation.item_id.in_(unique_ids),
            Reservation.reservation_status == ReservationStatus.ACTIVE.value,
        )
        .all()
    )
    already_reserved = sorted({row[0] for row in active_reserved_rows})

    eligible = not (missing or unavailable or unverified or already_reserved)
    return ReservationValidateResponse(
        eligible=eligible,
        unavailable_item_ids=unavailable,
        unverified_item_ids=unverified,
        already_reserved_item_ids=already_reserved,
        missing_item_ids=missing,
    )


def reserve_cycle_items(
    db: Session,
    *,
    exchange_id: str,
    item_ids: list[str],
    require_all_confirmed: bool = True,
) -> list[Reservation]:
    """Atomically reserve all items in an exchange cycle (Doc Sec. 9.2–9.3).

    Uses 3-layer defense:
      1. Sorted row-level locking (SELECT ... FOR UPDATE) on Postgres.
      2. In-transaction availability, verification, ownership & conflict checks.
      3. Partial unique index uq_active_reservation_per_item catching any race condition.
    """
    unique_ids = sorted(set(item_ids))
    if len(unique_ids) < 2:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="An exchange reservation requires at least 2 distinct items.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    ex_query = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == exchange_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        ex_query = ex_query.with_for_update()
    exchange = ex_query.first()
    if exchange is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Exchange cycle not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if exchange.exchange_status not in {
        ExchangeStatus.PROPOSED.value,
        ExchangeStatus.AWAITING_PARTICIPANT_ACCEPTANCE.value,
        ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value,
    }:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=f"Exchange cannot be reserved from status '{exchange.exchange_status}'.",
            status_code=status.HTTP_409_CONFLICT,
        )

    participants = (
        db.query(ExchangeParticipant)
        .filter(ExchangeParticipant.exchange_id == exchange_id)
        .all()
    )
    if not participants:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Exchange cycle has no registered participants.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    participant_item_map = {p.offered_item_id: p.user_id for p in participants}
    if set(participant_item_map.keys()) != set(unique_ids):
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Reservation item_ids must exactly match the exchange cycle's offered items.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    if require_all_confirmed:
        unaccepted = [p.user_id for p in participants if p.acceptance_status != AcceptanceStatus.ACCEPTED.value]
        unconfirmed = [p.user_id for p in participants if not p.availability_confirmation]
        if unaccepted or unconfirmed:
            raise SwapCircleError(
                code="INVALID_STATE_TRANSITION",
                message=(
                    "All participants must accept and confirm item availability "
                    "before items can be reserved."
                ),
                status_code=status.HTTP_409_CONFLICT,
                details={
                    "unaccepted_user_ids": unaccepted,
                    "unconfirmed_owner_ids": unconfirmed,
                },
            )

    locked_items = _lock_items_sorted(db, unique_ids)
    missing = [iid for iid in unique_ids if iid not in locked_items]
    if missing:
        db.rollback()
        raise SwapCircleError(
            code="NOT_FOUND",
            message="One or more items do not exist.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"missing_item_ids": missing},
        )

    unavailable = [
        iid for iid in unique_ids
        if locked_items[iid].availability_status != AvailabilityStatus.AVAILABLE.value
    ]
    unverified = [
        iid for iid in unique_ids
        if locked_items[iid].verification_status != VerificationStatus.VERIFIED.value
    ]
    wrong_owner = [
        iid for iid in unique_ids
        if locked_items[iid].owner_id != participant_item_map[iid]
    ]
    if unavailable or unverified or wrong_owner:
        db.rollback()
        raise SwapCircleError(
            code="RESERVATION_CONFLICT",
            message="One or more items are no longer eligible for reservation.",
            status_code=status.HTTP_409_CONFLICT,
            details={
                "unavailable_item_ids": unavailable,
                "unverified_item_ids": unverified,
                "owner_mismatch_item_ids": wrong_owner,
            },
        )

    existing_active = (
        db.query(Reservation.item_id)
        .filter(
            Reservation.item_id.in_(unique_ids),
            Reservation.reservation_status == ReservationStatus.ACTIVE.value,
        )
        .all()
    )
    if existing_active:
        conflicts = sorted({row[0] for row in existing_active})
        db.rollback()
        raise SwapCircleError(
            code="RESERVATION_CONFLICT",
            message="One or more items are already reserved in another exchange.",
            status_code=status.HTTP_409_CONFLICT,
            details={"conflicting_item_ids": conflicts},
        )

    settings = get_settings()
    expiry_hours = get_config_int(db, "reservation_expiry_hours", settings.reservation_expiry_hours)
    now = utc_now()
    expires_at = now + timedelta(hours=expiry_hours)

    created: list[Reservation] = []
    for iid in unique_ids:
        res = Reservation(
            exchange_id=exchange_id,
            item_id=iid,
            owner_id=locked_items[iid].owner_id,
            reservation_status=ReservationStatus.ACTIVE.value,
            created_at=now,
            expires_at=expires_at,
        )
        db.add(res)
        created.append(res)

    exchange.exchange_status = ExchangeStatus.RESERVED.value
    exchange.confirmation_deadline = expires_at

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SwapCircleError(
            code="RESERVATION_CONFLICT",
            message="Another exchange reserved one of these items concurrently.",
            status_code=status.HTTP_409_CONFLICT,
            details={"item_ids": unique_ids},
        ) from exc

    for res in created:
        db.refresh(res)
    return created


def release_reservations(
    db: Session,
    *,
    exchange_id: str,
    mark_exchange_cancelled: bool = True,
) -> list[Reservation]:
    """Safely release active reservations ONLY before physical handover starts (Doc Sec. 9.5)."""
    exchange = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == exchange_id).first()
    if exchange is None:
        raise SwapCircleError(
            code="NOT_FOUND",
            message="Exchange cycle not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if exchange.exchange_status not in RELEASABLE_EXCHANGE_STATUSES:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=(
                f"Cannot automatically release reservations when exchange is "
                f"'{exchange.exchange_status}'. Escalate handover issues to a dispute."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )

    active = (
        db.query(Reservation)
        .filter(
            Reservation.exchange_id == exchange_id,
            Reservation.reservation_status == ReservationStatus.ACTIVE.value,
        )
        .all()
    )
    now = utc_now()
    for res in active:
        res.reservation_status = ReservationStatus.RELEASED.value
        res.released_at = now

    if mark_exchange_cancelled:
        exchange.exchange_status = ExchangeStatus.CANCELLED.value

    db.commit()
    for res in active:
        db.refresh(res)
    return active


def process_expired_reservations(db: Session) -> tuple[list[str], int]:
    """Expire overdue pre-handover reservations without touching in-progress or disputed swaps."""
    now = utc_now()
    overdue_q = (
        db.query(Reservation)
        .join(ExchangeCycle, ExchangeCycle.exchange_id == Reservation.exchange_id)
        .filter(
            Reservation.reservation_status == ReservationStatus.ACTIVE.value,
            Reservation.expires_at <= now,
            ExchangeCycle.exchange_status.in_(RELEASABLE_EXCHANGE_STATUSES),
        )
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        overdue_q = overdue_q.with_for_update(skip_locked=True)

    overdue = overdue_q.all()
    if not overdue:
        return [], 0

    affected_exchange_ids = sorted({res.exchange_id for res in overdue})
    for res in overdue:
        res.reservation_status = ReservationStatus.EXPIRED.value
        res.released_at = now

    exchanges = (
        db.query(ExchangeCycle)
        .filter(ExchangeCycle.exchange_id.in_(affected_exchange_ids))
        .all()
    )
    for exchange in exchanges:
        if exchange.exchange_status in RELEASABLE_EXCHANGE_STATUSES:
            exchange.exchange_status = ExchangeStatus.EXPIRED.value

    db.commit()
    return affected_exchange_ids, len(overdue)


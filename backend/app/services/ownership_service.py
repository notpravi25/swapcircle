from dataclasses import dataclass

from fastapi import status
from sqlalchemy.orm import Session

from app.core.enums import (
    AvailabilityStatus,
    ExchangeStatus,
    ReservationStatus,
    VerificationStatus,
)
from app.core.exceptions import SwapCircleError
from app.database.base import utc_now
from app.models.exchange import (
    ExchangeCycle,
    ExchangeParticipant,
    ItemOwnershipHistory,
    Reservation,
)
from app.models.item import Item


@dataclass(frozen=True)
class OwnershipTransferResult:
    exchange_id: str
    already_completed: bool
    transferred_count: int
    new_item_ids: list[str]


def execute_atomic_ownership_transfer(db: Session, exchange_id: str) -> OwnershipTransferResult:
    """Atomically transfer permanent item ownership after ALL handover & receipt confirmations.

    Strictly enforces Doc Sec. 8.3 & Sec. 10.4:
      - Idempotent if exchange is already completed.
      - Rejects partial handovers / missing confirmations.
      - Marks original listings as 'exchanged' (frozen historical records).
      - Logs append-only item_ownership_history rows.
      - Creates new UNAVAILABLE item records under each receiver so the system
        NEVER automatically re-lists received items.
      - Marks active reservations 'completed' and exchange 'completed'.
      - Rolls back completely if any step fails.
    """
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

    if exchange.exchange_status == ExchangeStatus.COMPLETED.value:
        existing_history = (
            db.query(ItemOwnershipHistory)
            .filter(ItemOwnershipHistory.exchange_id == exchange_id)
            .count()
        )
        return OwnershipTransferResult(
            exchange_id=exchange_id,
            already_completed=True,
            transferred_count=existing_history,
            new_item_ids=[],
        )

    if exchange.exchange_status not in {
        ExchangeStatus.RESERVED.value,
        ExchangeStatus.READY_FOR_HANDOVER.value,
        ExchangeStatus.HANDOVER_IN_PROGRESS.value,
    }:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message=f"Ownership transfer is not allowed from status '{exchange.exchange_status}'.",
            status_code=status.HTTP_409_CONFLICT,
        )

    participants = (
        db.query(ExchangeParticipant)
        .filter(ExchangeParticipant.exchange_id == exchange_id)
        .all()
    )
    if len(participants) < 2:
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Exchange cycle has insufficient participants for ownership transfer.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    missing_handover = [p.user_id for p in participants if not p.handover_confirmation]
    missing_receipt = [p.user_id for p in participants if not p.receipt_confirmation]
    if missing_handover or missing_receipt:
        raise SwapCircleError(
            code="INVALID_STATE_TRANSITION",
            message="All participants must confirm both handover and receipt before ownership can transfer.",
            status_code=status.HTTP_409_CONFLICT,
            details={
                "missing_handover_user_ids": missing_handover,
                "missing_receipt_user_ids": missing_receipt,
            },
        )

    # Map each offered item to the participant who receives it.
    receiver_by_item: dict[str, str] = {p.received_item_id: p.user_id for p in participants}
    offered_ids = sorted(p.offered_item_id for p in participants)
    if set(receiver_by_item.keys()) != set(offered_ids):
        raise SwapCircleError(
            code="VALIDATION_ERROR",
            message="Exchange cycle item mapping is incomplete or not closed.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    items_q = db.query(Item).filter(Item.item_id.in_(offered_ids)).order_by(Item.item_id.asc())
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        items_q = items_q.with_for_update()
    locked_items = {row.item_id: row for row in items_q.all()}

    now = utc_now()
    new_item_ids: list[str] = []

    try:
        for participant in participants:
            item = locked_items.get(participant.offered_item_id)
            if item is None:
                raise SwapCircleError(
                    code="NOT_FOUND",
                    message=f"Item '{participant.offered_item_id}' not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if item.owner_id != participant.user_id:
                raise SwapCircleError(
                    code="INVALID_STATE_TRANSITION",
                    message=f"Ownership mismatch detected for item '{item.item_id}'.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            new_owner_id = receiver_by_item[item.item_id]

            # 1. Freeze the original listing as permanently exchanged.
            item.availability_status = AvailabilityStatus.EXCHANGED.value

            # 2. Record immutable ownership transfer history.
            db.add(
                ItemOwnershipHistory(
                    item_id=item.item_id,
                    previous_owner_id=participant.user_id,
                    new_owner_id=new_owner_id,
                    exchange_id=exchange_id,
                    transferred_at=now,
                )
            )

            # 3. Give the new owner control via a new UNAVAILABLE listing record
            #    so received items are NEVER automatically listed again (Doc Sec. 8.3).
            transferred_item = Item(
                owner_id=new_owner_id,
                item_name=item.item_name,
                category_id=item.category_id,
                description=item.description,
                condition=item.condition,
                defects=item.defects,
                availability_status=AvailabilityStatus.UNAVAILABLE.value,
                verification_status=VerificationStatus.PENDING.value,
                parent_item_id=item.item_id,
            )
            db.add(transferred_item)
            db.flush()
            new_item_ids.append(transferred_item.item_id)

        reservations = (
            db.query(Reservation)
            .filter(
                Reservation.exchange_id == exchange_id,
                Reservation.reservation_status == ReservationStatus.ACTIVE.value,
            )
            .all()
        )
        for res in reservations:
            res.reservation_status = ReservationStatus.COMPLETED.value

        exchange.exchange_status = ExchangeStatus.COMPLETED.value
        exchange.updated_at = now
        db.commit()
    except Exception:
        db.rollback()
        raise

    return OwnershipTransferResult(
        exchange_id=exchange_id,
        already_completed=False,
        transferred_count=len(offered_ids),
        new_item_ids=new_item_ids,
    )


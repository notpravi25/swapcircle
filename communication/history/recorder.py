"""Append-only event recorder used by Exchange Lifecycle and Disputes modules."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from communication.history.models import ExchangeEvent
from communication.shared.enums import ExchangeEventType


def record_exchange_event(
    db: Session,
    *,
    exchange_id: UUID,
    event_type: ExchangeEventType,
    actor_id: UUID | None = None,
    metadata: dict | None = None,
    is_private_dispute_event: bool = False,
) -> ExchangeEvent:
    """Append an immutable, monotonically sequenced exchange history event."""
    max_seq = (
        db.scalar(
            select(func.max(ExchangeEvent.sequence_number)).where(
                ExchangeEvent.exchange_id == exchange_id
            )
        )
        or 0
    )
    event = ExchangeEvent(
        exchange_id=exchange_id,
        sequence_number=max_seq + 1,
        event_type=event_type.value,
        actor_id=actor_id,
        event_metadata=metadata or {},
        is_private_dispute_event=is_private_dispute_event,
    )
    db.add(event)
    db.flush()
    return event

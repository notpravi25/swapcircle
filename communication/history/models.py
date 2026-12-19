"""SQLAlchemy model for immutable exchange event history."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from communication.shared.database import Base, utc_now
from communication.shared.exceptions import BusinessRuleError


class ExchangeEvent(Base):
    """Append-only event log recording every lifecycle and dispute milestone."""

    __tablename__ = "exchange_events"
    __table_args__ = (
        UniqueConstraint("exchange_id", "sequence_number", name="uq_exchange_event_seq"),
        Index("ix_exchange_events_exchange_seq", "exchange_id", "sequence_number"),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_private_dispute_event: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


@event.listens_for(ExchangeEvent, "before_update")
def _prevent_event_update(_mapper, _connection, _target) -> None:
    raise BusinessRuleError("Exchange history records are immutable and cannot be modified.")


@event.listens_for(ExchangeEvent, "before_delete")
def _prevent_event_delete(_mapper, _connection, _target) -> None:
    raise BusinessRuleError("Exchange history records are immutable and cannot be deleted.")

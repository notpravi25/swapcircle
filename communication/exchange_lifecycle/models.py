"""SQLAlchemy models for Exchange Lifecycle Management (aligned with Section 22)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from communication.shared.database import Base, utc_now
from communication.shared.enums import AcceptanceStatus, ExchangeStatus, ReservationState


class ExchangeCycle(Base):
    """Represents a 2-person, 3-person, or extended circular item exchange."""

    __tablename__ = "exchange_cycles"

    exchange_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    exchange_type: Mapped[str] = mapped_column(String(32), nullable=False)
    participant_count: Mapped[int] = mapped_column(Integer, nullable=False)
    exchange_status: Mapped[str] = mapped_column(
        String(40), default=ExchangeStatus.PROPOSED.value, index=True, nullable=False
    )
    reservation_status: Mapped[str] = mapped_column(
        String(32), default=ReservationState.NONE.value, nullable=False
    )
    reservation_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    confirmation_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    compatibility_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    partial_handover_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completion_processed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    participants: Mapped[list["ExchangeParticipant"]] = relationship(
        back_populates="exchange",
        cascade="all, delete-orphan",
        order_by="ExchangeParticipant.created_at",
    )
    cancellation: Mapped["ExchangeCancellation | None"] = relationship(
        back_populates="exchange",
        uselist=False,
        cascade="all, delete-orphan",
    )


class ExchangeParticipant(Base):
    """Tracks each user's offered/received items and lifecycle confirmations."""

    __tablename__ = "exchange_participants"
    __table_args__ = (
        UniqueConstraint("exchange_id", "user_id", name="uq_exchange_participant_user"),
    )

    participant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    offered_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    received_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)

    acceptance_status: Mapped[str] = mapped_column(
        String(20), default=AcceptanceStatus.PENDING.value, nullable=False
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    availability_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    availability_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    handover_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    handover_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    receipt_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    receipt_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    exchange: Mapped["ExchangeCycle"] = relationship(back_populates="participants")


class ExchangeCancellation(Base):
    """Audit record for cancellation or handover-abort details (Section 9.5)."""

    __tablename__ = "exchange_cancellations"

    cancellation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    cancelled_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    stage_at_cancellation: Mapped[str] = mapped_column(String(40), nullable=False)
    reservation_release_status: Mapped[str] = mapped_column(String(32), nullable=False)
    cancelled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    exchange: Mapped["ExchangeCycle"] = relationship(back_populates="cancellation")


class ExchangeExternalOperation(Base):
    """Durable operation log for idempotent, recoverable Member 2 external calls.

    Enforces single active claim per (exchange_id, operation_type) and records
    PENDING / SUCCEEDED / FAILED / AMBIGUOUS states so retries never duplicate
    ownership transfers or silently mask external failures.
    """

    __tablename__ = "exchange_external_operations"
    __table_args__ = (
        UniqueConstraint(
            "exchange_id",
            "operation_type",
            name="uq_exchange_external_operation_type",
        ),
    )

    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    operation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import AcceptanceStatus, ExchangeStatus, ReservationStatus
from app.database.base import Base, TimestampMixin, new_uuid_str, utc_now


class ExchangeCycle(TimestampMixin, Base):
    __tablename__ = "exchange_cycles"

    exchange_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    exchange_type: Mapped[str] = mapped_column(String(24), nullable=False)
    participant_count: Mapped[int] = mapped_column(Integer, nullable=False)
    exchange_status: Mapped[str] = mapped_column(
        String(48), default=ExchangeStatus.PROPOSED.value, nullable=False, index=True
    )
    confirmation_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    participants: Mapped[list["ExchangeParticipant"]] = relationship(
        back_populates="exchange", cascade="all, delete-orphan"
    )
    reservations: Mapped[list["Reservation"]] = relationship(
        back_populates="exchange", cascade="all, delete-orphan"
    )


class ExchangeParticipant(Base):
    __tablename__ = "exchange_participants"

    participant_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    exchange_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    offered_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False
    )
    received_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False
    )
    acceptance_status: Mapped[str] = mapped_column(
        String(24), default=AcceptanceStatus.PENDING.value, nullable=False
    )
    availability_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    handover_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    receipt_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    exchange: Mapped["ExchangeCycle"] = relationship(back_populates="participants")

    __table_args__ = (
        UniqueConstraint("exchange_id", "user_id", name="uq_exchange_participant_user"),
        UniqueConstraint("exchange_id", "offered_item_id", name="uq_exchange_participant_offered"),
    )


class Reservation(Base):
    """Atomic item reservation ledger. Partial unique index blocks double-booking at DB level."""

    __tablename__ = "reservations"

    reservation_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    exchange_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    reservation_status: Mapped[str] = mapped_column(
        String(24), default=ReservationStatus.ACTIVE.value, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    exchange: Mapped["ExchangeCycle"] = relationship(back_populates="reservations")

    __table_args__ = (
        # Database-level safety net enforced on BOTH PostgreSQL and SQLite:
        Index(
            "uq_active_reservation_per_item",
            "item_id",
            unique=True,
            postgresql_where=text("reservation_status = 'active'"),
            sqlite_where=text("reservation_status = 'active'"),
        ),
    )


class ItemOwnershipHistory(Base):
    """Append-only permanent ownership transfer trail (Doc Sec. 8.3 & Sec. 22.10)."""

    __tablename__ = "item_ownership_history"

    ownership_history_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    previous_owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    new_owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    exchange_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exchange_cycles.exchange_id", ondelete="RESTRICT"), nullable=False
    )
    transferred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("item_id", "exchange_id", name="uq_ownership_history_item_exchange"),
    )


class Notification(Base):
    """Base in-app notifications table (Doc Sec. 22.14; service owned by Member 4)."""

    __tablename__ = "notifications"

    notification_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    notification_type: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


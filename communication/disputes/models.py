"""SQLAlchemy models for Disputes, Evidence, Responses, Misconduct, and Appeals."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from communication.shared.database import Base, utc_now
from communication.shared.enums import AppealStatus, DisputeStatus, MisconductAction


class Dispute(Base):
    """Structured exchange dispute record."""

    __tablename__ = "disputes"

    dispute_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reporter_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    reported_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), index=True, nullable=True
    )
    dispute_category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    dispute_status: Mapped[str] = mapped_column(
        String(32), default=DisputeStatus.SUBMITTED.value, index=True, nullable=False
    )
    admin_decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_admin_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    evidence: Mapped[list["DisputeEvidence"]] = relationship(
        back_populates="dispute", cascade="all, delete-orphan"
    )
    responses: Mapped[list["DisputeResponse"]] = relationship(
        back_populates="dispute",
        cascade="all, delete-orphan",
        order_by="DisputeResponse.created_at",
    )
    misconduct_records: Mapped[list["MisconductRecord"]] = relationship(
        back_populates="dispute", cascade="all, delete-orphan"
    )


class DisputeEvidence(Base):
    """Private evidence attachment metadata (files stored in Supabase Storage)."""

    __tablename__ = "dispute_evidence"

    evidence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    dispute_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.dispute_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    submitted_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    dispute: Mapped["Dispute"] = relationship(back_populates="evidence")


class DisputeResponse(Base):
    """Written response submitted by an involved exchange participant."""

    __tablename__ = "dispute_responses"

    response_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    dispute_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.dispute_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    responder_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    dispute: Mapped["Dispute"] = relationship(back_populates="responses")


class MisconductRecord(Base):
    """Admin-verified misconduct record (strictly separate from ordinary ratings)."""

    __tablename__ = "misconduct_records"

    misconduct_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    dispute_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.dispute_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    verified_reason: Mapped[str] = mapped_column(Text, nullable=False)
    action_taken: Mapped[str] = mapped_column(
        String(32), default=MisconductAction.WARNING.value, nullable=False
    )
    administrator_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    moderation_audit_ref: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    dispute: Mapped["Dispute"] = relationship(back_populates="misconduct_records")
    appeals: Mapped[list["UserAppeal"]] = relationship(
        back_populates="misconduct", cascade="all, delete-orphan"
    )


class UserAppeal(Base):
    """Appeal submitted by a user contesting a verified misconduct decision."""

    __tablename__ = "user_appeals"

    appeal_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    misconduct_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("misconduct_records.misconduct_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    dispute_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.dispute_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    appeal_status: Mapped[str] = mapped_column(
        String(32), default=AppealStatus.SUBMITTED.value, index=True, nullable=False
    )
    reviewed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    misconduct: Mapped["MisconductRecord"] = relationship(back_populates="appeals")


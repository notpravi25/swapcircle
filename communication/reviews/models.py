"""SQLAlchemy model for Verified Reviews (kept strictly separate from misconduct)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from communication.shared.database import Base, utc_now


class Review(Base):
    """Post-completion verified exchange review."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint(
            "exchange_id",
            "reviewer_id",
            "reviewed_user_id",
            name="uq_review_exchange_reviewer_recipient",
        ),
        CheckConstraint("communication_rating >= 1 AND communication_rating <= 5", name="ck_comm_rating"),
        CheckConstraint("condition_accuracy_rating >= 1 AND condition_accuracy_rating <= 5", name="ck_cond_rating"),
        CheckConstraint("reliability_rating >= 1 AND reliability_rating <= 5", name="ck_rel_rating"),
        CheckConstraint("overall_rating >= 1.0 AND overall_rating <= 5.0", name="ck_overall_rating"),
    )

    review_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reviewer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    reviewed_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)

    communication_rating: Mapped[int] = mapped_column(Integer, nullable=False)
    condition_accuracy_rating: Mapped[int] = mapped_column(Integer, nullable=False)
    reliability_rating: Mapped[int] = mapped_column(Integer, nullable=False)
    overall_rating: Mapped[float] = mapped_column(Float, nullable=False)
    review_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


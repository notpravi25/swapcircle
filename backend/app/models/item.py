from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    AvailabilityStatus,
    ImageType,
    PreferenceType,
    VerificationStatus,
)
from app.database.base import Base, TimestampMixin, new_uuid_str, utc_now


class Item(TimestampMixin, Base):
    """Item listing. verification_status and availability_status are intentionally separate."""

    __tablename__ = "items"

    item_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    category_id: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    condition: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    defects: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Separate axes (Doc Sec. 3.3 & Sec. 8): a verified item can be temporarily unavailable.
    availability_status: Mapped[str] = mapped_column(
        String(32), default=AvailabilityStatus.AVAILABLE.value, nullable=False, index=True
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), default=VerificationStatus.PENDING.value, nullable=False, index=True
    )

    declared_location_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("user_locations.location_id", ondelete="SET NULL"), nullable=True
    )
    # Links a new owner's re-listable record back to the prior exchanged listing (Doc Sec. 8.3).
    parent_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="SET NULL"), nullable=True
    )

    owner: Mapped["User"] = relationship(back_populates="items", foreign_keys=[owner_id])  # type: ignore[name-defined]
    images: Mapped[list["ItemImage"]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )
    wanted_items: Mapped[list["WantedItem"]] = relationship(
        back_populates="item",
        foreign_keys="WantedItem.item_id",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_items_eligibility", "availability_status", "verification_status", "category_id"),
    )


class ItemImage(Base):
    __tablename__ = "item_images"

    image_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Sanitized public copy (EXIF stripped).
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    # Restricted original copy (admin-only verification evidence).
    original_storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_type: Mapped[str] = mapped_column(
        String(32), default=ImageType.GALLERY.value, nullable=False
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), default=VerificationStatus.PENDING.value, nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    item: Mapped["Item"] = relationship(back_populates="images")
    verification_record: Mapped["ImageVerificationRecord | None"] = relationship(
        back_populates="image", uselist=False, cascade="all, delete-orphan"
    )


class ImageVerificationRecord(Base):
    """Restricted EXIF GPS verification evidence. Never exposed in public API responses."""

    __tablename__ = "image_verification_records"

    verification_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    image_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("item_images.image_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    extracted_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    extracted_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    declared_location_reference: Mapped[str | None] = mapped_column(String(36), nullable=True)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_result: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    verification_reason: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    image: Mapped["ItemImage"] = relationship(back_populates="verification_record")


class WantedItem(Base):
    """Desired exchange preference bound to a specific offered listing (Doc Sec. 5)."""

    __tablename__ = "wanted_items"

    wanted_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="CASCADE"), nullable=False, index=True
    )
    preferred_item_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    preferred_category: Mapped[str | None] = mapped_column(String(48), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preference_type: Mapped[str] = mapped_column(
        String(32), default=PreferenceType.TEXT.value, nullable=False
    )
    target_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("items.item_id", ondelete="SET NULL"), nullable=True
    )

    item: Mapped["Item"] = relationship(back_populates="wanted_items", foreign_keys=[item_id])


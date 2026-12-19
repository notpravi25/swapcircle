from sqlalchemy import Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import AccountStatus, EmailVerificationStatus, LocationType, UserRole
from app.database.base import Base, TimestampMixin, new_uuid_str


class User(TimestampMixin, Base):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    auth_user_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    profile_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), default=EmailVerificationStatus.UNVERIFIED.value, nullable=False
    )
    account_status: Mapped[str] = mapped_column(
        String(32), default=AccountStatus.ACTIVE.value, nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), default=UserRole.USER.value, nullable=False)
    registered_location_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("user_locations.location_id", ondelete="SET NULL", use_alter=True, name="fk_users_registered_location"),
        nullable=True,
    )

    locations: Mapped[list["UserLocation"]] = relationship(
        back_populates="user",
        foreign_keys="UserLocation.user_id",
        cascade="all, delete-orphan",
    )
    items: Mapped[list["Item"]] = relationship(back_populates="owner", foreign_keys="Item.owner_id")  # type: ignore[name-defined]


class UserLocation(TimestampMixin, Base):
    """Stores private location data. Never serialize exact coordinates publicly."""

    __tablename__ = "user_locations"

    location_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    locality: Mapped[str] = mapped_column(String(160), nullable=False)
    location_type: Mapped[str] = mapped_column(
        String(24), default=LocationType.REGISTERED.value, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="locations", foreign_keys=[user_id])

    __table_args__ = (Index("ix_user_locations_user_type", "user_id", "location_type"),)


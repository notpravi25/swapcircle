"""SQLAlchemy models for Private and Group Chat (aligned with Section 22)."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from communication.shared.database import Base, utc_now
from communication.shared.enums import MessageType


class Conversation(Base):
    """One private (2-person) or group (3+ person) conversation per exchange."""

    __tablename__ = "conversations"

    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    exchange_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exchange_cycles.exchange_id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    conversation_type: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    members: Mapped[list["ConversationMember"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )


class ConversationMember(Base):
    """Tracks authorized participants and per-user read cursor in a conversation."""

    __tablename__ = "conversation_members"
    __table_args__ = (
        UniqueConstraint("conversation_id", "user_id", name="uq_conversation_member_user"),
    )

    conversation_member_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.conversation_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="members")


class Message(Base):
    """Persistent chat message (image binaries stay in Supabase Storage, never DB)."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "sender_id",
            "client_message_id",
            name="uq_message_client_idempotency",
        ),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.conversation_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sender_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), index=True, nullable=False)
    message_type: Mapped[str] = mapped_column(
        String(16), default=MessageType.TEXT.value, nullable=False
    )
    message_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    attachment_content_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attachment_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    client_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


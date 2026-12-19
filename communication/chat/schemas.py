"""Pydantic schemas for Private and Group Chat endpoints and WebSocket events."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from communication.shared.enums import ConversationType, MessageType


class CreateConversationRequest(BaseModel):
    exchange_id: UUID


class SendMessageRequest(BaseModel):
    message_text: str = Field(..., min_length=1, max_length=2000)
    client_message_id: str | None = Field(default=None, max_length=128)


class ConversationMemberResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    last_read_at: datetime | None
    joined_at: datetime


class ConversationResponse(BaseModel):
    conversation_id: UUID
    exchange_id: UUID
    conversation_type: ConversationType
    created_at: datetime
    members: list[ConversationMemberResponse]
    unread_count: int = 0


class MessageResponse(BaseModel):
    message_id: UUID
    conversation_id: UUID
    sender_id: UUID
    message_type: MessageType
    message_text: str | None
    attachment_path: str | None
    attachment_content_type: str | None
    attachment_size_bytes: int | None
    attachment_preview_url: str | None = None
    client_message_id: str | None = None
    created_at: datetime


class AttachmentUrlResponse(BaseModel):
    message_id: UUID
    attachment_path: str
    signed_url: str
    expires_in_seconds: int


class ReadStatusResponse(BaseModel):
    conversation_id: UUID
    user_id: UUID
    last_read_at: datetime
    unread_count: int


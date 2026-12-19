"""Pydantic schemas for Module C – Notification System."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from communication.shared.enums import NotificationEventType


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    notification_id: UUID
    user_id: UUID
    event_type: NotificationEventType
    content: str
    exchange_id: UUID | None
    conversation_id: UUID | None
    extra_data: dict
    is_read: bool
    read_at: datetime | None
    created_at: datetime


class NotificationListResponse(BaseModel):
    items: list[NotificationResponse]
    unread_count: int
    total: int


class UnreadCountResponse(BaseModel):
    unread_count: int


class MarkAllReadResponse(BaseModel):
    updated_count: int


class DispatchNotificationRequest(BaseModel):
    user_id: UUID
    event_type: NotificationEventType
    content: str = Field(..., min_length=1, max_length=1000)
    exchange_id: UUID | None = None
    conversation_id: UUID | None = None
    dedup_key: str | None = Field(default=None, max_length=128)
    extra_data: dict = Field(default_factory=dict)


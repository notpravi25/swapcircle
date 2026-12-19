"""Reusable notification dispatcher with extensible delivery channels."""

import logging
from collections.abc import Iterable
import threading
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from communication.notifications.models import Notification
from communication.shared.enums import NotificationEventType

logger = logging.getLogger(__name__)
_DEDUP_LOCK = threading.Lock()


class NotificationChannel(Protocol):
    """Extension hook for future email or push notification channels."""

    def deliver(self, notification: Notification) -> None: ...


class NotificationDispatcher:
    """Central notification service reusable across all backend modules."""

    def __init__(self, extra_channels: list[NotificationChannel] | None = None) -> None:
        self._extra_channels = extra_channels or []

    def send(
        self,
        db: Session,
        *,
        user_id: UUID,
        event_type: NotificationEventType,
        content: str,
        exchange_id: UUID | None = None,
        conversation_id: UUID | None = None,
        dedup_key: str | None = None,
        extra_data: dict | None = None,
    ) -> Notification:
        """Persist an in-app notification, deduplicating when dedup_key is provided."""
        if dedup_key:
            existing = db.scalar(
                select(Notification).where(
                    Notification.user_id == user_id,
                    Notification.dedup_key == dedup_key,
                )
            )
            if existing is not None:
                return existing

        notification = Notification(
            user_id=user_id,
            event_type=event_type.value,
            content=content,
            exchange_id=exchange_id,
            conversation_id=conversation_id,
            dedup_key=dedup_key,
            extra_data=extra_data or {},
        )
        if dedup_key:
            dialect_name = db.get_bind().dialect.name if db.get_bind() is not None else ""
            if dialect_name == "sqlite":
                with _DEDUP_LOCK:
                    existing = db.scalar(
                        select(Notification).where(
                            Notification.user_id == user_id,
                            Notification.dedup_key == dedup_key,
                        )
                    )
                    if existing is not None:
                        return existing
                    db.add(notification)
                    try:
                        db.flush()
                    except IntegrityError:
                        db.rollback()
                        existing = db.scalar(
                            select(Notification).where(
                                Notification.user_id == user_id,
                                Notification.dedup_key == dedup_key,
                            )
                        )
                        if existing is not None:
                            return existing
                        raise
            else:
                try:
                    with db.begin_nested():
                        db.add(notification)
                        db.flush()
                except IntegrityError:
                    existing = db.scalar(
                        select(Notification).where(
                            Notification.user_id == user_id,
                            Notification.dedup_key == dedup_key,
                        )
                    )
                    if existing is not None:
                        return existing
                    raise
        else:
            db.add(notification)
            db.flush()

        for channel in self._extra_channels:
            try:
                channel.deliver(notification)
            except Exception:  # pragma: no cover - defensive hook
                logger.exception("Notification channel delivery failed for %s", notification.notification_id)

        return notification

    def notify_users(
        self,
        db: Session,
        *,
        user_ids: Iterable[UUID],
        event_type: NotificationEventType,
        content: str,
        exchange_id: UUID | None = None,
        conversation_id: UUID | None = None,
        dedup_key_prefix: str | None = None,
        extra_data: dict | None = None,
    ) -> list[Notification]:
        """Broadcast a notification to multiple unique recipients."""
        notifications: list[Notification] = []
        seen: set[UUID] = set()
        for uid in user_ids:
            if uid in seen:
                continue
            seen.add(uid)
            dedup_key = f"{dedup_key_prefix}:{uid}" if dedup_key_prefix else None
            notifications.append(
                self.send(
                    db,
                    user_id=uid,
                    event_type=event_type,
                    content=content,
                    exchange_id=exchange_id,
                    conversation_id=conversation_id,
                    dedup_key=dedup_key,
                    extra_data=extra_data,
                )
            )
        return notifications


notification_dispatcher = NotificationDispatcher()


"""Service layer for Module C – Notification System."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from communication.notifications.dispatcher import notification_dispatcher
from communication.notifications.models import Notification
from communication.notifications.schemas import (
    DispatchNotificationRequest,
    NotificationListResponse,
    NotificationResponse,
)
from communication.shared.auth import CurrentUser
from communication.shared.database import utc_now
from communication.shared.exceptions import ForbiddenError, NotFoundError


class NotificationService:
    """Provides authorized notification retrieval, read-state management, and dispatch."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _get_owned_notification(
        self, notification_id: UUID, actor: CurrentUser
    ) -> Notification:
        notif = self.db.scalar(
            select(Notification).where(Notification.notification_id == notification_id)
        )
        if notif is None:
            raise NotFoundError(f"Notification '{notification_id}' not found.")
        if notif.user_id != actor.user_id:
            raise ForbiddenError("You are not authorized to access this notification.")
        return notif

    def list_notifications(
        self,
        actor: CurrentUser,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> NotificationListResponse:
        base_filter = [Notification.user_id == actor.user_id]
        if unread_only:
            base_filter.append(Notification.is_read.is_(False))

        total = (
            self.db.scalar(select(func.count()).select_from(Notification).where(*base_filter))
            or 0
        )
        unread_count = self.get_unread_count(actor)

        stmt = (
            select(Notification)
            .where(*base_filter)
            .order_by(Notification.created_at.desc())
            .offset(offset)
            .limit(min(max(limit, 1), 200))
        )
        items = self.db.scalars(stmt).all()
        return NotificationListResponse(
            items=[NotificationResponse.model_validate(n) for n in items],
            unread_count=unread_count,
            total=total,
        )

    def get_notification(
        self, notification_id: UUID, actor: CurrentUser
    ) -> NotificationResponse:
        notif = self._get_owned_notification(notification_id, actor)
        return NotificationResponse.model_validate(notif)

    def get_unread_count(self, actor: CurrentUser) -> int:
        return (
            self.db.scalar(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.user_id == actor.user_id,
                    Notification.is_read.is_(False),
                )
            )
            or 0
        )

    def mark_as_read(
        self, notification_id: UUID, actor: CurrentUser
    ) -> NotificationResponse:
        notif = self._get_owned_notification(notification_id, actor)
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = utc_now()
            self.db.commit()
        return NotificationResponse.model_validate(notif)

    def mark_all_as_read(self, actor: CurrentUser) -> int:
        unread = self.db.scalars(
            select(Notification).where(
                Notification.user_id == actor.user_id,
                Notification.is_read.is_(False),
            )
        ).all()
        now = utc_now()
        for notif in unread:
            notif.is_read = True
            notif.read_at = now
        self.db.commit()
        return len(unread)

    def dispatch(self, payload: DispatchNotificationRequest) -> NotificationResponse:
        notif = notification_dispatcher.send(
            self.db,
            user_id=payload.user_id,
            event_type=payload.event_type,
            content=payload.content,
            exchange_id=payload.exchange_id,
            conversation_id=payload.conversation_id,
            dedup_key=payload.dedup_key,
            extra_data=payload.extra_data,
        )
        self.db.commit()
        return NotificationResponse.model_validate(notif)


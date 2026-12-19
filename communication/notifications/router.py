"""FastAPI router for Module C – Notification System."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from communication.notifications.schemas import (
    DispatchNotificationRequest,
    MarkAllReadResponse,
    NotificationListResponse,
    NotificationResponse,
    UnreadCountResponse,
)
from communication.notifications.service import NotificationService
from communication.shared.auth import CurrentUser, get_active_user, require_admin
from communication.shared.database import get_db

router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])


def get_notification_service(db: Session = Depends(get_db)) -> NotificationService:
    return NotificationService(db=db)


@router.get("", response_model=NotificationListResponse)
def list_my_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(get_active_user),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationListResponse:
    """Retrieve in-app notifications belonging strictly to the authenticated user."""
    return service.list_notifications(
        actor=current_user, unread_only=unread_only, limit=limit, offset=offset
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
def get_my_unread_count(
    current_user: CurrentUser = Depends(get_active_user),
    service: NotificationService = Depends(get_notification_service),
) -> UnreadCountResponse:
    return UnreadCountResponse(unread_count=service.get_unread_count(actor=current_user))


@router.get("/{notification_id}", response_model=NotificationResponse)
def get_single_notification(
    notification_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationResponse:
    return service.get_notification(notification_id, actor=current_user)


@router.post("/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationResponse:
    return service.mark_as_read(notification_id, actor=current_user)


@router.post("/read-all", response_model=MarkAllReadResponse)
def mark_all_notifications_read(
    current_user: CurrentUser = Depends(get_active_user),
    service: NotificationService = Depends(get_notification_service),
) -> MarkAllReadResponse:
    count = service.mark_all_as_read(actor=current_user)
    return MarkAllReadResponse(updated_count=count)


@router.post(
    "/dispatch",
    response_model=NotificationResponse,
    status_code=status.HTTP_201_CREATED,
)
def dispatch_notification(
    payload: DispatchNotificationRequest,
    _admin: CurrentUser = Depends(require_admin),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationResponse:
    """Admin/system trigger allowing other modules to emit notifications consistently."""
    return service.dispatch(payload)


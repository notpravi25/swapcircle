"""FastAPI router for Module F – Exchange History and Impact Tracker."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from communication.history.schemas import (
    CommunityImpactResponse,
    ExchangeTimelineResponse,
    ItemReuseHistoryResponse,
    ParticipantHistoryEntry,
    UserImpactResponse,
)
from communication.history.service import HistoryAndImpactService
from communication.shared.auth import CurrentUser, get_active_user, get_optional_active_user
from communication.shared.database import get_db

router = APIRouter(prefix="/api/v1/history", tags=["History & Impact"])


def get_history_service(db: Session = Depends(get_db)) -> HistoryAndImpactService:
    return HistoryAndImpactService(db=db)


@router.get("/exchanges/{exchange_id}/events", response_model=ExchangeTimelineResponse)
def get_exchange_event_timeline(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: HistoryAndImpactService = Depends(get_history_service),
) -> ExchangeTimelineResponse:
    """Retrieve immutable chronological event history for an exchange (participants/admins only)."""
    return service.get_exchange_timeline(exchange_id, actor=current_user)


@router.get("/users/{user_id}", response_model=list[ParticipantHistoryEntry])
def get_user_exchange_history(
    user_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: HistoryAndImpactService = Depends(get_history_service),
) -> list[ParticipantHistoryEntry]:
    """Retrieve personal exchange history (restricted to the user or an administrator)."""
    return service.get_participant_history(user_id, actor=current_user)


@router.get("/items/{item_id}/reuse", response_model=ItemReuseHistoryResponse)
def get_item_reuse_history(
    item_id: UUID,
    current_user: CurrentUser | None = Depends(get_optional_active_user),
    service: HistoryAndImpactService = Depends(get_history_service),
) -> ItemReuseHistoryResponse:
    """Count completed reuses of an item (exchange IDs shown only to authorized participants/admins)."""
    return service.get_item_reuse_history(item_id, actor=current_user)


@router.get("/impact/community", response_model=CommunityImpactResponse)
def get_community_impact(
    service: HistoryAndImpactService = Depends(get_history_service),
) -> CommunityImpactResponse:
    """Community-wide reuse statistics with clearly labelled environmental estimates."""
    return service.get_community_impact()


@router.get("/impact/users/{user_id}", response_model=UserImpactResponse)
def get_user_impact(
    user_id: UUID,
    current_user: CurrentUser | None = Depends(get_optional_active_user),
    service: HistoryAndImpactService = Depends(get_history_service),
) -> UserImpactResponse:
    """Individual user reuse contributions (cancelled_exchanges visible only to self or admin)."""
    return service.get_user_impact(user_id, actor=current_user)


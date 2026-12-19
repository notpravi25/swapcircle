"""Graph-based matching API router (Section 7, 15, 23, 24.G)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query

from app.core.assumed_interfaces import (
    AuthenticatedUser,
    MatchingDataRepository,
    NotificationEmitter,
    get_current_user,
    get_notification_emitter,
    get_repository,
)
from app.schemas.matching import (
    CandidateCycleOut,
    DismissMatchResponse,
    GenerateMatchesRequest,
    MatchListResponse,
    ValidateMatchRequest,
    ValidateMatchResponse,
    WishlistAlertCheckResponse,
)
from app.services.matching_service import MatchingService

router = APIRouter(prefix="/api/v1/matching", tags=["Matching"])


def _get_matching_service(
    repo: MatchingDataRepository = Depends(get_repository),
    notifier: NotificationEmitter = Depends(get_notification_emitter),
) -> MatchingService:
    return MatchingService(repo=repo, notifier=notifier)


@router.post("/generate", response_model=MatchListResponse)
def generate_candidate_cycles(
    payload: Optional[GenerateMatchesRequest] = Body(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> MatchListResponse:
    """Generate and rank 2-person, 3-person, and bounded 4+ person candidate cycles."""
    return service.generate_matches_for_user(current_user.user_id, payload)


@router.get("/cycles", response_model=MatchListResponse)
def retrieve_suggested_matches(
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> MatchListResponse:
    """Retrieve ranked, non-dismissed candidate exchange cycles for the current user."""
    return service.list_user_matches(current_user.user_id)


@router.get("/cycles/{match_id}", response_model=CandidateCycleOut)
def retrieve_match_details(
    match_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> CandidateCycleOut:
    """Retrieve detailed hop mapping and compatibility score breakdown for a cycle."""
    return service.get_match_details(current_user.user_id, match_id)


@router.post("/cycles/{match_id}/dismiss", response_model=DismissMatchResponse)
def dismiss_match_suggestion(
    match_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> DismissMatchResponse:
    """Dismiss a candidate cycle ('Not this one') without altering item availability."""
    return service.dismiss_match(current_user.user_id, match_id)


@router.post("/validate", response_model=ValidateMatchResponse)
def validate_current_match_eligibility(
    payload: ValidateMatchRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> ValidateMatchResponse:
    """Revalidate all items & users in a candidate cycle right before reservation."""
    _ = current_user
    return service.validate_match_for_reservation(payload.match_id)


@router.post("/alerts/check-listing/{item_id}", response_model=WishlistAlertCheckResponse)
def trigger_wishlist_match_alerts(
    item_id: str,
    background_tasks: BackgroundTasks,
    radius_km: Optional[float] = Query(default=None),
    async_mode: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: MatchingService = Depends(_get_matching_service),
) -> WishlistAlertCheckResponse:
    """Check if a newly verified listing matches nearby users' wishlists (Section 15)."""
    _ = current_user
    if async_mode:
        background_tasks.add_task(service.check_new_listing_alerts, item_id, radius_km)
        return WishlistAlertCheckResponse(item_id=item_id, notified_user_ids=[], alert_count=0)
    return service.check_new_listing_alerts(item_id, radius_km)

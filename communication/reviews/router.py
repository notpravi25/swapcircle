"""FastAPI router for Module D – Ratings and Reviews."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from communication.reviews.schemas import (
    CreateReviewRequest,
    ReviewResponse,
    UserRatingSummaryResponse,
)
from communication.reviews.service import ReviewService
from communication.shared.auth import CurrentUser, get_active_user
from communication.shared.database import get_db

router = APIRouter(prefix="/api/v1/reviews", tags=["Ratings & Reviews"])


def get_review_service(db: Session = Depends(get_db)) -> ReviewService:
    return ReviewService(db=db)


@router.post("", response_model=ReviewResponse, status_code=status.HTTP_201_CREATED)
def submit_review(
    payload: CreateReviewRequest,
    current_user: CurrentUser = Depends(get_active_user),
    service: ReviewService = Depends(get_review_service),
) -> ReviewResponse:
    """Submit a verified review for another participant after a completed exchange."""
    return service.submit_review(payload, actor=current_user)


@router.get("/exchanges/{exchange_id}", response_model=list[ReviewResponse])
def list_exchange_reviews(
    exchange_id: UUID,
    current_user: CurrentUser = Depends(get_active_user),
    service: ReviewService = Depends(get_review_service),
) -> list[ReviewResponse]:
    """List verified reviews associated with a specific exchange."""
    return service.get_exchange_reviews(exchange_id, actor=current_user)


@router.get("/users/{user_id}/summary", response_model=UserRatingSummaryResponse)
def get_user_rating_summary(
    user_id: UUID,
    service: ReviewService = Depends(get_review_service),
) -> UserRatingSummaryResponse:
    """Retrieve a user's verified review count, average ratings, and written feedback."""
    return service.get_user_rating_summary(user_id)


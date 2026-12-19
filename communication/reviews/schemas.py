"""Pydantic schemas for Module D – Ratings and Reviews."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreateReviewRequest(BaseModel):
    exchange_id: UUID
    reviewed_user_id: UUID
    communication_rating: int = Field(..., ge=1, le=5)
    condition_accuracy_rating: int = Field(..., ge=1, le=5)
    reliability_rating: int = Field(..., ge=1, le=5)
    overall_rating: float | None = Field(default=None, ge=1.0, le=5.0)
    review_text: str | None = Field(default=None, max_length=2000)


class ReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    review_id: UUID
    exchange_id: UUID
    reviewer_id: UUID
    reviewed_user_id: UUID
    communication_rating: int
    condition_accuracy_rating: int
    reliability_rating: int
    overall_rating: float
    review_text: str | None
    is_verified: bool
    created_at: datetime


class UserRatingSummaryResponse(BaseModel):
    user_id: UUID
    verified_review_count: int
    average_overall_rating: float | None
    average_communication_rating: float | None
    average_condition_accuracy_rating: float | None
    average_reliability_rating: float | None
    reviews: list[ReviewResponse]


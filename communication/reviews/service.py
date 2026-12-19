"""Service layer for Module D – Ratings and Reviews."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from communication.exchange_lifecycle.models import ExchangeCycle
from communication.reviews.models import Review
from communication.reviews.schemas import (
    CreateReviewRequest,
    ReviewResponse,
    UserRatingSummaryResponse,
)
from communication.shared.auth import CurrentUser
from communication.shared.enums import ExchangeStatus
from communication.shared.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    UnauthorizedParticipantError,
)


class ReviewService:
    """Enforces post-completion verified review eligibility and rating aggregation."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def submit_review(
        self, payload: CreateReviewRequest, actor: CurrentUser
    ) -> ReviewResponse:
        exchange = self.db.scalar(
            select(ExchangeCycle)
            .options(selectinload(ExchangeCycle.participants))
            .where(ExchangeCycle.exchange_id == payload.exchange_id)
        )
        if exchange is None:
            raise NotFoundError(f"Exchange '{payload.exchange_id}' not found.")

        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.COMPLETED:
            raise BusinessRuleError(
                "Reviews are only allowed after an exchange is COMPLETED."
            )

        participant_ids = {p.user_id for p in exchange.participants}
        if actor.user_id not in participant_ids:
            raise UnauthorizedParticipantError(
                "Only participants of this exchange may submit reviews."
            )
        if payload.reviewed_user_id not in participant_ids:
            raise BusinessRuleError(
                "The reviewed user did not participate in this exchange."
            )
        if actor.user_id == payload.reviewed_user_id:
            raise BusinessRuleError("Participants cannot review themselves.")

        existing = self.db.scalar(
            select(Review).where(
                Review.exchange_id == payload.exchange_id,
                Review.reviewer_id == actor.user_id,
                Review.reviewed_user_id == payload.reviewed_user_id,
            )
        )
        if existing is not None:
            raise ConflictError(
                "You have already submitted a review for this participant in this exchange."
            )

        computed_overall = (
            round(payload.overall_rating, 2)
            if payload.overall_rating is not None
            else round(
                (
                    payload.communication_rating
                    + payload.condition_accuracy_rating
                    + payload.reliability_rating
                )
                / 3.0,
                2,
            )
        )

        review = Review(
            exchange_id=payload.exchange_id,
            reviewer_id=actor.user_id,
            reviewed_user_id=payload.reviewed_user_id,
            communication_rating=payload.communication_rating,
            condition_accuracy_rating=payload.condition_accuracy_rating,
            reliability_rating=payload.reliability_rating,
            overall_rating=computed_overall,
            review_text=payload.review_text.strip() if payload.review_text else None,
            is_verified=True,
        )
        self.db.add(review)
        self.db.commit()
        return ReviewResponse.model_validate(review)

    def get_exchange_reviews(
        self, exchange_id: UUID, actor: CurrentUser
    ) -> list[ReviewResponse]:
        exchange = self.db.scalar(
            select(ExchangeCycle)
            .options(selectinload(ExchangeCycle.participants))
            .where(ExchangeCycle.exchange_id == exchange_id)
        )
        if exchange is None:
            raise NotFoundError(f"Exchange '{exchange_id}' not found.")
        participant_ids = {p.user_id for p in exchange.participants}
        if not actor.is_admin and actor.user_id not in participant_ids:
            raise UnauthorizedParticipantError(
                "Only participants or administrators can view reviews for this exchange."
            )

        reviews = self.db.scalars(
            select(Review)
            .where(Review.exchange_id == exchange_id)
            .order_by(Review.created_at.desc())
        ).all()
        return [ReviewResponse.model_validate(r) for r in reviews]

    def get_user_rating_summary(self, user_id: UUID) -> UserRatingSummaryResponse:
        reviews = self.db.scalars(
            select(Review)
            .where(
                Review.reviewed_user_id == user_id,
                Review.is_verified.is_(True),
            )
            .order_by(Review.created_at.desc())
        ).all()

        count = len(reviews)
        if count == 0:
            return UserRatingSummaryResponse(
                user_id=user_id,
                verified_review_count=0,
                average_overall_rating=None,
                average_communication_rating=None,
                average_condition_accuracy_rating=None,
                average_reliability_rating=None,
                reviews=[],
            )

        return UserRatingSummaryResponse(
            user_id=user_id,
            verified_review_count=count,
            average_overall_rating=round(sum(r.overall_rating for r in reviews) / count, 2),
            average_communication_rating=round(
                sum(r.communication_rating for r in reviews) / count, 2
            ),
            average_condition_accuracy_rating=round(
                sum(r.condition_accuracy_rating for r in reviews) / count, 2
            ),
            average_reliability_rating=round(
                sum(r.reliability_rating for r in reviews) / count, 2
            ),
            reviews=[ReviewResponse.model_validate(r) for r in reviews],
        )


"""Service layer for Module F – Exchange History and Impact Tracker."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from communication.exchange_lifecycle.models import ExchangeCycle, ExchangeParticipant
from communication.history.models import ExchangeEvent
from communication.history.schemas import (
    CommunityImpactResponse,
    EnvironmentalEstimate,
    ExchangeEventResponse,
    ExchangeTimelineResponse,
    ItemReuseHistoryResponse,
    ParticipantHistoryEntry,
    UserImpactResponse,
)
from communication.shared.auth import CurrentUser
from communication.shared.enums import ExchangeStatus, ExchangeType
from communication.shared.exceptions import (
    ForbiddenError,
    NotFoundError,
    UnauthorizedParticipantError,
)

# Conservative illustrative estimate constants (always explicitly marked as estimates)
ESTIMATED_WASTE_AVOIDED_KG_PER_ITEM = 2.5
ESTIMATED_CO2_SAVED_KG_PER_ITEM = 8.0


def _build_estimate(reused_items: int) -> EnvironmentalEstimate:
    return EnvironmentalEstimate(
        is_estimate=True,
        estimated_waste_avoided_kg=round(reused_items * ESTIMATED_WASTE_AVOIDED_KG_PER_ITEM, 2),
        estimated_co2_saved_kg=round(reused_items * ESTIMATED_CO2_SAVED_KG_PER_ITEM, 2),
    )


class HistoryAndImpactService:
    """Provides chronological exchange timelines, participant history, and reuse impact metrics."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_exchange_timeline(
        self, exchange_id: UUID, actor: CurrentUser
    ) -> ExchangeTimelineResponse:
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
                "Only participants of this exchange or administrators can view its event history."
            )

        events = self.db.scalars(
            select(ExchangeEvent)
            .where(ExchangeEvent.exchange_id == exchange_id)
            .order_by(ExchangeEvent.sequence_number.asc(), ExchangeEvent.created_at.asc())
        ).all()

        return ExchangeTimelineResponse(
            exchange_id=exchange.exchange_id,
            exchange_status=ExchangeStatus(exchange.exchange_status),
            events=[ExchangeEventResponse.model_validate(e) for e in events],
        )

    def get_participant_history(
        self, user_id: UUID, actor: CurrentUser
    ) -> list[ParticipantHistoryEntry]:
        if not actor.is_admin and actor.user_id != user_id:
            raise ForbiddenError("You can only view your own personal exchange history.")

        rows = self.db.scalars(
            select(ExchangeParticipant)
            .options(selectinload(ExchangeParticipant.exchange))
            .where(ExchangeParticipant.user_id == user_id)
            .order_by(ExchangeParticipant.created_at.desc())
        ).all()

        return [
            ParticipantHistoryEntry(
                exchange_id=row.exchange.exchange_id,
                exchange_type=ExchangeType(row.exchange.exchange_type),
                exchange_status=ExchangeStatus(row.exchange.exchange_status),
                offered_item_id=row.offered_item_id,
                received_item_id=row.received_item_id,
                created_at=row.exchange.created_at,
                completed_at=row.exchange.completed_at,
            )
            for row in rows
        ]

    def get_item_reuse_history(
        self, item_id: UUID, actor: CurrentUser | None = None
    ) -> ItemReuseHistoryResponse:
        rows = self.db.scalars(
            select(ExchangeParticipant)
            .options(
                selectinload(ExchangeParticipant.exchange).selectinload(ExchangeCycle.participants)
            )
            .join(ExchangeCycle)
            .where(
                ExchangeParticipant.offered_item_id == item_id,
                ExchangeCycle.exchange_status == ExchangeStatus.COMPLETED.value,
            )
            .order_by(ExchangeCycle.completed_at.asc())
        ).all()

        visible_exchange_ids: list[UUID] = []
        if actor is not None:
            for row in rows:
                participant_ids = {p.user_id for p in row.exchange.participants}
                if actor.is_admin or actor.user_id in participant_ids:
                    visible_exchange_ids.append(row.exchange_id)

        return ItemReuseHistoryResponse(
            item_id=item_id,
            completed_reuse_count=len(rows),
            completed_exchange_ids=visible_exchange_ids,
        )

    def get_community_impact(self) -> CommunityImpactResponse:
        completed = self.db.scalars(
            select(ExchangeCycle)
            .options(selectinload(ExchangeCycle.participants))
            .where(ExchangeCycle.exchange_status == ExchangeStatus.COMPLETED.value)
        ).all()

        total_completed = len(completed)
        total_circular = sum(1 for ex in completed if ex.participant_count >= 3)
        total_reused_items = sum(ex.participant_count for ex in completed)
        unique_users = {p.user_id for ex in completed for p in ex.participants}

        return CommunityImpactResponse(
            total_completed_exchanges=total_completed,
            total_circular_exchanges=total_circular,
            total_reused_items=total_reused_items,
            unique_participants_in_completed_exchanges=len(unique_users),
            environmental_estimate=_build_estimate(total_reused_items),
        )

    def get_user_impact(
        self, user_id: UUID, actor: CurrentUser | None = None
    ) -> UserImpactResponse:
        participations = self.db.scalars(
            select(ExchangeParticipant)
            .options(selectinload(ExchangeParticipant.exchange))
            .where(ExchangeParticipant.user_id == user_id)
        ).all()

        completed_count = sum(
            1
            for p in participations
            if ExchangeStatus(p.exchange.exchange_status) == ExchangeStatus.COMPLETED
        )

        # Personal cancellation counts are private (visible only to self or admin)
        cancelled_count: int | None = None
        if actor is not None and (actor.is_admin or actor.user_id == user_id):
            cancelled_count = sum(
                1
                for p in participations
                if ExchangeStatus(p.exchange.exchange_status) == ExchangeStatus.CANCELLED
            )

        return UserImpactResponse(
            user_id=user_id,
            completed_exchanges=completed_count,
            cancelled_exchanges=cancelled_count,
            reused_items_contributed=completed_count,
            environmental_estimate=_build_estimate(completed_count),
        )


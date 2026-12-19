"""Bridge adapter connecting Member 3's Matching Engine outputs to Member 4's Lifecycle & Notifications.

Translates Member 3's ``CandidateCycleOut`` (handover hops + lowercase exchange types)
into Member 4's validated ``CreateProposalRequest``, and implements Member 3's
``NotificationEmitter`` Protocol using Member 4's persistent ``NotificationDispatcher``.
Member 4 never depends on Member 3's internal NetworkX graph implementation.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from communication.contracts.ports import CandidateParticipantInput
from communication.exchange_lifecycle.schemas import CreateProposalRequest
from communication.notifications.dispatcher import notification_dispatcher
from communication.shared.database import SessionLocal
from communication.shared.enums import ExchangeType, NotificationEventType
from communication.shared.exceptions import BusinessRuleError

# Deterministic namespace used ONLY when Member 3 sends non-UUID demo identifiers
# (e.g. "user_you", "item_steel_bottle"). Production UUID strings pass through unchanged.
SWAPCIRCLE_DEMO_ID_NAMESPACE = UUID("8b7d4c2a-5f1e-4b3a-9c6d-2e8f1a4b7c90")

_MEMBER3_EXCHANGE_TYPE_MAP: dict[str, ExchangeType] = {
    "two_way": ExchangeType.TWO_PERSON,
    "two_person": ExchangeType.TWO_PERSON,
    "three_way": ExchangeType.THREE_PERSON,
    "three_person": ExchangeType.THREE_PERSON,
    "extended_circular": ExchangeType.EXTENDED_CYCLE,
    "extended_cycle": ExchangeType.EXTENDED_CYCLE,
}


def normalize_entity_uuid(raw_id: str) -> UUID:
    """Parse a canonical UUID string, or deterministically map a non-UUID demo ID."""
    cleaned = raw_id.strip()
    if not cleaned:
        raise BusinessRuleError("Entity identifier cannot be empty.")
    try:
        return UUID(cleaned)
    except ValueError:
        return uuid5(SWAPCIRCLE_DEMO_ID_NAMESPACE, cleaned)


def map_member3_exchange_type(raw_exchange_type: str, hop_count: int) -> ExchangeType:
    """Translate Member 3's exchange_type enum values to Member 4's ExchangeType."""
    mapped = _MEMBER3_EXCHANGE_TYPE_MAP.get(raw_exchange_type.strip().lower())
    if mapped is not None:
        return mapped
    if hop_count == 2:
        return ExchangeType.TWO_PERSON
    if hop_count == 3:
        return ExchangeType.THREE_PERSON
    if hop_count >= 4:
        return ExchangeType.EXTENDED_CYCLE
    raise BusinessRuleError(f"Unsupported exchange_type '{raw_exchange_type}'.")


class Member3HandoverHopInput(BaseModel):
    """Matches Member 3's ``HandoverHopOut`` schema (extra fields ignored safely)."""

    model_config = ConfigDict(extra="ignore")

    giver_user_id: str = Field(..., min_length=1)
    receiver_user_id: str = Field(..., min_length=1)
    item_id: str = Field(..., min_length=1)


class CreateProposalFromMatchRequest(BaseModel):
    """Matches Member 3's ``CandidateCycleOut`` schema for direct proposal creation."""

    model_config = ConfigDict(extra="ignore")

    match_id: str | None = None
    exchange_type: str
    compatibility_score: float | None = Field(default=None, ge=0.0, le=100.0)
    confirmation_deadline: datetime | None = None
    auto_open: bool = True
    hops: list[Member3HandoverHopInput] = Field(..., min_length=2)


def convert_member3_cycle_to_proposal(
    match_payload: CreateProposalFromMatchRequest,
) -> CreateProposalRequest:
    """Convert Member 3's hop-based candidate cycle into Member 4's CreateProposalRequest.

    In Member 3's hop convention, each hop means ``giver_user_id`` hands ``item_id``
    to ``receiver_user_id``. Every participant must appear once as a giver and once
    as a receiver; Member 4's ``_validate_cycle_structure`` then enforces that the
    resulting edges form a single connected cycle.
    """
    offered_by_user: dict[str, str] = {}
    received_by_user: dict[str, str] = {}
    ordered_users: list[str] = []

    for hop in match_payload.hops:
        if hop.giver_user_id in offered_by_user:
            raise BusinessRuleError(
                "Invalid candidate match: duplicate giver_user_id in handover hops."
            )
        if hop.receiver_user_id in received_by_user:
            raise BusinessRuleError(
                "Invalid candidate match: duplicate receiver_user_id in handover hops."
            )
        offered_by_user[hop.giver_user_id] = hop.item_id
        received_by_user[hop.receiver_user_id] = hop.item_id
        ordered_users.append(hop.giver_user_id)

    if set(offered_by_user.keys()) != set(received_by_user.keys()):
        raise BusinessRuleError(
            "Invalid candidate match: givers and receivers must form a closed participant set."
        )

    participants = [
        CandidateParticipantInput(
            user_id=normalize_entity_uuid(uid),
            offered_item_id=normalize_entity_uuid(offered_by_user[uid]),
            received_item_id=normalize_entity_uuid(received_by_user[uid]),
        )
        for uid in ordered_users
    ]

    return CreateProposalRequest(
        exchange_type=map_member3_exchange_type(
            match_payload.exchange_type, len(participants)
        ),
        participants=participants,
        confirmation_deadline=match_payload.confirmation_deadline,
        compatibility_score=match_payload.compatibility_score,
        auto_open=match_payload.auto_open,
    )


class Member4NotificationEmitter:
    """Implements Member 3's ``NotificationEmitter`` using Member 4's persistent dispatcher."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal) -> None:
        self._session_factory = session_factory

    def emit_new_compatible_item_alert(
        self,
        recipient_user_id: str,
        new_item_id: str,
        new_item_name: str,
        approximate_distance_km: float,
        general_locality: str,
    ) -> str:
        """Persist a deduplicated wishlist match alert in Member 4's notifications table."""
        user_uuid = normalize_entity_uuid(recipient_user_id)
        content = (
            f"New compatible item '{new_item_name}' listed in "
            f"{general_locality} (~{approximate_distance_km} km away)."
        )
        db = self._session_factory()
        try:
            notif = notification_dispatcher.send(
                db,
                user_id=user_uuid,
                event_type=NotificationEventType.NEW_MATCH,
                content=content,
                dedup_key=f"wishlist_item:{new_item_id}:{recipient_user_id}",
                extra_data={
                    "source": "member3_wishlist_alert",
                    "item_id": new_item_id,
                    "item_name": new_item_name,
                    "approximate_distance_km": approximate_distance_km,
                    "general_locality": general_locality,
                },
            )
            db.commit()
            return str(notif.notification_id)
        finally:
            db.close()

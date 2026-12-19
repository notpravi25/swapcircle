"""Business logic for Module A – Exchange Lifecycle Management."""

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from communication.contracts.ports import (
    ItemEligibilityPort,
    ItemOwnershipCheckSpec,
    ItemReservationSpec,
    ItemTransferSpec,
    OwnershipTransferPort,
    ReservationPort,
)
from communication.exchange_lifecycle.models import (
    ExchangeCancellation,
    ExchangeCycle,
    ExchangeParticipant,
)
from communication.exchange_lifecycle.schemas import CreateProposalRequest
from communication.exchange_lifecycle.state_machine import validate_transition
from communication.history.recorder import record_exchange_event
from communication.notifications.dispatcher import notification_dispatcher
from communication.shared.auth import CurrentUser
from communication.shared.config import settings
from communication.shared.database import utc_now
from communication.shared.enums import (
    AcceptanceStatus,
    ExchangeEventType,
    ExchangeStatus,
    ExchangeType,
    NotificationEventType,
    ReservationState,
)
from communication.shared.exceptions import (
    BusinessRuleError,
    ConflictError,
    DuplicateCompletionError,
    InvalidStateTransitionError,
    NotFoundError,
    OwnershipTransferFailedError,
    ReservationConflictError,
    UnauthorizedParticipantError,
)

logger = logging.getLogger(__name__)


class ExchangeLifecycleService:
    """Controls all exchange states, confirmations, cancellations, and completion."""

    def __init__(
        self,
        db: Session,
        reservation_port: ReservationPort,
        ownership_port: OwnershipTransferPort,
        item_eligibility_port: ItemEligibilityPort | None = None,
    ) -> None:
        self.db = db
        self.reservation_port = reservation_port
        self.ownership_port = ownership_port
        self.item_eligibility_port = item_eligibility_port

    # --- Helpers ---

    def _load_exchange(self, exchange_id: UUID) -> ExchangeCycle:
        stmt = (
            select(ExchangeCycle)
            .options(
                selectinload(ExchangeCycle.participants),
                selectinload(ExchangeCycle.cancellation),
            )
            .where(ExchangeCycle.exchange_id == exchange_id)
            .execution_options(populate_existing=True)
        )
        exchange = self.db.scalar(stmt)
        if exchange is None:
            raise NotFoundError(f"Exchange '{exchange_id}' not found.")
        return exchange

    def _require_participant(
        self, exchange: ExchangeCycle, user_id: UUID
    ) -> ExchangeParticipant:
        for participant in exchange.participants:
            if participant.user_id == user_id:
                return participant
        raise UnauthorizedParticipantError(
            "You are not a participant in this exchange."
        )

    def _transition(self, exchange: ExchangeCycle, target: ExchangeStatus) -> None:
        current = ExchangeStatus(exchange.exchange_status)
        validate_transition(current, target)
        exchange.exchange_status = target.value
        exchange.updated_at = utc_now()

    def _participant_user_ids(self, exchange: ExchangeCycle) -> list[UUID]:
        return [p.user_id for p in exchange.participants]

    @staticmethod
    def _validate_cycle_structure(payload: CreateProposalRequest) -> None:
        participants = payload.participants
        count = len(participants)
        if count < 2:
            raise BusinessRuleError("An exchange cycle requires at least 2 participants.")

        if count == 2 and payload.exchange_type != ExchangeType.TWO_PERSON:
            raise BusinessRuleError("Two participants must use exchange_type TWO_PERSON.")
        if count == 3 and payload.exchange_type != ExchangeType.THREE_PERSON:
            raise BusinessRuleError("Three participants must use exchange_type THREE_PERSON.")
        if count >= 4 and payload.exchange_type != ExchangeType.EXTENDED_CYCLE:
            raise BusinessRuleError("Four or more participants must use exchange_type EXTENDED_CYCLE.")

        user_ids = [p.user_id for p in participants]
        offered_ids = [p.offered_item_id for p in participants]
        received_ids = [p.received_item_id for p in participants]

        if len(set(user_ids)) != count:
            raise BusinessRuleError("Duplicate users are not allowed in the same exchange cycle.")
        if len(set(offered_ids)) != count or len(set(received_ids)) != count:
            raise BusinessRuleError("Each offered and received item in a cycle must be unique.")
        if set(offered_ids) != set(received_ids):
            raise BusinessRuleError(
                "Invalid exchange cycle: received items must exactly match offered items."
            )
        for p in participants:
            if p.offered_item_id == p.received_item_id:
                raise BusinessRuleError("A participant cannot receive their own offered item.")

    # --- Queries ---

    def get_exchange(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        if not actor.is_admin:
            self._require_participant(exchange, actor.user_id)
        return exchange

    def list_exchanges_for_user(self, actor: CurrentUser) -> list[ExchangeCycle]:
        stmt = (
            select(ExchangeCycle)
            .options(
                selectinload(ExchangeCycle.participants),
                selectinload(ExchangeCycle.cancellation),
            )
            .order_by(ExchangeCycle.created_at.desc())
        )
        if not actor.is_admin:
            stmt = stmt.join(ExchangeParticipant).where(
                ExchangeParticipant.user_id == actor.user_id
            )
        return list(self.db.scalars(stmt).unique().all())

    # --- Proposal creation ---

    def create_proposal(
        self, payload: CreateProposalRequest, actor: CurrentUser | None = None
    ) -> ExchangeCycle:
        """Create an exchange proposal from Member 3 candidate cycle data.

        Authorization model (Option C – dual explicit paths):
        1. Trusted internal matching service (``UserRole.SERVICE``) or ``UserRole.ADMIN``
           may create proposals on behalf of matched participants.
        2. Regular authenticated users (``UserRole.USER``) may initiate a proposal ONLY
           when they themselves are a participant in the cycle.
        Every offered item's ownership and eligibility is validated via Member 2's
        ``ItemEligibilityPort`` before any database record is created.

        Note: Creating a proposal NEVER reserves any items.
        """
        if actor is None:
            raise UnauthorizedParticipantError(
                "An authenticated participant or authorized matching service is required to create a proposal."
            )

        self._validate_cycle_structure(payload)

        participant_user_ids = {p.user_id for p in payload.participants}
        if not (actor.is_admin or actor.is_service):
            if actor.user_id not in participant_user_ids:
                raise UnauthorizedParticipantError(
                    "Users may only create exchange proposals in which they are a participant."
                )

        if self.item_eligibility_port is not None:
            specs = [
                ItemOwnershipCheckSpec(owner_id=p.user_id, item_id=p.offered_item_id)
                for p in payload.participants
            ]
            eligibility = self.item_eligibility_port.validate_items_for_proposal(specs)
            if not eligibility.eligible:
                # Never leak private details about items belonging to other users
                raise BusinessRuleError(
                    "One or more items are not eligible or do not belong to the specified participants."
                )

        deadline = payload.confirmation_deadline or (
            utc_now() + timedelta(hours=settings.default_confirmation_deadline_hours)
        )

        exchange = ExchangeCycle(
            exchange_type=payload.exchange_type.value,
            participant_count=len(payload.participants),
            exchange_status=ExchangeStatus.PROPOSED.value,
            reservation_status=ReservationState.NONE.value,
            confirmation_deadline=deadline,
            compatibility_score=payload.compatibility_score,
        )
        for item in payload.participants:
            exchange.participants.append(
                ExchangeParticipant(
                    user_id=item.user_id,
                    offered_item_id=item.offered_item_id,
                    received_item_id=item.received_item_id,
                    acceptance_status=AcceptanceStatus.PENDING.value,
                )
            )

        self.db.add(exchange)
        self.db.flush()

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.PROPOSAL_CREATED,
            actor_id=actor.user_id if actor else None,
            metadata={
                "exchange_type": exchange.exchange_type,
                "participant_count": exchange.participant_count,
            },
        )

        if payload.auto_open:
            self._transition(exchange, ExchangeStatus.AWAITING_ACCEPTANCE)
            record_exchange_event(
                self.db,
                exchange_id=exchange.exchange_id,
                event_type=ExchangeEventType.PROPOSAL_OPENED,
                actor_id=actor.user_id if actor else None,
                metadata={"status": ExchangeStatus.AWAITING_ACCEPTANCE.value},
            )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.NEW_MATCH,
            content="You have a new SwapCircle exchange proposal awaiting your review.",
            exchange_id=exchange.exchange_id,
            dedup_key_prefix=f"new_match:{exchange.exchange_id}",
        )

        self.db.commit()
        logger.info(
            "Created exchange proposal %s (%s, %d participants)",
            exchange.exchange_id,
            exchange.exchange_type,
            exchange.participant_count,
        )
        return self._load_exchange(exchange.exchange_id)

    def open_proposal(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        """Explicitly transition a PROPOSED exchange to AWAITING_ACCEPTANCE."""
        exchange = self._load_exchange(exchange_id)
        if not actor.is_admin:
            self._require_participant(exchange, actor.user_id)
        self._transition(exchange, ExchangeStatus.AWAITING_ACCEPTANCE)
        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.PROPOSAL_OPENED,
            actor_id=actor.user_id,
        )
        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Acceptance and Rejection ---

    def accept_proposal(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        participant = self._require_participant(exchange, actor.user_id)

        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.AWAITING_ACCEPTANCE:
            raise InvalidStateTransitionError(
                f"Cannot accept proposal while exchange is '{exchange.exchange_status}'."
            )
        if AcceptanceStatus(participant.acceptance_status) == AcceptanceStatus.ACCEPTED:
            raise ConflictError("You have already accepted this exchange proposal.")

        now = utc_now()
        participant.acceptance_status = AcceptanceStatus.ACCEPTED.value
        participant.accepted_at = now

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.PARTICIPANT_ACCEPTED,
            actor_id=actor.user_id,
            metadata={"participant_id": str(participant.participant_id)},
        )

        all_accepted = all(
            AcceptanceStatus(p.acceptance_status) == AcceptanceStatus.ACCEPTED
            for p in exchange.participants
        )

        if all_accepted:
            self._transition(exchange, ExchangeStatus.AWAITING_OWNER_CONFIRMATION)
            notification_dispatcher.notify_users(
                self.db,
                user_ids=self._participant_user_ids(exchange),
                event_type=NotificationEventType.EXCHANGE_ACCEPTANCE,
                content="All participants accepted! Please manually confirm availability of your offered item.",
                exchange_id=exchange.exchange_id,
            )
        else:
            other_users = [uid for uid in self._participant_user_ids(exchange) if uid != actor.user_id]
            notification_dispatcher.notify_users(
                self.db,
                user_ids=other_users,
                event_type=NotificationEventType.EXCHANGE_ACCEPTANCE,
                content="A participant has accepted the exchange proposal.",
                exchange_id=exchange.exchange_id,
            )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    def reject_proposal(
        self, exchange_id: UUID, actor: CurrentUser, reason: str
    ) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        participant = self._require_participant(exchange, actor.user_id)

        current_status = ExchangeStatus(exchange.exchange_status)
        if current_status not in {ExchangeStatus.PROPOSED, ExchangeStatus.AWAITING_ACCEPTANCE}:
            raise InvalidStateTransitionError(
                f"Cannot reject proposal while exchange is '{exchange.exchange_status}'."
            )

        now = utc_now()
        participant.acceptance_status = AcceptanceStatus.REJECTED.value
        participant.accepted_at = now

        self._transition(exchange, ExchangeStatus.CANCELLED)

        cancellation = ExchangeCancellation(
            exchange_id=exchange.exchange_id,
            cancelled_by=actor.user_id,
            reason=reason,
            stage_at_cancellation=current_status.value,
            reservation_release_status=ReservationState.NONE.value,
        )
        exchange.cancellation = cancellation
        self.db.add(cancellation)

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.PARTICIPANT_REJECTED,
            actor_id=actor.user_id,
            metadata={"reason": reason},
        )
        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.EXCHANGE_CANCELLED,
            actor_id=actor.user_id,
            metadata={"reason": reason, "stage": current_status.value},
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.EXCHANGE_REJECTION,
            content=f"The exchange proposal was rejected and cancelled: {reason}",
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Owner Availability Confirmation & Member 2 Reservation Integration ---

    def confirm_owner_availability(
        self, exchange_id: UUID, actor: CurrentUser
    ) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        participant = self._require_participant(exchange, actor.user_id)

        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.AWAITING_OWNER_CONFIRMATION:
            raise InvalidStateTransitionError(
                f"Owner availability confirmation is only allowed in "
                f"'{ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value}' state "
                f"(current: '{exchange.exchange_status}')."
            )
        if participant.availability_confirmation:
            raise ConflictError("You have already confirmed availability for your item.")

        now = utc_now()
        participant.availability_confirmation = True
        participant.availability_confirmed_at = now

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.OWNER_CONFIRMED_AVAILABILITY,
            actor_id=actor.user_id,
            metadata={"offered_item_id": str(participant.offered_item_id)},
        )

        other_users = [uid for uid in self._participant_user_ids(exchange) if uid != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_users,
            event_type=NotificationEventType.OWNER_AVAILABILITY_CONFIRMATION,
            content="An item owner confirmed availability for their item.",
            exchange_id=exchange.exchange_id,
        )

        all_confirmed = all(p.availability_confirmation for p in exchange.participants)
        if all_confirmed:
            specs = [
                ItemReservationSpec(item_id=p.offered_item_id, owner_id=p.user_id)
                for p in exchange.participants
            ]
            res_result = self.reservation_port.reserve_items(
                exchange_id=exchange.exchange_id,
                items=specs,
                expires_at=exchange.confirmation_deadline,
            )
            if not res_result.success:
                exchange.reservation_status = ReservationState.CONFLICT.value
                record_exchange_event(
                    self.db,
                    exchange_id=exchange.exchange_id,
                    event_type=ExchangeEventType.RESERVATION_CONFLICT,
                    actor_id=actor.user_id,
                    metadata={
                        "conflict_item_ids": [str(i) for i in res_result.conflict_item_ids],
                        "message": res_result.message,
                    },
                )
                notification_dispatcher.notify_users(
                    self.db,
                    user_ids=self._participant_user_ids(exchange),
                    event_type=NotificationEventType.RESERVATION_UPDATE,
                    content=f"Reservation conflict detected: {res_result.message}",
                    exchange_id=exchange.exchange_id,
                )
                self.db.commit()
                raise ReservationConflictError(res_result.message)

            # Validated two-step progression: AWAITING_OWNER_CONFIRMATION -> RESERVED -> READY_FOR_HANDOVER
            self._transition(exchange, ExchangeStatus.RESERVED)
            exchange.reservation_status = ReservationState.ACTIVE.value
            exchange.reservation_ids = [str(rid) for rid in res_result.reservation_ids]

            record_exchange_event(
                self.db,
                exchange_id=exchange.exchange_id,
                event_type=ExchangeEventType.RESERVATION_FINALIZED,
                actor_id=actor.user_id,
                metadata={"reservation_ids": exchange.reservation_ids},
            )

            self._transition(exchange, ExchangeStatus.READY_FOR_HANDOVER)

            notification_dispatcher.notify_users(
                self.db,
                user_ids=self._participant_user_ids(exchange),
                event_type=NotificationEventType.RESERVATION_UPDATE,
                content="All items are reserved! Your exchange is now Ready for Handover.",
                exchange_id=exchange.exchange_id,
            )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Cancellation ---

    def cancel_exchange(
        self, exchange_id: UUID, actor: CurrentUser, reason: str
    ) -> ExchangeCycle:
        """Cancel an exchange safely based on its lifecycle stage.

        Critical rule: Once physical handover has started (HANDOVER_IN_PROGRESS),
        we NEVER release reservations blindly. Instead, we hold reservations and
        move the exchange to DISPUTED so ownership uncertainty is resolved safely.
        """
        exchange = self._load_exchange(exchange_id)
        if not actor.is_admin:
            self._require_participant(exchange, actor.user_id)

        current_status = ExchangeStatus(exchange.exchange_status)

        if current_status in {
            ExchangeStatus.PROPOSED,
            ExchangeStatus.AWAITING_ACCEPTANCE,
            ExchangeStatus.AWAITING_OWNER_CONFIRMATION,
        }:
            self._transition(exchange, ExchangeStatus.CANCELLED)
            release_status = ReservationState.NONE
        elif current_status in {ExchangeStatus.RESERVED, ExchangeStatus.READY_FOR_HANDOVER}:
            release_result = self.reservation_port.release_reservations(
                exchange_id=exchange.exchange_id,
                reason=f"cancelled_by_participant: {reason}",
            )
            exchange.reservation_status = release_result.state.value
            self._transition(exchange, ExchangeStatus.CANCELLED)
            release_status = release_result.state
        elif current_status == ExchangeStatus.HANDOVER_IN_PROGRESS:
            # Never release reservations during an active handover!
            exchange.partial_handover_detected = True
            exchange.reservation_status = ReservationState.HELD_FOR_DISPUTE.value
            self._transition(exchange, ExchangeStatus.DISPUTED)
            release_status = ReservationState.HELD_FOR_DISPUTE
            record_exchange_event(
                self.db,
                exchange_id=exchange.exchange_id,
                event_type=ExchangeEventType.HANDOVER_FAILURE_REPORTED,
                actor_id=actor.user_id,
                metadata={
                    "reason": reason,
                    "note": "Cancellation requested during handover; reservations held pending dispute resolution.",
                },
            )
        else:
            raise InvalidStateTransitionError(
                f"Cannot cancel exchange in '{exchange.exchange_status}' state."
            )

        cancellation = ExchangeCancellation(
            exchange_id=exchange.exchange_id,
            cancelled_by=actor.user_id,
            reason=reason,
            stage_at_cancellation=current_status.value,
            reservation_release_status=release_status.value,
        )
        exchange.cancellation = cancellation
        self.db.add(cancellation)

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.EXCHANGE_CANCELLED,
            actor_id=actor.user_id,
            metadata={
                "reason": reason,
                "stage_at_cancellation": current_status.value,
                "reservation_release_status": release_status.value,
                "resulting_status": exchange.exchange_status,
            },
        )

        if ExchangeStatus(exchange.exchange_status) == ExchangeStatus.DISPUTED:
            notif_msg = (
                "Exchange cancellation was requested after handover started. "
                "Items remain held and the exchange is now DISPUTED for safe resolution."
            )
        else:
            notif_msg = f"Exchange has been cancelled: {reason}"

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.EXCHANGE_CANCELLATION,
            content=notif_msg,
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Member 2 Reservation Expiry Event ---

    def handle_expiry_event(
        self, exchange_id: UUID, actor: CurrentUser, reason: str
    ) -> ExchangeCycle:
        """Process a proposal or reservation expiry event triggered by Member 2."""
        exchange = self._load_exchange(exchange_id)
        current_status = ExchangeStatus(exchange.exchange_status)

        # validate_transition rejects HANDOVER_IN_PROGRESS, COMPLETED, CANCELLED, EXPIRED, DISPUTED
        self._transition(exchange, ExchangeStatus.EXPIRED)

        if ReservationState(exchange.reservation_status) == ReservationState.ACTIVE:
            self.reservation_port.release_reservations(
                exchange_id=exchange.exchange_id,
                reason=f"expired: {reason}",
            )
            exchange.reservation_status = ReservationState.EXPIRED.value

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.EXCHANGE_EXPIRED,
            actor_id=actor.user_id,
            metadata={"previous_status": current_status.value, "reason": reason},
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.RESERVATION_EXPIRY_REMINDER,
            content=f"Exchange expired ({reason}). Any pre-handover reservations were released.",
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Handover & Receipt Confirmation ---

    def initiate_handover(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        self._require_participant(exchange, actor.user_id)
        self._transition(exchange, ExchangeStatus.HANDOVER_IN_PROGRESS)

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.HANDOVER_INITIATED,
            actor_id=actor.user_id,
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.HANDOVER_REMINDER,
            content="Handover has started. Please confirm when you hand over and receive your items.",
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    def confirm_handover(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        participant = self._require_participant(exchange, actor.user_id)

        if ExchangeStatus(exchange.exchange_status) == ExchangeStatus.COMPLETED:
            raise DuplicateCompletionError("Exchange is already completed.")
        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.HANDOVER_IN_PROGRESS:
            raise InvalidStateTransitionError(
                f"Cannot confirm handover while exchange is '{exchange.exchange_status}'."
            )
        if participant.handover_confirmation:
            raise ConflictError("You have already confirmed handing over your item.")

        now = utc_now()
        participant.handover_confirmation = True
        participant.handover_confirmed_at = now
        if participant.receipt_confirmation:
            participant.confirmed_at = now

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.ITEM_HANDED_OVER,
            actor_id=actor.user_id,
            metadata={"offered_item_id": str(participant.offered_item_id)},
        )

        other_users = [uid for uid in self._participant_user_ids(exchange) if uid != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_users,
            event_type=NotificationEventType.HANDOVER_CONFIRMATION,
            content="A participant confirmed handing over their offered item.",
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    def confirm_receipt(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        exchange = self._load_exchange(exchange_id)
        participant = self._require_participant(exchange, actor.user_id)

        if ExchangeStatus(exchange.exchange_status) == ExchangeStatus.COMPLETED:
            raise DuplicateCompletionError("Exchange is already completed.")
        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.HANDOVER_IN_PROGRESS:
            raise InvalidStateTransitionError(
                f"Cannot confirm receipt while exchange is '{exchange.exchange_status}'."
            )
        if participant.receipt_confirmation:
            raise ConflictError("You have already confirmed receiving your item.")

        now = utc_now()
        participant.receipt_confirmation = True
        participant.receipt_confirmed_at = now
        if participant.handover_confirmation:
            participant.confirmed_at = now

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.ITEM_RECEIVED,
            actor_id=actor.user_id,
            metadata={"received_item_id": str(participant.received_item_id)},
        )

        other_users = [uid for uid in self._participant_user_ids(exchange) if uid != actor.user_id]
        notification_dispatcher.notify_users(
            self.db,
            user_ids=other_users,
            event_type=NotificationEventType.HANDOVER_CONFIRMATION,
            content="A participant confirmed receiving their expected item.",
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    def report_handover_failure(
        self, exchange_id: UUID, actor: CurrentUser, reason: str
    ) -> ExchangeCycle:
        """Handle partial handover or failed receipt without releasing reservations."""
        exchange = self._load_exchange(exchange_id)
        self._require_participant(exchange, actor.user_id)

        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.HANDOVER_IN_PROGRESS:
            raise InvalidStateTransitionError(
                f"Handover failure can only be reported during '{ExchangeStatus.HANDOVER_IN_PROGRESS.value}'."
            )

        exchange.partial_handover_detected = True
        exchange.reservation_status = ReservationState.HELD_FOR_DISPUTE.value
        self._transition(exchange, ExchangeStatus.DISPUTED)

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.HANDOVER_FAILURE_REPORTED,
            actor_id=actor.user_id,
            metadata={"reason": reason},
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.DISPUTE_SUBMITTED,
            content=(
                f"A handover/receipt issue was reported ({reason}). "
                "The exchange is marked DISPUTED and items remain held pending resolution."
            ),
            exchange_id=exchange.exchange_id,
        )

        self.db.commit()
        return self._load_exchange(exchange.exchange_id)

    # --- Completion & Member 2 Atomic Ownership Transfer ---

    def complete_exchange(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        """Validate all confirmations, trigger Member 2 ownership transfer, and complete."""
        exchange = self._load_exchange(exchange_id)
        self._require_participant(exchange, actor.user_id)

        # Guard against duplicate completion before touching ownership transfer
        if (
            ExchangeStatus(exchange.exchange_status) == ExchangeStatus.COMPLETED
            or exchange.completion_processed
        ):
            raise DuplicateCompletionError(
                "Exchange has already been completed and cannot be completed a second time."
            )

        if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.HANDOVER_IN_PROGRESS:
            raise InvalidStateTransitionError(
                f"Cannot complete exchange while in '{exchange.exchange_status}' state."
            )

        missing_handover = [
            str(p.user_id) for p in exchange.participants if not p.handover_confirmation
        ]
        if missing_handover:
            raise BusinessRuleError(
                f"Cannot complete exchange: missing handover confirmation from {len(missing_handover)} participant(s)."
            )

        missing_receipt = [
            str(p.user_id) for p in exchange.participants if not p.receipt_confirmation
        ]
        if missing_receipt:
            raise BusinessRuleError(
                f"Cannot complete exchange: missing receipt confirmation from {len(missing_receipt)} participant(s)."
            )

        # Map each offered item to the participant receiving it
        receiver_by_item: dict[UUID, UUID] = {
            p.received_item_id: p.user_id for p in exchange.participants
        }
        transfers = [
            ItemTransferSpec(
                item_id=p.offered_item_id,
                from_owner_id=p.user_id,
                to_owner_id=receiver_by_item[p.offered_item_id],
            )
            for p in exchange.participants
        ]

        transfer_result = self.ownership_port.transfer_ownership(
            exchange_id=exchange.exchange_id,
            transfers=transfers,
        )
        if not transfer_result.success:
            record_exchange_event(
                self.db,
                exchange_id=exchange.exchange_id,
                event_type=ExchangeEventType.OWNERSHIP_TRANSFER_FAILED,
                actor_id=actor.user_id,
                metadata={"message": transfer_result.message},
            )
            self.db.commit()
            raise OwnershipTransferFailedError(
                f"Ownership transfer failed: {transfer_result.message}"
            )

        self._transition(exchange, ExchangeStatus.COMPLETED)
        exchange.completion_processed = True
        exchange.completed_at = utc_now()
        exchange.reservation_status = ReservationState.COMPLETED.value

        record_exchange_event(
            self.db,
            exchange_id=exchange.exchange_id,
            event_type=ExchangeEventType.EXCHANGE_COMPLETED,
            actor_id=actor.user_id,
            metadata={
                "transferred_item_ids": [str(i) for i in transfer_result.transferred_item_ids],
                "auto_relisted": False,
            },
        )

        notification_dispatcher.notify_users(
            self.db,
            user_ids=self._participant_user_ids(exchange),
            event_type=NotificationEventType.EXCHANGE_COMPLETION,
            content=(
                "Exchange completed! Ownership has been transferred. "
                "Your received item remains private until you choose to list it. You may now leave verified reviews."
            ),
            exchange_id=exchange.exchange_id,
            dedup_key_prefix=f"exchange_completed:{exchange.exchange_id}",
        )

        self.db.commit()
        logger.info("Exchange %s completed successfully.", exchange.exchange_id)
        return self._load_exchange(exchange.exchange_id)

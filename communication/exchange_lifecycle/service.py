"""Business logic for Module A – Exchange Lifecycle Management."""

import logging
from datetime import timedelta, timezone
import threading
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    ExchangeExternalOperation,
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
    ExternalOperationStatus,
    ExternalOperationType,
    NotificationEventType,
    ReservationState,
)
from communication.shared.exceptions import (
    BusinessRuleError,
    ConflictError,
    DuplicateCompletionError,
    ExternalServiceError,
    InvalidStateTransitionError,
    NotFoundError,
    OwnershipTransferFailedError,
    ReservationConflictError,
    UnauthorizedParticipantError,
)

logger = logging.getLogger(__name__)

# In-process per-exchange coordination lock complementing DB unique constraints
# (prevents concurrent threads within one worker from racing on the same exchange).
_EXCHANGE_LOCKS_GUARD = threading.Lock()
_EXCHANGE_LOCKS: dict[UUID, threading.Lock] = {}


def _get_exchange_lock(exchange_id: UUID) -> threading.Lock:
    with _EXCHANGE_LOCKS_GUARD:
        lock = _EXCHANGE_LOCKS.get(exchange_id)
        if lock is None:
            lock = threading.Lock()
            _EXCHANGE_LOCKS[exchange_id] = lock
        return lock


def _as_utc(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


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

    def _claim_external_operation(
        self,
        exchange_id: UUID,
        op_type: ExternalOperationType,
        idempotency_key: str,
    ) -> tuple[ExchangeExternalOperation, bool]:
        """Claim or inspect a durable external operation row before calling Member 2.

        Returns ``(op, already_succeeded)``.
        - Raises ``ConflictError`` if an operation is currently ``PENDING``.
        - Raises ``ExternalServiceError`` / ``OwnershipTransferFailedError`` if ``AMBIGUOUS``
          so Member 4 NEVER issues an uncontrolled duplicate transfer or release.
        - Returns ``(op, True)`` if ``SUCCEEDED`` (enables crash-recovery reconciliation!).
        - Transitions ``FAILED -> PENDING`` (incrementing attempt_count) for safe retry.
        """
        existing = self.db.scalar(
            select(ExchangeExternalOperation).where(
                ExchangeExternalOperation.exchange_id == exchange_id,
                ExchangeExternalOperation.operation_type == op_type.value,
            )
        )
        if existing is not None:
            status = ExternalOperationStatus(existing.status)
            if status == ExternalOperationStatus.SUCCEEDED:
                return existing, True
            if status == ExternalOperationStatus.PENDING:
                raise ConflictError(
                    f"External operation '{op_type.value}' is already in progress for this exchange."
                )
            if status == ExternalOperationStatus.AMBIGUOUS:
                msg = (
                    f"Previous '{op_type.value}' call returned an ambiguous/unknown result "
                    f"(idempotency_key={existing.idempotency_key}). Reconcile with Member 2 before retrying."
                )
                if op_type == ExternalOperationType.OWNERSHIP_TRANSFER:
                    raise OwnershipTransferFailedError(msg)
                raise ExternalServiceError(msg)

            # Safe retry of a deterministic FAILED attempt
            existing.status = ExternalOperationStatus.PENDING.value
            existing.attempt_count += 1
            existing.last_error = None
            existing.updated_at = utc_now()
            self.db.commit()
            return existing, False

        op = ExchangeExternalOperation(
            exchange_id=exchange_id,
            operation_type=op_type.value,
            idempotency_key=idempotency_key,
            status=ExternalOperationStatus.PENDING.value,
            attempt_count=1,
        )
        self.db.add(op)
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError(
                f"Concurrent '{op_type.value}' operation already claimed for this exchange."
            ) from exc
        return op, False

    def _execute_reservation(
        self, exchange: ExchangeCycle, actor: CurrentUser
    ) -> ExchangeCycle:
        """Validate item eligibility and execute Member 2's atomic reservation safely."""
        if self.item_eligibility_port is not None:
            elig_specs = [
                ItemOwnershipCheckSpec(owner_id=p.user_id, item_id=p.offered_item_id)
                for p in exchange.participants
            ]
            elig = self.item_eligibility_port.validate_items_for_proposal(elig_specs)
            if not elig.eligible:
                raise BusinessRuleError(
                    "One or more items are no longer eligible for reservation."
                )

        idempotency_key = f"reserve:{exchange.exchange_id}"
        op, already_succeeded = self._claim_external_operation(
            exchange.exchange_id, ExternalOperationType.RESERVE, idempotency_key
        )

        if already_succeeded:
            reservation_ids = op.result_payload.get("reservation_ids", [])
        else:
            specs = [
                ItemReservationSpec(item_id=p.offered_item_id, owner_id=p.user_id)
                for p in exchange.participants
            ]
            try:
                res_result = self.reservation_port.reserve_items(
                    exchange_id=exchange.exchange_id,
                    items=specs,
                    expires_at=exchange.confirmation_deadline,
                    idempotency_key=idempotency_key,
                )
            except Exception as exc:
                op.status = ExternalOperationStatus.AMBIGUOUS.value
                op.last_error = str(exc)
                op.updated_at = utc_now()
                record_exchange_event(
                    self.db,
                    exchange_id=exchange.exchange_id,
                    event_type=ExchangeEventType.RESERVATION_CONFLICT,
                    actor_id=actor.user_id,
                    metadata={"error": str(exc), "ambiguous": True},
                )
                self.db.commit()
                raise ExternalServiceError(
                    f"Reservation request failed with uncertain outcome: {exc}"
                ) from exc

            if res_result.ambiguous:
                op.status = ExternalOperationStatus.AMBIGUOUS.value
                op.last_error = res_result.message
                op.updated_at = utc_now()
                self.db.commit()
                raise ExternalServiceError(
                    f"Reservation returned an ambiguous outcome: {res_result.message}"
                )

            if not res_result.success:
                op.status = ExternalOperationStatus.FAILED.value
                op.last_error = res_result.message
                op.updated_at = utc_now()
                exchange.reservation_status = res_result.state.value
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
                    content=f"Reservation could not be completed: {res_result.message}",
                    exchange_id=exchange.exchange_id,
                )
                self.db.commit()
                if res_result.state == ReservationState.CONFLICT or res_result.conflict_item_ids:
                    raise ReservationConflictError(res_result.message)
                raise ExternalServiceError(res_result.message or "Reservation failed.")

            reservation_ids = [str(rid) for rid in res_result.reservation_ids]
            op.status = ExternalOperationStatus.SUCCEEDED.value
            op.result_payload = {"reservation_ids": reservation_ids}
            op.updated_at = utc_now()
            self.db.commit()

        # Reload fresh exchange state after durable op commit
        exchange = self._load_exchange(exchange.exchange_id)
        if ExchangeStatus(exchange.exchange_status) == ExchangeStatus.AWAITING_OWNER_CONFIRMATION:
            self._transition(exchange, ExchangeStatus.RESERVED)
            exchange.reservation_status = ReservationState.ACTIVE.value
            exchange.reservation_ids = reservation_ids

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
                dedup_key_prefix=f"reserved:{exchange.exchange_id}",
            )
            self.db.commit()

        return self._load_exchange(exchange.exchange_id)

    @staticmethod
    def _validate_cycle_structure(payload: CreateProposalRequest) -> None:
        """Verify participants form ONE valid connected exchange cycle of length N."""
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

        owner_by_offered_item = {p.offered_item_id: p for p in participants}
        for p in participants:
            if p.offered_item_id == p.received_item_id:
                raise BusinessRuleError("A participant cannot receive their own offered item.")
            if p.received_item_id not in owner_by_offered_item:
                raise BusinessRuleError(
                    "Invalid exchange cycle: every requested item must be offered by another participant in the cycle."
                )

        # Single connected cycle walk: must visit all N participants exactly once and return to start.
        visited_users: set[UUID] = set()
        current = participants[0]
        for _ in range(count):
            if current.user_id in visited_users:
                raise BusinessRuleError(
                    "Invalid exchange cycle: participants form disconnected sub-cycles instead of one connected cycle."
                )
            visited_users.add(current.user_id)
            current = owner_by_offered_item[current.received_item_id]

        if current.user_id != participants[0].user_id or len(visited_users) != count:
            raise BusinessRuleError(
                "Invalid exchange cycle: all participants must belong to one connected cycle."
            )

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
        with _get_exchange_lock(exchange_id):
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

            other_users = [
                uid for uid in self._participant_user_ids(exchange) if uid != actor.user_id
            ]
            notification_dispatcher.notify_users(
                self.db,
                user_ids=other_users,
                event_type=NotificationEventType.OWNER_AVAILABILITY_CONFIRMATION,
                content="An item owner confirmed availability for their item.",
                exchange_id=exchange.exchange_id,
            )
            self.db.commit()

            exchange = self._load_exchange(exchange.exchange_id)
            all_confirmed = all(p.availability_confirmation for p in exchange.participants)
            if all_confirmed:
                return self._execute_reservation(exchange, actor)
            return exchange

    def retry_reservation(self, exchange_id: UUID, actor: CurrentUser) -> ExchangeCycle:
        """Safely retry reservation after a transient external failure once all owners confirmed."""
        with _get_exchange_lock(exchange_id):
            exchange = self._load_exchange(exchange_id)
            if not actor.is_admin:
                self._require_participant(exchange, actor.user_id)

            if ExchangeStatus(exchange.exchange_status) != ExchangeStatus.AWAITING_OWNER_CONFIRMATION:
                raise InvalidStateTransitionError(
                    f"Reservation retry is only allowed in "
                    f"'{ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value}' state."
                )
            if not all(p.availability_confirmation for p in exchange.participants):
                raise BusinessRuleError(
                    "Cannot reserve items until every item owner has confirmed availability."
                )
            return self._execute_reservation(exchange, actor)

    # --- Cancellation ---

    def cancel_exchange(
        self, exchange_id: UUID, actor: CurrentUser, reason: str
    ) -> ExchangeCycle:
        """Cancel an exchange safely based on its lifecycle stage.

        Critical rule: Once physical handover has started (HANDOVER_IN_PROGRESS),
        we NEVER release reservations blindly. Instead, we hold reservations and
        move the exchange to DISPUTED so ownership uncertainty is resolved safely.
        Before handover, external reservation release MUST succeed before local
        cancellation is committed.
        """
        with _get_exchange_lock(exchange_id):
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
                idempotency_key = f"release_cancel:{exchange.exchange_id}"
                op, already_succeeded = self._claim_external_operation(
                    exchange.exchange_id,
                    ExternalOperationType.RELEASE_CANCEL,
                    idempotency_key,
                )
                if not already_succeeded:
                    try:
                        release_result = self.reservation_port.release_reservations(
                            exchange_id=exchange.exchange_id,
                            reason=f"cancelled_by_participant: {reason}",
                            idempotency_key=idempotency_key,
                        )
                    except Exception as exc:
                        op.status = ExternalOperationStatus.AMBIGUOUS.value
                        op.last_error = str(exc)
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Reservation release failed with uncertain outcome: {exc}"
                        ) from exc

                    if release_result.ambiguous:
                        op.status = ExternalOperationStatus.AMBIGUOUS.value
                        op.last_error = release_result.message
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Reservation release outcome is ambiguous: {release_result.message}"
                        )

                    if not release_result.success:
                        op.status = ExternalOperationStatus.FAILED.value
                        op.last_error = release_result.message
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Could not release reservations during cancellation: {release_result.message}"
                        )

                    op.status = ExternalOperationStatus.SUCCEEDED.value
                    op.result_payload = {"state": release_result.state.value}
                    op.updated_at = utc_now()
                    self.db.commit()

                exchange = self._load_exchange(exchange.exchange_id)
                release_status = ReservationState(
                    op.result_payload.get("state", ReservationState.RELEASED.value)
                )
                exchange.reservation_status = release_status.value
                self._transition(exchange, ExchangeStatus.CANCELLED)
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
        """Process a proposal or reservation expiry event triggered by Member 2.

        Validates exchange state, verifies confirmation_deadline has elapsed,
        and ensures Member 2's external reservation release succeeds BEFORE
        marking the local exchange EXPIRED.
        """
        with _get_exchange_lock(exchange_id):
            exchange = self._load_exchange(exchange_id)
            current_status = ExchangeStatus(exchange.exchange_status)

            # Validate state transition BEFORE any external call (rejects handover/completed/cancelled/expired/disputed)
            validate_transition(current_status, ExchangeStatus.EXPIRED)

            deadline = _as_utc(exchange.confirmation_deadline)
            if deadline is not None and utc_now() < deadline:
                raise BusinessRuleError(
                    "Cannot expire exchange before its confirmation_deadline has elapsed."
                )

            had_active_reservation = (
                ReservationState(exchange.reservation_status) == ReservationState.ACTIVE
            )
            if had_active_reservation:
                idempotency_key = f"release_expire:{exchange.exchange_id}"
                op, already_succeeded = self._claim_external_operation(
                    exchange.exchange_id,
                    ExternalOperationType.RELEASE_EXPIRE,
                    idempotency_key,
                )
                if not already_succeeded:
                    try:
                        release_result = self.reservation_port.release_reservations(
                            exchange_id=exchange.exchange_id,
                            reason=f"expired: {reason}",
                            idempotency_key=idempotency_key,
                        )
                    except Exception as exc:
                        op.status = ExternalOperationStatus.AMBIGUOUS.value
                        op.last_error = str(exc)
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Reservation release during expiry failed with uncertain outcome: {exc}"
                        ) from exc

                    if release_result.ambiguous:
                        op.status = ExternalOperationStatus.AMBIGUOUS.value
                        op.last_error = release_result.message
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Reservation release during expiry returned ambiguous outcome: {release_result.message}"
                        )

                    if not release_result.success:
                        op.status = ExternalOperationStatus.FAILED.value
                        op.last_error = release_result.message
                        op.updated_at = utc_now()
                        self.db.commit()
                        raise ExternalServiceError(
                            f"Cannot mark exchange expired because reservation release failed: {release_result.message}"
                        )

                    op.status = ExternalOperationStatus.SUCCEEDED.value
                    op.result_payload = {"state": release_result.state.value}
                    op.updated_at = utc_now()
                    self.db.commit()

                exchange = self._load_exchange(exchange.exchange_id)
                exchange.reservation_status = ReservationState.EXPIRED.value

            self._transition(exchange, ExchangeStatus.EXPIRED)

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
                dedup_key_prefix=f"expired:{exchange.exchange_id}",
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
        """Validate all confirmations, trigger idempotent Member 2 ownership transfer, and complete.

        Uses a per-exchange lock plus durable ``ExchangeExternalOperation`` claim:
        - Concurrent completion requests cannot issue duplicate ownership transfers.
        - Deterministic external failures can be safely retried.
        - Ambiguous/timeout external outcomes halt retries until reconciled with Member 2.
        - If Member 2 succeeded but local DB commit previously failed, retrying recovers
          cleanly from the ``SUCCEEDED`` operation log without re-invoking Member 2.
        """
        with _get_exchange_lock(exchange_id):
            exchange = self._load_exchange(exchange_id)
            self._require_participant(exchange, actor.user_id)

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

            if exchange.partial_handover_detected:
                raise BusinessRuleError(
                    "Cannot complete exchange while an unresolved handover failure exists."
                )

            if not all(
                AcceptanceStatus(p.acceptance_status) == AcceptanceStatus.ACCEPTED
                for p in exchange.participants
            ):
                raise BusinessRuleError("Cannot complete exchange: not all participants accepted.")

            if not all(p.availability_confirmation for p in exchange.participants):
                raise BusinessRuleError(
                    "Cannot complete exchange: not all owners confirmed item availability."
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

            idempotency_key = f"transfer:{exchange.exchange_id}"
            op, already_succeeded = self._claim_external_operation(
                exchange.exchange_id,
                ExternalOperationType.OWNERSHIP_TRANSFER,
                idempotency_key,
            )

            if already_succeeded:
                transferred_ids = op.result_payload.get("transferred_item_ids", [])
            else:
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

                try:
                    transfer_result = self.ownership_port.transfer_ownership(
                        exchange_id=exchange.exchange_id,
                        transfers=transfers,
                        idempotency_key=idempotency_key,
                    )
                except Exception as exc:
                    op.status = ExternalOperationStatus.AMBIGUOUS.value
                    op.last_error = str(exc)
                    op.updated_at = utc_now()
                    record_exchange_event(
                        self.db,
                        exchange_id=exchange.exchange_id,
                        event_type=ExchangeEventType.OWNERSHIP_TRANSFER_FAILED,
                        actor_id=actor.user_id,
                        metadata={"message": str(exc), "ambiguous": True},
                    )
                    self.db.commit()
                    raise OwnershipTransferFailedError(
                        f"Ownership transfer outcome is uncertain ({exc}); reconcile before retrying."
                    ) from exc

                if transfer_result.ambiguous:
                    op.status = ExternalOperationStatus.AMBIGUOUS.value
                    op.last_error = transfer_result.message
                    op.updated_at = utc_now()
                    record_exchange_event(
                        self.db,
                        exchange_id=exchange.exchange_id,
                        event_type=ExchangeEventType.OWNERSHIP_TRANSFER_FAILED,
                        actor_id=actor.user_id,
                        metadata={"message": transfer_result.message, "ambiguous": True},
                    )
                    self.db.commit()
                    raise OwnershipTransferFailedError(
                        f"Ownership transfer returned an ambiguous outcome: {transfer_result.message}"
                    )

                if not transfer_result.success:
                    op.status = ExternalOperationStatus.FAILED.value
                    op.last_error = transfer_result.message
                    op.updated_at = utc_now()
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

                transferred_ids = [str(i) for i in transfer_result.transferred_item_ids]
                op.status = ExternalOperationStatus.SUCCEEDED.value
                op.result_payload = {
                    "transferred_item_ids": transferred_ids,
                    "auto_relisted": False,
                }
                op.updated_at = utc_now()
                self.db.commit()

            exchange = self._load_exchange(exchange.exchange_id)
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
                    "transferred_item_ids": transferred_ids,
                    "auto_relisted": False,
                    "recovered_from_durable_op": already_succeeded,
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

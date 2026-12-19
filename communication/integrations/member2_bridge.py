"""Production bridge adapters wiring Member 2's real backend into Member 4's Protocol ports.

Connects Member 4's decoupled interfaces to Member 2's authoritative implementations
without duplicating or rewriting either member's business logic:
- Supabase JWT Auth & User Sync (`app.core.permissions`, `app.core.security`)
- Item Ownership, Verification & Availability Checks (`app.models.item`, `app.services.reservation_service`)
- Atomic Row-Locked Reservations & Safe Release (`app.services.reservation_service`)
- Atomic Ownership Transfers (`app.services.ownership_service`)
- Admin Account Restrictions & Immutable Audit Logs (`app.models.user`, `app.services.audit_service`)
- Unified Local/Supabase File Storage (`app.services.storage_service`)
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import logging
from uuid import UUID

from fastapi import Depends, FastAPI
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import (
    AcceptanceStatus as M2AcceptanceStatus,
    AccountStatus as M2AccountStatus,
    ExchangeStatus as M2ExchangeStatus,
    ExchangeType as M2ExchangeType,
    ReservationStatus as M2ReservationStatus,
    UserRole as M2UserRole,
)
from app.core.exceptions import SwapCircleError
from app.core.permissions import (
    bearer_scheme as m2_bearer_scheme,
    get_current_user as m2_get_current_user,
    get_or_sync_user,
)
from app.core.security import decode_supabase_jwt
from app.database.connection import SessionLocal as M2SessionLocal, get_db as m2_get_db
from app.models.exchange import (
    ExchangeCycle as M2ExchangeCycle,
    ExchangeParticipant as M2ExchangeParticipant,
    Reservation as M2Reservation,
)
from app.models.item import Item as M2Item
from app.models.user import User as M2User
from app.services import audit_service, ownership_service, reservation_service
from app.services.storage_service import StorageService, storage_service as default_m2_storage
from communication.contracts.mocks import (
    get_account_moderation_port,
    get_item_eligibility_port,
    get_ownership_transfer_port,
    get_reservation_port,
    get_storage_port,
)
from communication.contracts.ports import (
    ItemEligibilityResult,
    ItemOwnershipCheckSpec,
    ItemReservationSpec,
    ItemTransferSpec,
    ModerationResult,
    OwnershipTransferResult,
    ReservationReleaseResult,
    ReservationResult,
    StoredObject,
)
from communication.shared.auth import (
    CurrentUser,
    WsAuthenticator,
    ensure_active_user,
    get_current_user as m4_get_current_user,
    get_optional_active_user as m4_get_optional_active_user,
    get_ws_authenticator as m4_get_ws_authenticator,
)
from communication.shared.enums import MisconductAction, ReservationState, UserRole
from communication.shared.exceptions import ExternalServiceError, UnauthorizedError

logger = logging.getLogger(__name__)


def _map_m2_user_to_current_user(m2_user: M2User) -> CurrentUser:
    role = (
        UserRole.ADMIN
        if m2_user.role == M2UserRole.ADMIN.value
        else UserRole.USER
    )
    return CurrentUser(
        user_id=UUID(m2_user.user_id),
        role=role,
        display_name=m2_user.display_name,
        is_active=(m2_user.account_status == M2AccountStatus.ACTIVE.value),
    )


def member2_current_user_dependency(
    m2_user: M2User = Depends(m2_get_current_user),
) -> CurrentUser:
    """FastAPI dependency converting Member 2's authenticated User into Member 4's CurrentUser."""
    return _map_m2_user_to_current_user(m2_user)


def member2_optional_active_user_dependency(
    credentials: HTTPAuthorizationCredentials | None = Depends(m2_bearer_scheme),
    db: Session = Depends(m2_get_db),
) -> CurrentUser | None:
    """Optional auth dependency using Member 2's Supabase JWT verifier for mixed public/private endpoints."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        return None
    try:
        identity = decode_supabase_jwt(credentials.credentials)
    except SwapCircleError:
        return None
    m2_user = get_or_sync_user(db, identity)
    mapped = _map_m2_user_to_current_user(m2_user)
    if not mapped.is_active:
        return None
    return mapped


def make_member2_ws_authenticator(
    session_factory: Callable[[], Session] = M2SessionLocal,
) -> WsAuthenticator:
    """Create a WebSocket JWT authenticator backed by Member 2's Supabase JWT verifier."""

    def _authenticate(token: str | None) -> CurrentUser:
        if not token:
            raise UnauthorizedError("Missing WebSocket authentication token.")
        cleaned = token.removeprefix("Bearer ").removeprefix("bearer ").strip()
        try:
            identity = decode_supabase_jwt(cleaned)
        except SwapCircleError as exc:
            raise UnauthorizedError(exc.message) from exc

        db = session_factory()
        try:
            m2_user = get_or_sync_user(db, identity)
            return ensure_active_user(_map_m2_user_to_current_user(m2_user))
        finally:
            db.close()

    return _authenticate


class Member2ItemEligibilityAdapter:
    """Validates item ownership, active owner status, verification, availability, and active locks."""

    def __init__(self, session_factory: Callable[[], Session] = M2SessionLocal) -> None:
        self._session_factory = session_factory

    def validate_items_for_proposal(
        self, items: list[ItemOwnershipCheckSpec]
    ) -> ItemEligibilityResult:
        db = self._session_factory()
        try:
            item_ids = [str(spec.item_id) for spec in items]
            val = reservation_service.validate_items_eligibility(db, item_ids)

            # Note: active-reservation conflicts are enforced atomically by
            # Member2ReservationAdapter -> reservation_service.reserve_cycle_items (409 Conflict).
            invalid_ids: set[UUID] = set()
            for raw in (
                val.missing_item_ids
                + val.unavailable_item_ids
                + val.unverified_item_ids
            ):
                invalid_ids.add(UUID(raw))

            db_items = {
                row.item_id: row
                for row in db.query(M2Item).filter(M2Item.item_id.in_(item_ids)).all()
            }
            owner_ids = {str(spec.owner_id) for spec in items}
            db_owners = {
                u.user_id: u
                for u in db.query(M2User).filter(M2User.user_id.in_(owner_ids)).all()
            }

            for spec in items:
                row = db_items.get(str(spec.item_id))
                owner = db_owners.get(str(spec.owner_id))
                if (
                    row is None
                    or row.owner_id != str(spec.owner_id)
                    or owner is None
                    or owner.account_status != M2AccountStatus.ACTIVE.value
                ):
                    invalid_ids.add(spec.item_id)

            if invalid_ids:
                return ItemEligibilityResult(
                    eligible=False,
                    invalid_item_ids=sorted(invalid_ids),
                    message="One or more items are not eligible or do not belong to the specified participants.",
                )
            return ItemEligibilityResult(eligible=True, message="All items verified and eligible.")
        finally:
            db.close()


class Member2ReservationAdapter:
    """Bridges Member 4's ReservationPort to Member 2's atomic row-locked ReservationService."""

    def __init__(self, session_factory: Callable[[], Session] = M2SessionLocal) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _m2_exchange_type(count: int) -> str:
        if count == 2:
            return M2ExchangeType.TWO_PERSON.value
        if count == 3:
            return M2ExchangeType.THREE_PERSON.value
        return M2ExchangeType.MULTI_PERSON.value

    def _ensure_m2_exchange_mirror(
        self,
        db: Session,
        ex_id_str: str,
        items: list[ItemReservationSpec],
        expires_at: datetime | None,
    ) -> None:
        """Ensure Member 2 has a synchronized ExchangeCycle & confirmed ExchangeParticipant rows."""
        m2_ex = (
            db.query(M2ExchangeCycle)
            .filter(M2ExchangeCycle.exchange_id == ex_id_str)
            .first()
        )
        if m2_ex is not None:
            return

        m2_ex = M2ExchangeCycle(
            exchange_id=ex_id_str,
            exchange_type=self._m2_exchange_type(len(items)),
            participant_count=len(items),
            exchange_status=M2ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value,
            confirmation_deadline=expires_at,
        )
        db.add(m2_ex)
        db.flush()

        # Closed placeholder receiver mapping (updated to exact Member 4 receiver edges on ownership transfer)
        n = len(items)
        for idx, spec in enumerate(items):
            next_item = items[(idx + 1) % n].item_id
            db.add(
                M2ExchangeParticipant(
                    exchange_id=ex_id_str,
                    user_id=str(spec.owner_id),
                    offered_item_id=str(spec.item_id),
                    received_item_id=str(next_item),
                    acceptance_status=M2AcceptanceStatus.ACCEPTED.value,
                    availability_confirmation=True,
                )
            )
        try:
            db.commit()
        except IntegrityError:
            # Concurrent thread already inserted the mirror row for this exchange_id
            db.rollback()

    def reserve_items(
        self,
        exchange_id: UUID,
        items: list[ItemReservationSpec],
        expires_at: datetime | None = None,
        idempotency_key: str | None = None,
    ) -> ReservationResult:
        _ = idempotency_key
        ex_id_str = str(exchange_id)
        db = self._session_factory()
        try:
            # Idempotency check: if already reserved active for this exchange, return existing IDs
            existing_active = (
                db.query(M2Reservation)
                .filter(
                    M2Reservation.exchange_id == ex_id_str,
                    M2Reservation.reservation_status == M2ReservationStatus.ACTIVE.value,
                )
                .all()
            )
            if existing_active:
                return ReservationResult(
                    success=True,
                    reservation_ids=[UUID(r.reservation_id) for r in existing_active],
                    state=ReservationState.ACTIVE,
                    message="Reservations already active for this exchange.",
                )

            self._ensure_m2_exchange_mirror(db, ex_id_str, items, expires_at)

            try:
                created = reservation_service.reserve_cycle_items(
                    db,
                    exchange_id=ex_id_str,
                    item_ids=[str(spec.item_id) for spec in items],
                    require_all_confirmed=True,
                )
            except SwapCircleError as exc:
                details = exc.details or {}
                conflict_raw: list[str] = []
                for key in (
                    "conflicting_item_ids",
                    "unavailable_item_ids",
                    "unverified_item_ids",
                    "owner_mismatch_item_ids",
                    "item_ids",
                ):
                    vals = details.get(key)
                    if isinstance(vals, list):
                        conflict_raw.extend(vals)
                conflict_uuids: list[UUID] = []
                for c in dict.fromkeys(conflict_raw):
                    try:
                        conflict_uuids.append(UUID(str(c)))
                    except ValueError:
                        continue
                state = (
                    ReservationState.CONFLICT
                    if exc.code == "RESERVATION_CONFLICT"
                    else ReservationState.NONE
                )
                return ReservationResult(
                    success=False,
                    state=state,
                    conflict_item_ids=conflict_uuids,
                    message=exc.message,
                )
            except Exception as exc:
                db.rollback()
                logger.exception("Unexpected error during Member 2 reservation for %s", ex_id_str)
                return ReservationResult(
                    success=False,
                    state=ReservationState.NONE,
                    ambiguous=True,
                    message=f"Ambiguous Member 2 reservation error: {exc}",
                )

            return ReservationResult(
                success=True,
                reservation_ids=[UUID(r.reservation_id) for r in created],
                state=ReservationState.ACTIVE,
                message="Reservations finalized atomically by Member 2.",
            )
        finally:
            db.close()

    def release_reservations(
        self,
        exchange_id: UUID,
        reason: str,
        idempotency_key: str | None = None,
    ) -> ReservationReleaseResult:
        _ = idempotency_key
        ex_id_str = str(exchange_id)
        is_expiry = reason.strip().lower().startswith("expired")
        db = self._session_factory()
        try:
            m2_ex = (
                db.query(M2ExchangeCycle)
                .filter(M2ExchangeCycle.exchange_id == ex_id_str)
                .first()
            )
            if m2_ex is None:
                return ReservationReleaseResult(
                    success=False,
                    released_count=0,
                    state=ReservationState.NONE,
                    message=f"Exchange '{ex_id_str}' not found in Member 2 database.",
                )

            # Idempotent retry guard: already cancelled or expired with zero active reservations
            active_count = (
                db.query(M2Reservation)
                .filter(
                    M2Reservation.exchange_id == ex_id_str,
                    M2Reservation.reservation_status == M2ReservationStatus.ACTIVE.value,
                )
                .count()
            )
            if active_count == 0 and m2_ex.exchange_status in {
                M2ExchangeStatus.CANCELLED.value,
                M2ExchangeStatus.EXPIRED.value,
            }:
                already_state = (
                    ReservationState.EXPIRED
                    if m2_ex.exchange_status == M2ExchangeStatus.EXPIRED.value
                    else ReservationState.RELEASED
                )
                return ReservationReleaseResult(
                    success=True,
                    released_count=0,
                    state=already_state,
                    message=f"Reservations for '{ex_id_str}' were already {already_state.value.lower()} in Member 2.",
                )

            try:
                released = reservation_service.release_reservations(
                    db,
                    exchange_id=ex_id_str,
                    mark_exchange_cancelled=not is_expiry,
                )
                if is_expiry:
                    for res in released:
                        res.reservation_status = M2ReservationStatus.EXPIRED.value
                    m2_ex = (
                        db.query(M2ExchangeCycle)
                        .filter(M2ExchangeCycle.exchange_id == ex_id_str)
                        .first()
                    )
                    if m2_ex is not None:
                        m2_ex.exchange_status = M2ExchangeStatus.EXPIRED.value
                    db.commit()
            except SwapCircleError as exc:
                return ReservationReleaseResult(
                    success=False,
                    released_count=0,
                    state=ReservationState.ACTIVE,
                    message=exc.message,
                )
            except Exception as exc:
                db.rollback()
                logger.exception("Unexpected error during Member 2 release for %s", ex_id_str)
                return ReservationReleaseResult(
                    success=False,
                    released_count=0,
                    state=ReservationState.ACTIVE,
                    ambiguous=True,
                    message=f"Ambiguous Member 2 release error: {exc}",
                )

            result_state = ReservationState.EXPIRED if is_expiry else ReservationState.RELEASED
            return ReservationReleaseResult(
                success=True,
                released_count=len(released),
                state=result_state,
                message=f"Released {len(released)} reservation(s) in Member 2 ({result_state.value}).",
            )
        finally:
            db.close()

    def get_reservation_state(self, exchange_id: UUID) -> ReservationState:
        db = self._session_factory()
        try:
            rows = (
                db.query(M2Reservation)
                .filter(M2Reservation.exchange_id == str(exchange_id))
                .all()
            )
            if not rows:
                return ReservationState.NONE
            statuses = {r.reservation_status for r in rows}
            if M2ReservationStatus.ACTIVE.value in statuses:
                return ReservationState.ACTIVE
            if M2ReservationStatus.COMPLETED.value in statuses:
                return ReservationState.COMPLETED
            if M2ReservationStatus.EXPIRED.value in statuses:
                return ReservationState.EXPIRED
            return ReservationState.RELEASED
        finally:
            db.close()


class Member2OwnershipTransferAdapter:
    """Bridges Member 4's OwnershipTransferPort to Member 2's atomic OwnershipService."""

    def __init__(self, session_factory: Callable[[], Session] = M2SessionLocal) -> None:
        self._session_factory = session_factory

    def transfer_ownership(
        self,
        exchange_id: UUID,
        transfers: list[ItemTransferSpec],
        idempotency_key: str | None = None,
    ) -> OwnershipTransferResult:
        _ = idempotency_key
        ex_id_str = str(exchange_id)
        db = self._session_factory()
        try:
            m2_ex = (
                db.query(M2ExchangeCycle)
                .filter(M2ExchangeCycle.exchange_id == ex_id_str)
                .first()
            )
            if m2_ex is None:
                return OwnershipTransferResult(
                    success=False,
                    transferred_item_ids=[],
                    auto_relisted=False,
                    message=f"Exchange '{ex_id_str}' was not found in Member 2 database.",
                )

            # Only synchronize confirmed handover/receipt flags when Member 2's exchange
            # is in an eligible pre-completion state; never override CANCELLED/EXPIRED/DISPUTED.
            if m2_ex.exchange_status in {
                M2ExchangeStatus.RESERVED.value,
                M2ExchangeStatus.READY_FOR_HANDOVER.value,
                M2ExchangeStatus.HANDOVER_IN_PROGRESS.value,
            }:
                received_by_user: dict[str, str] = {
                    str(t.to_owner_id): str(t.item_id) for t in transfers
                }
                participants = (
                    db.query(M2ExchangeParticipant)
                    .filter(M2ExchangeParticipant.exchange_id == ex_id_str)
                    .all()
                )
                for p in participants:
                    if p.user_id in received_by_user:
                        p.received_item_id = received_by_user[p.user_id]
                    p.handover_confirmation = True
                    p.receipt_confirmation = True
                m2_ex.exchange_status = M2ExchangeStatus.HANDOVER_IN_PROGRESS.value
                db.commit()

            try:
                m2_result = ownership_service.execute_atomic_ownership_transfer(
                    db, exchange_id=ex_id_str
                )
            except SwapCircleError as exc:
                db.rollback()
                return OwnershipTransferResult(
                    success=False,
                    transferred_item_ids=[],
                    auto_relisted=False,
                    ambiguous=False,
                    message=exc.message,
                )
            except Exception as exc:
                db.rollback()
                logger.exception(
                    "Unexpected error during Member 2 ownership transfer for %s", ex_id_str
                )
                return OwnershipTransferResult(
                    success=False,
                    transferred_item_ids=[],
                    auto_relisted=False,
                    ambiguous=True,
                    message=f"Ambiguous Member 2 ownership transfer error: {exc}",
                )

            return OwnershipTransferResult(
                success=True,
                transferred_item_ids=[t.item_id for t in transfers],
                auto_relisted=False,
                message=(
                    f"Transferred {m2_result.transferred_count} item(s) atomically in Member 2 "
                    f"(already_completed={m2_result.already_completed}; "
                    "received items created as UNAVAILABLE)."
                ),
            )
        finally:
            db.close()


class Member2AccountModerationAdapter:
    """Bridges Member 4's AccountModerationPort to Member 2's User table & AdminAuditLog."""

    def __init__(self, session_factory: Callable[[], Session] = M2SessionLocal) -> None:
        self._session_factory = session_factory

    def apply_account_restriction(
        self,
        user_id: UUID,
        action: MisconductAction,
        reason: str,
        admin_id: UUID,
        misconduct_id: UUID,
    ) -> ModerationResult:
        db = self._session_factory()
        try:
            admin = db.query(M2User).filter(M2User.user_id == str(admin_id)).first()
            if (
                admin is None
                or admin.role != M2UserRole.ADMIN.value
                or admin.account_status != M2AccountStatus.ACTIVE.value
            ):
                return ModerationResult(
                    success=False,
                    user_id=user_id,
                    applied_action=action,
                    audit_reference_id=None,
                    message="Moderation rejected: administrator account is not valid or active in Member 2.",
                )

            user = db.query(M2User).filter(M2User.user_id == str(user_id)).first()
            if user is None:
                return ModerationResult(
                    success=False,
                    user_id=user_id,
                    applied_action=action,
                    audit_reference_id=None,
                    message=f"User '{user_id}' not found in Member 2 database.",
                )

            previous_status = user.account_status
            if action == MisconductAction.TEMPORARY_RESTRICTION:
                user.account_status = M2AccountStatus.SUSPENDED.value
            elif action == MisconductAction.PERMANENT_RESTRICTION:
                user.account_status = M2AccountStatus.DEACTIVATED.value
            elif action == MisconductAction.NONE:
                user.account_status = M2AccountStatus.ACTIVE.value
            # WARNING leaves account_status active while creating an immutable audit log entry

            audit_entry = audit_service.write_audit_log(
                db,
                administrator_id=str(admin_id),
                action_type=f"MISCONDUCT_{action.value}",
                affected_entity_type="user",
                affected_entity_id=str(user_id),
                reason=f"[misconduct:{misconduct_id}] {reason}",
                previous_value={"account_status": previous_status},
                updated_value={"account_status": user.account_status, "action": action.value},
            )
            db.commit()
            db.refresh(audit_entry)
            return ModerationResult(
                success=True,
                user_id=user_id,
                applied_action=action,
                audit_reference_id=UUID(audit_entry.audit_id),
                message=f"Applied {action.value} and recorded AdminAuditLog {audit_entry.audit_id}.",
            )
        except Exception as exc:
            db.rollback()
            return ModerationResult(
                success=False,
                user_id=user_id,
                applied_action=action,
                audit_reference_id=None,
                message=str(exc),
            )
        finally:
            db.close()


class Member2StorageAdapter:
    """Bridges Member 4's StoragePort to Member 2's unified local/Supabase StorageService."""

    def __init__(self, m2_storage: StorageService = default_m2_storage) -> None:
        self._storage = m2_storage

    def upload_file(
        self,
        bucket: str,
        storage_path: str,
        content: bytes,
        content_type: str,
    ) -> StoredObject:
        try:
            self._storage.upload_bytes(
                bucket=bucket,
                object_key=storage_path,
                content=content,
                content_type=content_type,
                is_public=False,
            )
        except SwapCircleError as exc:
            raise ExternalServiceError(exc.message) from exc
        return StoredObject(
            bucket=bucket,
            storage_path=storage_path.lstrip("/"),
            content_type=content_type,
            size_bytes=len(content),
        )

    def generate_signed_url(
        self,
        bucket: str,
        storage_path: str,
        expires_in_seconds: int = 300,
    ) -> str:
        private_ref = f"{bucket}/{storage_path.lstrip('/')}"
        try:
            return self._storage.create_signed_url(
                private_path=private_ref,
                expires_in_seconds=expires_in_seconds,
            )
        except SwapCircleError as exc:
            raise ExternalServiceError(exc.message) from exc


def wire_member2_into_member4(
    app: FastAPI,
    *,
    m2_session_factory: Callable[[], Session] = M2SessionLocal,
    m2_storage: StorageService = default_m2_storage,
) -> None:
    """Override Member 4's auth and external ports with Member 2's live production adapters."""
    ws_auth = make_member2_ws_authenticator(session_factory=m2_session_factory)
    eligibility = Member2ItemEligibilityAdapter(session_factory=m2_session_factory)
    reservation = Member2ReservationAdapter(session_factory=m2_session_factory)
    ownership = Member2OwnershipTransferAdapter(session_factory=m2_session_factory)
    moderation = Member2AccountModerationAdapter(session_factory=m2_session_factory)
    storage = Member2StorageAdapter(m2_storage=m2_storage)

    app.dependency_overrides[m4_get_current_user] = member2_current_user_dependency
    app.dependency_overrides[m4_get_optional_active_user] = (
        member2_optional_active_user_dependency
    )
    app.dependency_overrides[m4_get_ws_authenticator] = lambda: ws_auth
    app.dependency_overrides[get_item_eligibility_port] = lambda: eligibility
    app.dependency_overrides[get_reservation_port] = lambda: reservation
    app.dependency_overrides[get_ownership_transfer_port] = lambda: ownership
    app.dependency_overrides[get_account_moderation_port] = lambda: moderation
    app.dependency_overrides[get_storage_port] = lambda: storage

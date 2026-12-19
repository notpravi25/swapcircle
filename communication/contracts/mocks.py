"""In-memory mock adapters for standalone Member 4 development and pytest testing.

When integrating with Member 2's backend, override the FastAPI dependency
providers (``get_reservation_port``, ``get_ownership_transfer_port``,
``get_account_moderation_port``, ``get_storage_port``) with Member 2's real
implementations.
"""

from dataclasses import dataclass
from datetime import datetime
import threading
from uuid import UUID, uuid4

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
from communication.shared.enums import MisconductAction, ReservationState


@dataclass
class _MockItemRecord:
    owner_id: UUID
    is_available: bool = True
    is_verified: bool = True


class MockItemEligibilityAdapter:
    """Simulates Member 2's item ownership and eligibility verification.

    When an item is registered, ownership, availability, and verification status
    are strictly enforced. When ``strict_registry=True``, unregistered item IDs
    are also rejected.
    """

    def __init__(self, strict_registry: bool = False) -> None:
        self._items: dict[UUID, _MockItemRecord] = {}
        self.strict_registry = strict_registry

    def register_item(
        self,
        item_id: UUID,
        owner_id: UUID,
        *,
        is_available: bool = True,
        is_verified: bool = True,
    ) -> None:
        self._items[item_id] = _MockItemRecord(
            owner_id=owner_id,
            is_available=is_available,
            is_verified=is_verified,
        )

    def validate_items_for_proposal(
        self,
        items: list[ItemOwnershipCheckSpec],
    ) -> ItemEligibilityResult:
        invalid: list[UUID] = []
        for spec in items:
            record = self._items.get(spec.item_id)
            if record is None:
                if self.strict_registry:
                    invalid.append(spec.item_id)
                continue
            if (
                record.owner_id != spec.owner_id
                or not record.is_available
                or not record.is_verified
            ):
                invalid.append(spec.item_id)

        if invalid:
            return ItemEligibilityResult(
                eligible=False,
                invalid_item_ids=invalid,
                # Generic non-leaking message
                message="One or more items are not eligible or do not belong to the specified participants.",
            )
        return ItemEligibilityResult(eligible=True, message="All items verified and eligible.")


class MockReservationAdapter:
    """Thread-safe mock of Member 2's atomic reservation engine with idempotency & failure hooks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_by_item: dict[UUID, tuple[UUID, UUID]] = {}
        self._items_by_exchange: dict[UUID, list[UUID]] = {}
        self._state_by_exchange: dict[UUID, ReservationState] = {}
        self._reserve_idempotency: dict[str, ReservationResult] = {}
        self._release_idempotency: dict[str, ReservationReleaseResult] = {}

        # Fault-injection hooks for tests
        self.fail_next_reserve: bool = False
        self.timeout_next_reserve: bool = False
        self.fail_next_release: bool = False
        self.timeout_next_release: bool = False
        self.reserve_calls: int = 0
        self.release_calls: int = 0

    def reserve_items(
        self,
        exchange_id: UUID,
        items: list[ItemReservationSpec],
        expires_at: datetime | None = None,
        idempotency_key: str | None = None,
    ) -> ReservationResult:
        with self._lock:
            self.reserve_calls += 1
            if idempotency_key and idempotency_key in self._reserve_idempotency:
                return self._reserve_idempotency[idempotency_key]

            if self.timeout_next_reserve:
                self.timeout_next_reserve = False
                raise TimeoutError("Simulated reservation service timeout")

            if self.fail_next_reserve:
                self.fail_next_reserve = False
                return ReservationResult(
                    success=False,
                    state=ReservationState.NONE,
                    message="Simulated external reservation failure.",
                )

            conflicts: list[UUID] = []
            for spec in items:
                existing = self._active_by_item.get(spec.item_id)
                if existing is not None and existing[0] != exchange_id:
                    conflicts.append(spec.item_id)

            if conflicts:
                self._state_by_exchange[exchange_id] = ReservationState.CONFLICT
                return ReservationResult(
                    success=False,
                    state=ReservationState.CONFLICT,
                    conflict_item_ids=conflicts,
                    message="One or more items already have an active reservation.",
                )

            reservation_ids: list[UUID] = []
            item_ids: list[UUID] = []
            for spec in items:
                res_id = uuid4()
                self._active_by_item[spec.item_id] = (exchange_id, res_id)
                reservation_ids.append(res_id)
                item_ids.append(spec.item_id)

            self._items_by_exchange[exchange_id] = item_ids
            self._state_by_exchange[exchange_id] = ReservationState.ACTIVE
            result = ReservationResult(
                success=True,
                reservation_ids=reservation_ids,
                state=ReservationState.ACTIVE,
                message="Reservations finalized.",
            )
            if idempotency_key:
                self._reserve_idempotency[idempotency_key] = result
            return result

    def release_reservations(
        self,
        exchange_id: UUID,
        reason: str,
        idempotency_key: str | None = None,
    ) -> ReservationReleaseResult:
        with self._lock:
            self.release_calls += 1
            if idempotency_key and idempotency_key in self._release_idempotency:
                return self._release_idempotency[idempotency_key]

            if self.timeout_next_release:
                self.timeout_next_release = False
                raise TimeoutError("Simulated reservation release timeout")

            if self.fail_next_release:
                self.fail_next_release = False
                return ReservationReleaseResult(
                    success=False,
                    released_count=0,
                    state=self._state_by_exchange.get(exchange_id, ReservationState.ACTIVE),
                    message="Simulated external reservation release failure.",
                )

            item_ids = self._items_by_exchange.pop(exchange_id, [])
            released = 0
            for item_id in item_ids:
                existing = self._active_by_item.get(item_id)
                if existing and existing[0] == exchange_id:
                    del self._active_by_item[item_id]
                    released += 1
            self._state_by_exchange[exchange_id] = ReservationState.RELEASED
            result = ReservationReleaseResult(
                success=True,
                released_count=released,
                state=ReservationState.RELEASED,
                message=f"Released {released} reservations ({reason}).",
            )
            if idempotency_key:
                self._release_idempotency[idempotency_key] = result
            return result

    def get_reservation_state(self, exchange_id: UUID) -> ReservationState:
        with self._lock:
            return self._state_by_exchange.get(exchange_id, ReservationState.NONE)


class MockOwnershipTransferAdapter:
    """Thread-safe mock of Member 2's atomic ownership-transfer operation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.fail_next: bool = False
        self.timeout_next: bool = False
        self.ambiguous_next: bool = False
        self.failure_reason: str = "Simulated ownership transfer failure"
        self.transfer_history: list[tuple[UUID, list[ItemTransferSpec]]] = []
        self._idempotency_cache: dict[str, OwnershipTransferResult] = {}
        self.call_count: int = 0

    def transfer_ownership(
        self,
        exchange_id: UUID,
        transfers: list[ItemTransferSpec],
        idempotency_key: str | None = None,
    ) -> OwnershipTransferResult:
        with self._lock:
            self.call_count += 1
            if idempotency_key and idempotency_key in self._idempotency_cache:
                return self._idempotency_cache[idempotency_key]

            if self.timeout_next:
                self.timeout_next = False
                raise TimeoutError("Simulated ownership transfer timeout (ambiguous outcome)")

            if self.ambiguous_next:
                self.ambiguous_next = False
                return OwnershipTransferResult(
                    success=False,
                    transferred_item_ids=[],
                    auto_relisted=False,
                    ambiguous=True,
                    message="Ownership transfer outcome is unknown; reconcile before retrying.",
                )

            if self.fail_next:
                self.fail_next = False
                return OwnershipTransferResult(
                    success=False,
                    transferred_item_ids=[],
                    auto_relisted=False,
                    message=self.failure_reason,
                )

            self.transfer_history.append((exchange_id, transfers))
            result = OwnershipTransferResult(
                success=True,
                transferred_item_ids=[t.item_id for t in transfers],
                auto_relisted=False,
                message="Ownership transferred atomically; items remain unlisted until new owners act.",
            )
            if idempotency_key:
                self._idempotency_cache[idempotency_key] = result
            return result


class MockAccountModerationAdapter:
    """Simulates Member 2's admin account restriction service."""

    def __init__(self) -> None:
        self.applied_actions: list[ModerationResult] = []
        self.fail_next: bool = False

    def apply_account_restriction(
        self,
        user_id: UUID,
        action: MisconductAction,
        reason: str,
        admin_id: UUID,
        misconduct_id: UUID,
    ) -> ModerationResult:
        if self.fail_next:
            self.fail_next = False
            return ModerationResult(
                success=False,
                user_id=user_id,
                applied_action=action,
                audit_reference_id=None,
                message="Simulated Member 2 moderation service failure.",
            )
        result = ModerationResult(
            success=True,
            user_id=user_id,
            applied_action=action,
            audit_reference_id=uuid4(),
            message=f"Applied {action.value} for misconduct {misconduct_id}: {reason}",
        )
        self.applied_actions.append(result)
        return result


class MockStorageAdapter:
    """In-memory mock for Supabase Storage (never writes binaries to PostgreSQL)."""

    def __init__(self) -> None:
        self._objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.fail_next_upload: bool = False

    def upload_file(
        self,
        bucket: str,
        storage_path: str,
        content: bytes,
        content_type: str,
    ) -> StoredObject:
        if self.fail_next_upload:
            self.fail_next_upload = False
            raise RuntimeError("Simulated Supabase Storage upload failure")
        self._objects[(bucket, storage_path)] = (content, content_type)
        return StoredObject(
            bucket=bucket,
            storage_path=storage_path,
            content_type=content_type,
            size_bytes=len(content),
        )

    def generate_signed_url(
        self,
        bucket: str,
        storage_path: str,
        expires_in_seconds: int = 300,
    ) -> str:
        return f"https://storage.local/{bucket}/{storage_path}?expires={expires_in_seconds}"

    def get_bytes(self, bucket: str, storage_path: str) -> bytes | None:
        item = self._objects.get((bucket, storage_path))
        return item[0] if item else None


# Singleton dev instances (overridden cleanly in tests and in Member 2 integration)
_default_item_eligibility_adapter = MockItemEligibilityAdapter()
_default_reservation_adapter = MockReservationAdapter()
_default_ownership_adapter = MockOwnershipTransferAdapter()
_default_moderation_adapter = MockAccountModerationAdapter()
_default_storage_adapter = MockStorageAdapter()


def get_item_eligibility_port() -> MockItemEligibilityAdapter:
    return _default_item_eligibility_adapter


def get_reservation_port() -> MockReservationAdapter:
    return _default_reservation_adapter


def get_ownership_transfer_port() -> MockOwnershipTransferAdapter:
    return _default_ownership_adapter


def get_account_moderation_port() -> MockAccountModerationAdapter:
    return _default_moderation_adapter


def get_storage_port() -> MockStorageAdapter:
    return _default_storage_adapter


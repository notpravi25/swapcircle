"""Swappable Protocol contracts defining boundaries with Member 2 and Member 3.

Member 4 NEVER duplicates Member 2's reservation/ownership/moderation logic or
Member 3's NetworkX matching engine. Instead, Member 4 interacts strictly through
these documented interfaces.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from communication.shared.enums import ExchangeType, MisconductAction, ReservationState


# --- Member 3 (Matching Engine) Input Contract ---


class CandidateParticipantInput(BaseModel):
    """Single participant edge mapping supplied by Member 3's matching output."""

    user_id: UUID
    offered_item_id: UUID
    received_item_id: UUID


class CandidateCycleInput(BaseModel):
    """Finalized candidate exchange cycle passed from Member 3 to Member 4."""

    exchange_type: ExchangeType
    participants: list[CandidateParticipantInput] = Field(..., min_length=2)
    confirmation_deadline: datetime | None = None
    compatibility_score: float | None = Field(default=None, ge=0.0, le=100.0)


# --- Member 2 (Item Ownership & Eligibility) Contract ---


class ItemOwnershipCheckSpec(BaseModel):
    owner_id: UUID
    item_id: UUID


class ItemEligibilityResult(BaseModel):
    eligible: bool
    invalid_item_ids: list[UUID] = Field(default_factory=list)
    message: str = ""


class ItemEligibilityPort(Protocol):
    """Contract implemented by Member 2's item/listing service.

    Verifies that each participant owns their offered item and that every item
    is verified and currently available for exchange (without leaking details
    of items belonging to unrelated users).
    """

    def validate_items_for_proposal(
        self,
        items: list[ItemOwnershipCheckSpec],
    ) -> ItemEligibilityResult: ...


# --- Member 2 (Reservation System) Contract ---


class ItemReservationSpec(BaseModel):
    item_id: UUID
    owner_id: UUID


class ReservationResult(BaseModel):
    success: bool
    reservation_ids: list[UUID] = Field(default_factory=list)
    state: ReservationState
    conflict_item_ids: list[UUID] = Field(default_factory=list)
    ambiguous: bool = False
    message: str = ""


class ReservationReleaseResult(BaseModel):
    success: bool
    released_count: int = 0
    state: ReservationState
    ambiguous: bool = False
    message: str = ""


class ReservationPort(Protocol):
    """Contract implemented by Member 2's atomic reservation service."""

    def reserve_items(
        self,
        exchange_id: UUID,
        items: list[ItemReservationSpec],
        expires_at: datetime | None = None,
        idempotency_key: str | None = None,
    ) -> ReservationResult: ...

    def release_reservations(
        self,
        exchange_id: UUID,
        reason: str,
        idempotency_key: str | None = None,
    ) -> ReservationReleaseResult: ...

    def get_reservation_state(self, exchange_id: UUID) -> ReservationState: ...


# --- Member 2 (Ownership Transfer System) Contract ---


class ItemTransferSpec(BaseModel):
    item_id: UUID
    from_owner_id: UUID
    to_owner_id: UUID


class OwnershipTransferResult(BaseModel):
    success: bool
    transferred_item_ids: list[UUID] = Field(default_factory=list)
    auto_relisted: bool = False  # Must remain False per SwapCircle business rules
    ambiguous: bool = False
    message: str = ""


class OwnershipTransferPort(Protocol):
    """Contract implemented by Member 2's atomic ownership-transfer service."""

    def transfer_ownership(
        self,
        exchange_id: UUID,
        transfers: list[ItemTransferSpec],
        idempotency_key: str | None = None,
    ) -> OwnershipTransferResult: ...


# --- Member 2 (Account Restriction / Moderation) Contract ---


class ModerationResult(BaseModel):
    success: bool
    user_id: UUID
    applied_action: MisconductAction
    audit_reference_id: UUID | None = None
    message: str = ""


class AccountModerationPort(Protocol):
    """Contract implemented by Member 2's admin account-restriction service."""

    def apply_account_restriction(
        self,
        user_id: UUID,
        action: MisconductAction,
        reason: str,
        admin_id: UUID,
        misconduct_id: UUID,
    ) -> ModerationResult: ...


# --- Member 2 / Supabase Storage Contract ---


class StoredObject(BaseModel):
    bucket: str
    storage_path: str
    content_type: str
    size_bytes: int


class StoragePort(Protocol):
    """Contract for secure Supabase Storage uploads and signed preview URLs."""

    def upload_file(
        self,
        bucket: str,
        storage_path: str,
        content: bytes,
        content_type: str,
    ) -> StoredObject: ...

    def generate_signed_url(
        self,
        bucket: str,
        storage_path: str,
        expires_in_seconds: int = 300,
    ) -> str: ...


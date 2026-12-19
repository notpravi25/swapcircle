"""Strict exchange lifecycle state machine and transition validator."""

from communication.shared.enums import ExchangeStatus
from communication.shared.exceptions import InvalidStateTransitionError

ALLOWED_TRANSITIONS: dict[ExchangeStatus, set[ExchangeStatus]] = {
    ExchangeStatus.PROPOSED: {
        ExchangeStatus.AWAITING_ACCEPTANCE,
        ExchangeStatus.CANCELLED,
        ExchangeStatus.EXPIRED,
    },
    ExchangeStatus.AWAITING_ACCEPTANCE: {
        ExchangeStatus.AWAITING_OWNER_CONFIRMATION,
        ExchangeStatus.CANCELLED,
        ExchangeStatus.EXPIRED,
    },
    ExchangeStatus.AWAITING_OWNER_CONFIRMATION: {
        ExchangeStatus.RESERVED,
        ExchangeStatus.CANCELLED,
        ExchangeStatus.EXPIRED,
    },
    ExchangeStatus.RESERVED: {
        ExchangeStatus.READY_FOR_HANDOVER,
        ExchangeStatus.CANCELLED,
        ExchangeStatus.EXPIRED,
    },
    ExchangeStatus.READY_FOR_HANDOVER: {
        ExchangeStatus.HANDOVER_IN_PROGRESS,
        ExchangeStatus.CANCELLED,
        ExchangeStatus.EXPIRED,
        ExchangeStatus.DISPUTED,
    },
    ExchangeStatus.HANDOVER_IN_PROGRESS: {
        ExchangeStatus.COMPLETED,
        ExchangeStatus.DISPUTED,
    },
    ExchangeStatus.COMPLETED: set(),
    ExchangeStatus.CANCELLED: set(),
    ExchangeStatus.EXPIRED: set(),
    ExchangeStatus.DISPUTED: set(),
}


def can_transition(current: ExchangeStatus, target: ExchangeStatus) -> bool:
    """Return True if transitioning from ``current`` to ``target`` is permitted."""
    return target in ALLOWED_TRANSITIONS.get(current, set())


def validate_transition(current: ExchangeStatus, target: ExchangeStatus) -> None:
    """Raise InvalidStateTransitionError if transition is not allowed."""
    if not can_transition(current, target):
        raise InvalidStateTransitionError(
            f"Cannot transition exchange from '{current.value}' to '{target.value}'."
        )


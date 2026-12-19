"""Domain models and configuration for SwapCircle's matching engine.

This module is pure Python (standard library only) so the matching engine can be
developed, benchmarked, and unit-tested independently of FastAPI and PostgreSQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ItemCondition(str, Enum):
    """Supported physical item conditions (Section 3.3)."""

    NEW = "new"
    LIKE_NEW = "like_new"
    GOOD = "good"
    FAIR = "fair"
    USABLE_WITH_DEFECTS = "usable_with_defects"

    @property
    def rank(self) -> int:
        """Numeric 1-5 scale matching the UI condition selector."""
        return {
            ItemCondition.NEW: 5,
            ItemCondition.LIKE_NEW: 4,
            ItemCondition.GOOD: 3,
            ItemCondition.FAIR: 2,
            ItemCondition.USABLE_WITH_DEFECTS: 1,
        }[self]


class AvailabilityStatus(str, Enum):
    """Owner-controlled listing availability (Section 8.1)."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    EXCHANGED = "exchanged"


class VerificationStatus(str, Enum):
    """Geotag verification statuses (Section 4.3)."""

    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"
    REQUIRES_MANUAL_REVIEW = "requires_manual_review"


class AccountStatus(str, Enum):
    """User account lifecycle statuses (Sections 3.1 & 17.2)."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"
    RESTRICTED = "restricted"


class PreferenceType(str, Enum):
    """Supported wanted-item preference formats (Section 5)."""

    SPECIFIC_ITEM = "specific_item"
    MULTIPLE_ITEMS = "multiple_items"
    CATEGORY = "category"
    TEXT_DESCRIPTION = "text_description"


class MatchQuality(str, Enum):
    """Granularity of how well a target listing satisfies a wanted preference."""

    EXACT_ITEM = "exact_item"
    EXACT_NAME = "exact_name"
    TEXT_MATCH = "text_match"
    CATEGORY_MATCH = "category_match"

    @property
    def weight(self) -> float:
        return {
            MatchQuality.EXACT_ITEM: 1.0,
            MatchQuality.EXACT_NAME: 0.95,
            MatchQuality.TEXT_MATCH: 0.75,
            MatchQuality.CATEGORY_MATCH: 0.55,
        }[self]


class ExchangeType(str, Enum):
    """Cycle classifications supported by SwapCircle (Section 7)."""

    TWO_WAY = "two_way"
    THREE_WAY = "three_way"
    EXTENDED_CIRCULAR = "extended_circular"

    @classmethod
    def from_length(cls, length: int) -> "ExchangeType":
        if length == 2:
            return cls.TWO_WAY
        if length == 3:
            return cls.THREE_WAY
        return cls.EXTENDED_CIRCULAR


@dataclass(frozen=True)
class Coordinates:
    """Internal private coordinates; NEVER serialize in public API responses."""

    latitude: float
    longitude: float


@dataclass(frozen=True)
class UserProfile:
    """Eligible participant representation inside the matching graph."""

    user_id: str
    display_name: str
    account_status: AccountStatus = AccountStatus.ACTIVE
    verification_status: str = "verified"
    location: Optional[Coordinates] = None
    general_locality: str = "Unknown"
    avg_rating: Optional[float] = None
    review_count: int = 0
    blocked_user_ids: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class WantedPreference:
    """A single wanted-item preference attached to a specific offered listing."""

    wanted_id: str
    item_id: str
    preference_type: PreferenceType
    preferred_item_id: Optional[str] = None
    preferred_item_name: Optional[str] = None
    preferred_category: Optional[str] = None
    description: Optional[str] = None
    min_condition: Optional[ItemCondition] = None
    priority_rank: int = 1


@dataclass(frozen=True)
class ListingItem:
    """An offered item listing and its per-item wanted preferences."""

    item_id: str
    owner_id: str
    item_name: str
    category_id: str
    description: str = ""
    condition: ItemCondition = ItemCondition.GOOD
    defects: Optional[str] = None
    availability_status: AvailabilityStatus = AvailabilityStatus.AVAILABLE
    verification_status: VerificationStatus = VerificationStatus.VERIFIED
    is_reserved: bool = False
    wanted_preferences: tuple[WantedPreference, ...] = ()


@dataclass(frozen=True)
class MatchingConfig:
    """Configurable rules for bounded cycle search and location preferences."""

    max_cycle_length: int = 4
    default_radius_km: float = 20.0
    strict_handover_radius: bool = False
    max_handover_distance_km: float = 20.0
    max_cycles_per_user: int = 25
    max_dfs_expansions: int = 5000

    def __post_init__(self) -> None:
        if self.max_cycle_length < 2:
            raise ValueError("max_cycle_length must be at least 2")
        if self.default_radius_km <= 0:
            raise ValueError("default_radius_km must be positive")
        if self.max_handover_distance_km <= 0:
            raise ValueError("max_handover_distance_km must be positive")


@dataclass(frozen=True)
class MatchEdge:
    """Directed graph edge: `from_user_id` wants `target_item_id` owned by `to_user_id`,
    and is offering `offered_item_id` in return."""

    from_user_id: str
    to_user_id: str
    offered_item_id: str
    target_item_id: str
    wanted_id: str
    match_quality: MatchQuality
    preference_priority: int = 1
    handover_distance_km: Optional[float] = None


@dataclass(frozen=True)
class HandoverHop:
    """Human/UI-friendly item movement leg: `giver` hands `item` to `receiver`."""

    giver_user_id: str
    giver_display_name: str
    receiver_user_id: str
    receiver_display_name: str
    item_id: str
    item_name: str
    item_condition: ItemCondition
    match_quality: MatchQuality
    approximate_distance_km: Optional[float] = None


@dataclass(frozen=True)
class ScoreBreakdown:
    """Explainable sub-scores across all documented ranking factors (Section 7.6)."""

    exact_match_score: float
    category_compatibility_score: float
    condition_score: float
    preference_priority_score: float
    geographical_convenience_score: float
    verification_availability_score: float
    reputation_signal_score: float
    cycle_simplicity_score: float


@dataclass
class CandidateCycle:
    """A deduplicated, item-consistent candidate exchange cycle."""

    cycle_hash: str
    exchange_type: ExchangeType
    participant_count: int
    edges: tuple[MatchEdge, ...]
    hops: tuple[HandoverHop, ...]
    item_ids: frozenset[str]
    participant_ids: tuple[str, ...]
    compatibility_score: float = 0.0
    score_breakdown: Optional[ScoreBreakdown] = None
    reasons: tuple[str, ...] = ()
    max_handover_distance_km: Optional[float] = None
    avg_handover_distance_km: Optional[float] = None
    total_distance_km: Optional[float] = None
    has_item_conflict: bool = False
    conflicting_cycle_hashes: tuple[str, ...] = ()

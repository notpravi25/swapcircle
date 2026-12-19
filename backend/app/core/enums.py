from enum import Enum


class UserRole(str, Enum):
    USER = "user"
    ADMIN = "admin"


class AccountStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class EmailVerificationStatus(str, Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"


class LocationType(str, Enum):
    REGISTERED = "registered"
    SEARCH = "search"
    LISTING = "listing"


class ItemCategory(str, Enum):
    ELECTRONICS = "electronics"
    BOOKS = "books"
    FURNITURE = "furniture"
    CLOTHING_ACCESSORIES = "clothing_accessories"
    SPORTS_EQUIPMENT = "sports_equipment"
    STATIONERY = "stationery"
    HOME_APPLIANCES = "home_appliances"
    MUSICAL_INSTRUMENTS = "musical_instruments"
    OTHER = "other"


class ItemCondition(str, Enum):
    NEW = "new"
    LIKE_NEW = "like_new"
    GOOD = "good"
    FAIR = "fair"
    USABLE_WITH_DEFECTS = "usable_with_defects"


class AvailabilityStatus(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    EXCHANGED = "exchanged"
    REMOVED = "removed"


class VerificationStatus(str, Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"
    REQUIRES_MANUAL_REVIEW = "requires_manual_review"


class ImageType(str, Enum):
    GALLERY = "gallery"
    GEOTAG_VERIFICATION = "geotag_verification"


class PreferenceType(str, Enum):
    SPECIFIC_ITEM = "specific_item"
    MULTIPLE_ITEMS = "multiple_items"
    CATEGORY = "category"
    TEXT = "text"


class ExchangeType(str, Enum):
    TWO_PERSON = "two_person"
    THREE_PERSON = "three_person"
    MULTI_PERSON = "multi_person"


class ExchangeStatus(str, Enum):
    """Canonical 10-state exchange lifecycle (Doc Sec. 10.1)."""

    PROPOSED = "proposed"
    AWAITING_PARTICIPANT_ACCEPTANCE = "awaiting_participant_acceptance"
    AWAITING_OWNER_AVAILABILITY_CONFIRMATION = "awaiting_owner_availability_confirmation"
    RESERVED = "reserved"
    READY_FOR_HANDOVER = "ready_for_handover"
    HANDOVER_IN_PROGRESS = "handover_in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    DISPUTED = "disputed"


class AcceptanceStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ReservationStatus(str, Enum):
    ACTIVE = "active"
    RELEASED = "released"
    EXPIRED = "expired"
    COMPLETED = "completed"


# Statuses where reservations may safely be released or expired (before handover starts).
RELEASABLE_EXCHANGE_STATUSES: frozenset[str] = frozenset(
    {
        ExchangeStatus.PROPOSED.value,
        ExchangeStatus.AWAITING_PARTICIPANT_ACCEPTANCE.value,
        ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value,
        ExchangeStatus.RESERVED.value,
        ExchangeStatus.READY_FOR_HANDOVER.value,
    }
)

# Statuses where an item CANNOT be deleted or manually deactivated by its owner.
ACTIVE_EXCHANGE_BLOCKING_STATUSES: frozenset[str] = frozenset(
    {
        ExchangeStatus.RESERVED.value,
        ExchangeStatus.READY_FOR_HANDOVER.value,
        ExchangeStatus.HANDOVER_IN_PROGRESS.value,
        ExchangeStatus.DISPUTED.value,
    }
)


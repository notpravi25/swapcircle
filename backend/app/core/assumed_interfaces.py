"""Assumed dependency interfaces for Member 2 (Auth/DB) and Member 4 (Notifications).

Because SwapCircle is built by four members in parallel, Member 3 depends on:
- Member 2 for Supabase JWT authentication and PostgreSQL/PostGIS data access.
- Member 4 for delivering wishlist / new-compatible-item notifications.

These Protocols define the exact contracts Member 3 expects, paired with runnable
in-memory implementations seeded with realistic SwapCircle data from the spec so
Member 3's endpoints and tests work end-to-end immediately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Protocol
from uuid import uuid4

from fastapi import Header, HTTPException, status

from app.services import _engine as _  # noqa: F401
from models import (
    AccountStatus,
    AvailabilityStatus,
    CandidateCycle,
    Coordinates,
    ItemCondition,
    ListingItem,
    PreferenceType,
    UserProfile,
    VerificationStatus,
    WantedPreference,
)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Assumed auth context returned by Member 2's JWT validation dependency."""

    user_id: str
    role: str = "user"
    account_status: AccountStatus = AccountStatus.ACTIVE


class MatchingDataRepository(Protocol):
    """Contract between Member 2's database layer and Member 3's services."""

    def get_user(self, user_id: str) -> Optional[UserProfile]: ...
    def list_eligible_users(self) -> list[UserProfile]: ...
    def list_eligible_items(self) -> list[ListingItem]: ...
    def get_item(self, item_id: str) -> Optional[ListingItem]: ...
    def save_search_location(
        self, user_id: str, coords: Coordinates, general_locality: str
    ) -> str: ...
    def get_search_location(self, user_id: str) -> Optional[tuple[Coordinates, str]]: ...
    def save_candidate_cycles(self, cycles: list[CandidateCycle]) -> dict[str, str]: ...
    def get_candidate_cycle_by_match_id(
        self, match_id: str
    ) -> Optional[tuple[str, CandidateCycle]]: ...
    def list_candidate_cycles_for_user(
        self, user_id: str
    ) -> list[tuple[str, CandidateCycle]]: ...
    def dismiss_cycle(self, user_id: str, match_id: str) -> bool: ...
    def is_cycle_dismissed(self, user_id: str, cycle_hash: str) -> bool: ...


class NotificationEmitter(Protocol):
    """Assumed contract with Member 4's notification_service.py (Section 12 & 15)."""

    def emit_new_compatible_item_alert(
        self,
        recipient_user_id: str,
        new_item_id: str,
        new_item_name: str,
        approximate_distance_km: float,
        general_locality: str,
    ) -> str: ...


class InMemoryNotificationEmitter:
    """Default in-memory stub recording emitted notifications for local runs/tests."""

    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    def emit_new_compatible_item_alert(
        self,
        recipient_user_id: str,
        new_item_id: str,
        new_item_name: str,
        approximate_distance_km: float,
        general_locality: str,
    ) -> str:
        notification_id = str(uuid4())
        self.events.append(
            {
                "notification_id": notification_id,
                "user_id": recipient_user_id,
                "notification_type": "new_compatible_item",
                "item_id": new_item_id,
                "content": (
                    f"New compatible item '{new_item_name}' listed in "
                    f"{general_locality} (~{approximate_distance_km} km away)."
                ),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return notification_id


class InMemoryMatchingRepository:
    """Runnable repository pre-seeded with SwapCircle's documented scenarios."""

    def __init__(self) -> None:
        self.users: dict[str, UserProfile] = {}
        self.items: dict[str, ListingItem] = {}
        self.search_locations: dict[str, tuple[Coordinates, str, str]] = {}
        self.matches_by_id: dict[str, CandidateCycle] = {}
        self.match_id_by_hash: dict[str, str] = {}
        self.dismissed: set[tuple[str, str]] = set()
        self._seed_demo_data()

    def _seed_demo_data(self) -> None:
        # Coordinates clustered around Bengaluru localities (internal only!)
        self.users = {
            "user_you": UserProfile(
                user_id="user_you",
                display_name="You",
                location=Coordinates(12.9716, 77.6412),  # Indiranagar
                general_locality="Indiranagar, Bengaluru",
                avg_rating=4.8,
                review_count=5,
            ),
            "user_kabir": UserProfile(
                user_id="user_kabir",
                display_name="Kabir",
                location=Coordinates(12.9352, 77.6245),  # Koramangala (~4.4 km)
                general_locality="Koramangala, Bengaluru",
                avg_rating=4.6,
                review_count=3,
            ),
            "user_meera": UserProfile(
                user_id="user_meera",
                display_name="Meera",
                location=Coordinates(12.9698, 77.7499),  # Whitefield (~11.8 km)
                general_locality="Whitefield, Bengaluru",
                avg_rating=4.9,
                review_count=7,
            ),
            "user_isha": UserProfile(
                user_id="user_isha",
                display_name="Isha",
                location=Coordinates(12.9279, 77.6271),  # Koramangala South (~5.1 km)
                general_locality="Koramangala 4th Block, Bengaluru",
                avg_rating=4.7,
                review_count=2,
            ),
            "user_rohan": UserProfile(
                user_id="user_rohan",
                display_name="Rohan",
                location=Coordinates(13.0358, 77.5970),  # Hebbal (~8.6 km)
                general_locality="Hebbal, Bengaluru",
                avg_rating=None,
                review_count=0,
            ),
            "user_far": UserProfile(
                user_id="user_far",
                display_name="FarUser",
                location=Coordinates(13.2500, 77.7000),  # > 30 km away
                general_locality="Devanahalli",
                avg_rating=4.5,
                review_count=1,
            ),
        }

        self.items = {
            "item_headphones": ListingItem(
                item_id="item_headphones",
                owner_id="user_you",
                item_name="Wireless Headphones",
                category_id="Electronics",
                description="Boxed with original cable",
                condition=ItemCondition.NEW,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w1",
                        item_id="item_headphones",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_atomic_habits",
                        preferred_item_name="Atomic Habits",
                        priority_rank=1,
                    ),
                    WantedPreference(
                        wanted_id="w2",
                        item_id="item_headphones",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_rain_jacket",
                        preferred_item_name="Rain Jacket",
                        priority_rank=2,
                    ),
                ),
            ),
            "item_jacket": ListingItem(
                item_id="item_jacket",
                owner_id="user_you",
                item_name="Denim Jacket",
                category_id="Clothing and accessories",
                description="Size M, light wear",
                condition=ItemCondition.LIKE_NEW,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w_j1",
                        item_id="item_jacket",
                        preference_type=PreferenceType.CATEGORY,
                        preferred_category="Home appliances",
                        preferred_item_name="Desk Lamp",
                        priority_rank=1,
                    ),
                ),
            ),
            "item_steel_bottle": ListingItem(
                item_id="item_steel_bottle",
                owner_id="user_kabir",
                item_name="Steel Bottle",
                category_id="Other permitted categories",
                description="Insulated stainless steel bottle",
                condition=ItemCondition.LIKE_NEW,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w3",
                        item_id="item_steel_bottle",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_headphones",
                        preferred_item_name="Wireless Headphones",
                        priority_rank=1,
                    ),
                ),
            ),
            "item_atomic_habits": ListingItem(
                item_id="item_atomic_habits",
                owner_id="user_meera",
                item_name="Atomic Habits",
                category_id="Books",
                description="Paperback in clean condition",
                condition=ItemCondition.GOOD,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w4",
                        item_id="item_atomic_habits",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_steel_bottle",
                        preferred_item_name="Steel Bottle",
                        priority_rank=1,
                    ),
                ),
            ),
            "item_rain_jacket": ListingItem(
                item_id="item_rain_jacket",
                owner_id="user_isha",
                item_name="Rain Jacket",
                category_id="Clothing and accessories",
                description="Waterproof windbreaker",
                condition=ItemCondition.LIKE_NEW,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w5",
                        item_id="item_rain_jacket",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_atomic_habits",
                        preferred_item_name="Atomic Habits",
                        priority_rank=1,
                    ),
                ),
            ),
            "item_desk_lamp": ListingItem(
                item_id="item_desk_lamp",
                owner_id="user_rohan",
                item_name="Desk Lamp",
                category_id="Home appliances",
                description="LED adjustable study lamp",
                condition=ItemCondition.GOOD,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(
                    WantedPreference(
                        wanted_id="w6",
                        item_id="item_desk_lamp",
                        preference_type=PreferenceType.SPECIFIC_ITEM,
                        preferred_item_id="item_jacket",
                        preferred_item_name="Denim Jacket",
                        priority_rank=1,
                    ),
                ),
            ),
            "item_far_camera": ListingItem(
                item_id="item_far_camera",
                owner_id="user_far",
                item_name="Film Camera",
                category_id="Electronics",
                description="35mm vintage film camera",
                condition=ItemCondition.GOOD,
                availability_status=AvailabilityStatus.AVAILABLE,
                verification_status=VerificationStatus.VERIFIED,
                wanted_preferences=(),
            ),
        }

    def get_user(self, user_id: str) -> Optional[UserProfile]:
        return self.users.get(user_id)

    def list_eligible_users(self) -> list[UserProfile]:
        return [u for u in self.users.values() if u.account_status == AccountStatus.ACTIVE]

    def list_eligible_items(self) -> list[ListingItem]:
        return [
            item
            for item in self.items.values()
            if item.availability_status == AvailabilityStatus.AVAILABLE
            and item.verification_status == VerificationStatus.VERIFIED
            and not item.is_reserved
        ]

    def get_item(self, item_id: str) -> Optional[ListingItem]:
        return self.items.get(item_id)

    def save_search_location(
        self, user_id: str, coords: Coordinates, general_locality: str
    ) -> str:
        loc_id = str(uuid4())
        self.search_locations[user_id] = (coords, general_locality, loc_id)
        return loc_id

    def get_search_location(self, user_id: str) -> Optional[tuple[Coordinates, str]]:
        entry = self.search_locations.get(user_id)
        if entry is not None:
            return entry[0], entry[1]
        user = self.users.get(user_id)
        if user and user.location:
            return user.location, user.general_locality
        return None

    def save_candidate_cycles(self, cycles: list[CandidateCycle]) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for cycle in cycles:
            match_id = self.match_id_by_hash.get(cycle.cycle_hash)
            if match_id is None:
                match_id = str(uuid4())
                self.match_id_by_hash[cycle.cycle_hash] = match_id
            self.matches_by_id[match_id] = cycle
            mapping[cycle.cycle_hash] = match_id
        return mapping

    def get_candidate_cycle_by_match_id(
        self, match_id: str
    ) -> Optional[tuple[str, CandidateCycle]]:
        cycle = self.matches_by_id.get(match_id)
        if cycle is None:
            return None
        return match_id, cycle

    def list_candidate_cycles_for_user(
        self, user_id: str
    ) -> list[tuple[str, CandidateCycle]]:
        results: list[tuple[str, CandidateCycle]] = []
        for match_id, cycle in self.matches_by_id.items():
            if user_id in cycle.participant_ids and not self.is_cycle_dismissed(
                user_id, cycle.cycle_hash
            ):
                results.append((match_id, cycle))
        results.sort(key=lambda item: (-item[1].compatibility_score, item[1].participant_count))
        return results

    def dismiss_cycle(self, user_id: str, match_id: str) -> bool:
        cycle = self.matches_by_id.get(match_id)
        if cycle is None or user_id not in cycle.participant_ids:
            return False
        self.dismissed.add((user_id, cycle.cycle_hash))
        return True

    def is_cycle_dismissed(self, user_id: str, cycle_hash: str) -> bool:
        return (user_id, cycle_hash) in self.dismissed


# Singleton instances used by default FastAPI dependency wiring (overridable in tests/prod)
default_repository = InMemoryMatchingRepository()
default_notification_emitter = InMemoryNotificationEmitter()


def get_repository() -> MatchingDataRepository:
    return default_repository


def get_notification_emitter() -> NotificationEmitter:
    return default_notification_emitter


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    x_demo_user_id: Optional[str] = Header(default=None),
) -> AuthenticatedUser:
    """Assumed Member 2 auth dependency.

    In production, Member 2 replaces this with Supabase JWT verification.
    For local development and integration testing:
    - Accepts `Authorization: Bearer <user_id>` (or any non-empty bearer token mapped to `user_you` unless `X-Demo-User-Id` is given)
    - Rejects missing/empty auth headers with 401 Unauthorized.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token",
        )
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty authentication token",
        )

    user_id = x_demo_user_id or (token if token.startswith("user_") else "user_you")
    user = default_repository.get_user(user_id)
    if user is None:
        return AuthenticatedUser(user_id=user_id, account_status=AccountStatus.ACTIVE)
    if user.account_status != AccountStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is restricted or inactive",
        )
    return AuthenticatedUser(user_id=user.user_id, account_status=user.account_status)

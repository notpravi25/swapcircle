"""Seed local dev database with SwapCircle demo users, items, and 3-person circle."""

from datetime import timedelta
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.enums import (
    AcceptanceStatus,
    AccountStatus,
    AvailabilityStatus,
    EmailVerificationStatus,
    ExchangeStatus,
    ExchangeType,
    ItemCategory,
    ItemCondition,
    LocationType,
    PreferenceType,
    UserRole,
    VerificationStatus,
)
from app.database.base import utc_now
from app.database.connection import SessionLocal
from app.models import (
    ExchangeCycle,
    ExchangeParticipant,
    Item,
    PlatformConfig,
    User,
    UserLocation,
    WantedItem,
)


def seed() -> None:
    db = SessionLocal()
    try:
        if db.query(User).first() is not None:
            print("Database already contains users; skipping seed.")
            return

        # Default platform configs (Doc Sec. 17.6)
        defaults = {
            "default_search_radius_km": {"value": 20},
            "geotag_tolerance_km": {"value": 20.0},
            "max_image_size_mb": {"value": 8},
            "reservation_expiry_hours": {"value": 48},
            "max_cycle_length": {"value": 5},
        }
        for key, val in defaults.items():
            db.add(PlatformConfig(config_key=key, config_value=val))

        # Demo users: Admin + You + Kabir + Meera + Rohan (conflict test)
        admin = User(
            user_id="usr_admin",
            auth_user_id="auth_admin",
            display_name="SwapCircle Admin",
            verification_status=EmailVerificationStatus.VERIFIED.value,
            account_status=AccountStatus.ACTIVE.value,
            role=UserRole.ADMIN.value,
        )
        you = User(
            user_id="usr_you",
            auth_user_id="auth_you",
            display_name="You",
            verification_status=EmailVerificationStatus.VERIFIED.value,
        )
        kabir = User(
            user_id="usr_kabir",
            auth_user_id="auth_kabir",
            display_name="Kabir",
            verification_status=EmailVerificationStatus.VERIFIED.value,
        )
        meera = User(
            user_id="usr_meera",
            auth_user_id="auth_meera",
            display_name="Meera",
            verification_status=EmailVerificationStatus.VERIFIED.value,
        )
        rohan = User(
            user_id="usr_rohan",
            auth_user_id="auth_rohan",
            display_name="Rohan",
            verification_status=EmailVerificationStatus.VERIFIED.value,
        )
        db.add_all([admin, you, kabir, meera, rohan])
        db.flush()

        # Private Visakhapatnam / campus-area sample locations
        locs = [
            UserLocation(location_id="loc_you", user_id="usr_you", latitude=17.7815, longitude=83.3770, locality="Rushikonda", location_type=LocationType.REGISTERED.value),
            UserLocation(location_id="loc_kabir", user_id="usr_kabir", latitude=17.7680, longitude=83.3500, locality="Madhurawada", location_type=LocationType.REGISTERED.value),
            UserLocation(location_id="loc_meera", user_id="usr_meera", latitude=17.7420, longitude=83.3320, locality="MVP Colony", location_type=LocationType.REGISTERED.value),
            UserLocation(location_id="loc_rohan", user_id="usr_rohan", latitude=17.7550, longitude=83.3400, locality="Lawson's Bay", location_type=LocationType.REGISTERED.value),
        ]
        db.add_all(locs)
        db.flush()

        you.registered_location_id = "loc_you"
        kabir.registered_location_id = "loc_kabir"
        meera.registered_location_id = "loc_meera"
        rohan.registered_location_id = "loc_rohan"

        # Three-way circle items matching the UI mockup:
        # You (Headphones) -> Kabir (Steel Bottle) -> Meera (Atomic Habits) -> You
        headphones = Item(
            item_id="item_headphones",
            owner_id="usr_you",
            item_name="Wireless Headphones",
            category_id=ItemCategory.ELECTRONICS.value,
            description="Boxed wireless headphones with original charging cable.",
            condition=ItemCondition.LIKE_NEW.value,
            availability_status=AvailabilityStatus.AVAILABLE.value,
            verification_status=VerificationStatus.VERIFIED.value,
            declared_location_id="loc_you",
        )
        bottle = Item(
            item_id="item_bottle",
            owner_id="usr_kabir",
            item_name="Steel Bottle",
            category_id=ItemCategory.OTHER.value,
            description="Insulated stainless steel bottle, lightly used.",
            condition=ItemCondition.GOOD.value,
            availability_status=AvailabilityStatus.AVAILABLE.value,
            verification_status=VerificationStatus.VERIFIED.value,
            declared_location_id="loc_kabir",
        )
        book = Item(
            item_id="item_book",
            owner_id="usr_meera",
            item_name="Atomic Habits",
            category_id=ItemCategory.BOOKS.value,
            description="Paperback copy with light pencil notes in chapter 1.",
            condition=ItemCondition.FAIR.value,
            defects="Light pencil annotations on a few early pages.",
            availability_status=AvailabilityStatus.AVAILABLE.value,
            verification_status=VerificationStatus.VERIFIED.value,
            declared_location_id="loc_meera",
        )
        lamp = Item(
            item_id="item_lamp",
            owner_id="usr_rohan",
            item_name="Desk Lamp",
            category_id=ItemCategory.HOME_APPLIANCES.value,
            description="Adjustable study desk lamp.",
            condition=ItemCondition.GOOD.value,
            availability_status=AvailabilityStatus.AVAILABLE.value,
            verification_status=VerificationStatus.VERIFIED.value,
            declared_location_id="loc_rohan",
        )
        db.add_all([headphones, bottle, book, lamp])
        db.flush()

        # Wanted-item preferences closing the 3-person loop
        db.add_all(
            [
                WantedItem(item_id="item_headphones", preferred_item_name="Atomic Habits", preferred_category=ItemCategory.BOOKS.value, preference_type=PreferenceType.SPECIFIC_ITEM.value, target_item_id="item_book"),
                WantedItem(item_id="item_bottle", preferred_item_name="Wireless Headphones", preferred_category=ItemCategory.ELECTRONICS.value, preference_type=PreferenceType.SPECIFIC_ITEM.value, target_item_id="item_headphones"),
                WantedItem(item_id="item_book", preferred_item_name="Steel Bottle", preferred_category=ItemCategory.OTHER.value, preference_type=PreferenceType.SPECIFIC_ITEM.value, target_item_id="item_bottle"),
                WantedItem(item_id="item_lamp", preferred_item_name="Steel Bottle", preferred_category=ItemCategory.OTHER.value, preference_type=PreferenceType.SPECIFIC_ITEM.value, target_item_id="item_bottle"),
            ]
        )

        # Sample proposed 3-person exchange (all accepted & confirmed, ready for atomic reservation!)
        circle = ExchangeCycle(
            exchange_id="ex_1042",
            exchange_type=ExchangeType.THREE_PERSON.value,
            participant_count=3,
            exchange_status=ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value,
            confirmation_deadline=utc_now() + timedelta(hours=48),
        )
        db.add(circle)
        db.flush()

        db.add_all(
            [
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_you", offered_item_id="item_headphones", received_item_id="item_book", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_kabir", offered_item_id="item_bottle", received_item_id="item_headphones", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_meera", offered_item_id="item_book", received_item_id="item_bottle", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
            ]
        )

        # Competing 2-person proposal sharing Kabir's Steel Bottle (demonstrates reservation conflict!)
        competing = ExchangeCycle(
            exchange_id="ex_1043",
            exchange_type=ExchangeType.TWO_PERSON.value,
            participant_count=2,
            exchange_status=ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value,
            confirmation_deadline=utc_now() + timedelta(hours=48),
        )
        db.add(competing)
        db.flush()
        db.add_all(
            [
                ExchangeParticipant(exchange_id="ex_1043", user_id="usr_kabir", offered_item_id="item_bottle", received_item_id="item_lamp", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1043", user_id="usr_rohan", offered_item_id="item_lamp", received_item_id="item_bottle", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
            ]
        )

        db.commit()
        print("Seeded SwapCircle dev data successfully (ex_1042 & competing ex_1043).")
    finally:
        db.close()


if __name__ == "__main__":
    seed()


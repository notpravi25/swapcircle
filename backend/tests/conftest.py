import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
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
    UserRole,
    VerificationStatus,
)
from app.database.base import Base
from app.database.connection import get_db
from app.main import app
from app.models import (
    ExchangeCycle,
    ExchangeParticipant,
    Item,
    User,
    UserLocation,
)

TEST_JWT_SECRET = "test-only-jwt-secret-key-at-least-32-bytes"
TEST_CRON_SECRET = "test-cron-secret"


def make_jwt(
    sub: str,
    *,
    email: str | None = None,
    email_verified: bool = True,
    expired: bool = False,
    secret: str = TEST_JWT_SECRET,
) -> str:
    now = datetime.now(timezone.utc)
    exp = now - timedelta(minutes=5) if expired else now + timedelta(hours=1)
    payload: dict[str, object] = {
        "sub": sub,
        "aud": "authenticated",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "email": email or f"{sub}@example.com",
        "user_metadata": {"display_name": sub, "email_verified": email_verified},
    }
    if email_verified:
        payload["email_confirmed_at"] = now.isoformat()
    header_b64 = base64.urlsafe_b64encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig_b64 = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    ).rstrip(b"=").decode("ascii")
    return f"{header_b64}.{payload_b64}.{sig_b64}"


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_swapcircle.db"
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("CRON_JOB_SECRET", TEST_CRON_SECRET)
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    get_settings.cache_clear()

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Ensure global storage_service picks up refreshed settings
    from app.services import storage_service as storage_mod
    storage_mod.storage_service.settings = get_settings()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal

    app.dependency_overrides.clear()
    engine.dispose()
    get_settings.cache_clear()


@pytest.fixture()
def seed_circle(test_env) -> Callable[[], dict[str, str]]:
    _client, SessionLocal = test_env

    def _seed() -> dict[str, str]:
        db: Session = SessionLocal()
        try:
            admin = User(user_id="usr_admin", auth_user_id="auth_admin", display_name="Admin", role=UserRole.ADMIN.value, verification_status=EmailVerificationStatus.VERIFIED.value, account_status=AccountStatus.ACTIVE.value)
            you = User(user_id="usr_you", auth_user_id="auth_you", display_name="You", verification_status=EmailVerificationStatus.VERIFIED.value)
            kabir = User(user_id="usr_kabir", auth_user_id="auth_kabir", display_name="Kabir", verification_status=EmailVerificationStatus.VERIFIED.value)
            meera = User(user_id="usr_meera", auth_user_id="auth_meera", display_name="Meera", verification_status=EmailVerificationStatus.VERIFIED.value)
            rohan = User(user_id="usr_rohan", auth_user_id="auth_rohan", display_name="Rohan", verification_status=EmailVerificationStatus.VERIFIED.value)
            db.add_all([admin, you, kabir, meera, rohan])
            db.flush()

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

            db.add_all([
                Item(item_id="item_headphones", owner_id="usr_you", item_name="Wireless Headphones", category_id=ItemCategory.ELECTRONICS.value, description="Great sound", condition=ItemCondition.LIKE_NEW.value, availability_status=AvailabilityStatus.AVAILABLE.value, verification_status=VerificationStatus.VERIFIED.value, declared_location_id="loc_you"),
                Item(item_id="item_bottle", owner_id="usr_kabir", item_name="Steel Bottle", category_id=ItemCategory.OTHER.value, description="Insulated bottle", condition=ItemCondition.GOOD.value, availability_status=AvailabilityStatus.AVAILABLE.value, verification_status=VerificationStatus.VERIFIED.value, declared_location_id="loc_kabir"),
                Item(item_id="item_book", owner_id="usr_meera", item_name="Atomic Habits", category_id=ItemCategory.BOOKS.value, description="Clean paperback", condition=ItemCondition.FAIR.value, availability_status=AvailabilityStatus.AVAILABLE.value, verification_status=VerificationStatus.VERIFIED.value, declared_location_id="loc_meera"),
                Item(item_id="item_lamp", owner_id="usr_rohan", item_name="Desk Lamp", category_id=ItemCategory.HOME_APPLIANCES.value, description="Study lamp", condition=ItemCondition.GOOD.value, availability_status=AvailabilityStatus.AVAILABLE.value, verification_status=VerificationStatus.VERIFIED.value, declared_location_id="loc_rohan"),
            ])
            db.flush()

            # 3-person cycle: You -> Kabir -> Meera -> You
            db.add(ExchangeCycle(exchange_id="ex_1042", exchange_type=ExchangeType.THREE_PERSON.value, participant_count=3, exchange_status=ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value))
            db.add_all([
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_you", offered_item_id="item_headphones", received_item_id="item_book", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_kabir", offered_item_id="item_bottle", received_item_id="item_headphones", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1042", user_id="usr_meera", offered_item_id="item_book", received_item_id="item_bottle", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
            ])

            # Competing 2-person cycle sharing Kabir's Steel Bottle
            db.add(ExchangeCycle(exchange_id="ex_1043", exchange_type=ExchangeType.TWO_PERSON.value, participant_count=2, exchange_status=ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value))
            db.add_all([
                ExchangeParticipant(exchange_id="ex_1043", user_id="usr_kabir", offered_item_id="item_bottle", received_item_id="item_lamp", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
                ExchangeParticipant(exchange_id="ex_1043", user_id="usr_rohan", offered_item_id="item_lamp", received_item_id="item_bottle", acceptance_status=AcceptanceStatus.ACCEPTED.value, availability_confirmation=True),
            ])

            db.commit()
            return {"admin": "auth_admin", "you": "auth_you", "kabir": "auth_kabir", "meera": "auth_meera", "rohan": "auth_rohan"}
        finally:
            db.close()

    return _seed


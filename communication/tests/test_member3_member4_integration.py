"""End-to-end integration tests bridging Member 3 (Matching) and Member 4 (Lifecycle/Chat/Notifications)."""

from __future__ import annotations

import sys
from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

# Make `backend/app` importable the same way Member 3 runs `uvicorn app.main:app --app-dir backend`
BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.assumed_interfaces import (
    InMemoryMatchingRepository,
    get_notification_emitter,
    get_repository,
)
from app.core.rate_limit import rate_limiter as m2_rate_limiter
from app.main import app as unified_app
from app.services import _engine as _  # noqa: F401
from models import (
    AvailabilityStatus,
    ItemCondition,
    ListingItem,
    PreferenceType,
    VerificationStatus,
    WantedPreference,
)

from communication.contracts.mocks import (
    MockAccountModerationAdapter,
    MockItemEligibilityAdapter,
    MockOwnershipTransferAdapter,
    MockReservationAdapter,
    MockStorageAdapter,
    get_account_moderation_port,
    get_item_eligibility_port,
    get_ownership_transfer_port,
    get_reservation_port,
    get_storage_port,
)
from communication.integrations.member3_bridge import (
    Member4NotificationEmitter,
    normalize_entity_uuid,
)
from communication.shared.auth import (
    get_current_user as m4_get_current_user,
    get_optional_active_user as m4_get_optional_active_user,
    get_ws_authenticator as m4_get_ws_authenticator,
)
from communication.shared.database import get_db
from communication.shared.enums import ExchangeStatus, ExchangeType
from communication.tests.conftest import auth_headers


@pytest.fixture()
def unified_client(
    enable_test_dev_auth: None,
    db_session_factory,
) -> Generator[tuple[TestClient, InMemoryMatchingRepository, MockItemEligibilityAdapter], None, None]:
    """Mount Member 3 + Member 4 together on the real unified `backend/app/main.py` app."""
    repo = InMemoryMatchingRepository()
    eligibility = MockItemEligibilityAdapter()
    # Register every seeded Member 3 item into Member 2's eligibility mock using normalized UUIDs
    for item in repo.items.values():
        eligibility.register_item(
            normalize_entity_uuid(item.item_id),
            normalize_entity_uuid(item.owner_id),
            is_available=(item.availability_status == AvailabilityStatus.AVAILABLE),
            is_verified=(item.verification_status == VerificationStatus.VERIFIED),
        )

    reservation = MockReservationAdapter()
    ownership = MockOwnershipTransferAdapter()
    moderation = MockAccountModerationAdapter()
    storage = MockStorageAdapter()
    m4_notifier = Member4NotificationEmitter(session_factory=db_session_factory)

    def _override_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    saved_overrides = dict(unified_app.dependency_overrides)
    # Isolate Member 3 <-> Member 4 bridge tests using explicit test dev-header auth
    unified_app.dependency_overrides.pop(m4_get_current_user, None)
    unified_app.dependency_overrides.pop(m4_get_optional_active_user, None)
    unified_app.dependency_overrides.pop(m4_get_ws_authenticator, None)
    unified_app.dependency_overrides[get_repository] = lambda: repo
    unified_app.dependency_overrides[get_notification_emitter] = lambda: m4_notifier
    unified_app.dependency_overrides[get_db] = _override_db
    unified_app.dependency_overrides[get_item_eligibility_port] = lambda: eligibility
    unified_app.dependency_overrides[get_reservation_port] = lambda: reservation
    unified_app.dependency_overrides[get_ownership_transfer_port] = lambda: ownership
    unified_app.dependency_overrides[get_account_moderation_port] = lambda: moderation
    unified_app.dependency_overrides[get_storage_port] = lambda: storage

    m2_rate_limiter.reset()
    try:
        with TestClient(unified_app) as client:
            yield client, repo, eligibility
    finally:
        m2_rate_limiter.reset()
        unified_app.dependency_overrides.clear()
        unified_app.dependency_overrides.update(saved_overrides)


def test_member3_three_way_match_to_member4_full_completed_exchange(
    unified_client: tuple[TestClient, InMemoryMatchingRepository, MockItemEligibilityAdapter],
) -> None:
    """Real NetworkX 3-way match from Member 3 flows straight through Member 4 to completion."""
    client, _repo, _elig = unified_client

    # 1. Member 3 generates candidate cycles via NetworkX
    m3_headers = {"Authorization": "Bearer user_you"}
    gen = client.post("/api/v1/matching/generate", headers=m3_headers)
    assert gen.status_code == 200
    three_way = next(c for c in gen.json()["cycles"] if c["exchange_type"] == "three_way")

    # 2. Member 3 validates match eligibility before proposal/reservation
    val = client.post(
        "/api/v1/matching/validate",
        json={"match_id": three_way["match_id"]},
        headers=m3_headers,
    )
    assert val.status_code == 200
    assert val.json()["is_valid"] is True

    # 3. Hand Member 3's exact CandidateCycleOut JSON directly to Member 4's bridge endpoint
    you_uuid = normalize_entity_uuid("user_you")
    prop_resp = client.post(
        "/api/v1/exchanges/proposals/from-match",
        json=three_way,
        headers=auth_headers(you_uuid),
    )
    assert prop_resp.status_code == 201, prop_resp.text
    exchange = prop_resp.json()
    ex_id = exchange["exchange_id"]
    assert exchange["exchange_type"] == ExchangeType.THREE_PERSON.value
    assert exchange["participant_count"] == 3
    assert exchange["exchange_status"] == ExchangeStatus.AWAITING_ACCEPTANCE.value

    participant_uuids = [p["user_id"] for p in exchange["participants"]]
    assert str(you_uuid) in participant_uuids

    # 4. Run full 3-person lifecycle: accept -> confirm availability -> reserve -> group chat -> handover -> complete
    for uid_str in participant_uuids:
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/accept",
            headers=auth_headers(normalize_entity_uuid(uid_str)),
        )
        assert r.status_code == 200
    for uid_str in participant_uuids:
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(normalize_entity_uuid(uid_str)),
        )
        assert r.status_code == 200

    # Group chat opens automatically for 3 participants
    conv = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(you_uuid),
    )
    assert conv.status_code == 201
    assert conv.json()["conversation_type"] == "GROUP"

    # Handover, receipt & completion
    assert client.post(f"/api/v1/exchanges/{ex_id}/initiate-handover", headers=auth_headers(you_uuid)).status_code == 200
    for uid_str in participant_uuids:
        hdrs = auth_headers(normalize_entity_uuid(uid_str))
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=hdrs).status_code == 200
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=hdrs).status_code == 200
    done = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(you_uuid))
    assert done.status_code == 200
    assert done.json()["exchange_status"] == ExchangeStatus.COMPLETED.value

    # Community impact reflects the completed 3-person circular exchange
    impact = client.get("/api/v1/history/impact/community").json()
    assert impact["total_completed_exchanges"] == 1
    assert impact["total_circular_exchanges"] == 1
    assert impact["total_reused_items"] == 3


def test_member3_wishlist_alert_persists_into_member4_notifications(
    unified_client: tuple[TestClient, InMemoryMatchingRepository, MockItemEligibilityAdapter],
) -> None:
    """Member 3 wishlist alert emits directly into Member 4's persistent notifications table."""
    client, repo, _elig = unified_client

    repo.items["item_bridge_lamp"] = ListingItem(
        item_id="item_bridge_lamp",
        owner_id="user_rohan",
        item_name="Study Desk Lamp",
        category_id="Home appliances",
        condition=ItemCondition.NEW,
        availability_status=AvailabilityStatus.AVAILABLE,
        verification_status=VerificationStatus.VERIFIED,
        wanted_preferences=(
            WantedPreference(
                wanted_id="w_bridge",
                item_id="item_bridge_lamp",
                preference_type=PreferenceType.SPECIFIC_ITEM,
                preferred_item_name="Denim Jacket",
            ),
        ),
    )

    alert_resp = client.post(
        "/api/v1/matching/alerts/check-listing/item_bridge_lamp",
        headers={"Authorization": "Bearer user_you"},
    )
    assert alert_resp.status_code == 200
    assert "user_you" in alert_resp.json()["notified_user_ids"]

    # Retrieve the persisted alert from Member 4's /api/v1/notifications endpoint!
    you_uuid = normalize_entity_uuid("user_you")
    notifs = client.get("/api/v1/notifications", headers=auth_headers(you_uuid)).json()
    assert notifs["total"] == 1
    assert notifs["unread_count"] == 1
    assert notifs["items"][0]["event_type"] == "NEW_MATCH"
    assert "Study Desk Lamp" in notifs["items"][0]["content"]


def test_member3_bridge_still_rejects_disconnected_subcycles(
    unified_client: tuple[TestClient, InMemoryMatchingRepository, MockItemEligibilityAdapter],
) -> None:
    """Even through /proposals/from-match, disconnected 2+2 hops are rejected by Member 4."""
    client, _repo, _elig = unified_client
    u_a, u_b, u_c, u_d = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    i_a, i_b, i_c, i_d = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())

    bad_match = {
        "exchange_type": "extended_circular",
        "hops": [
            {"giver_user_id": u_a, "receiver_user_id": u_b, "item_id": i_a},
            {"giver_user_id": u_b, "receiver_user_id": u_a, "item_id": i_b},
            {"giver_user_id": u_c, "receiver_user_id": u_d, "item_id": i_c},
            {"giver_user_id": u_d, "receiver_user_id": u_c, "item_id": i_d},
        ],
    }
    resp = client.post(
        "/api/v1/exchanges/proposals/from-match",
        json=bad_match,
        headers=auth_headers(normalize_entity_uuid(u_a)),
    )
    assert resp.status_code == 400
    assert "disconnected" in resp.json()["detail"].lower()


def test_unified_app_health_and_openapi_routes_mount_cleanly(
    unified_client: tuple[TestClient, InMemoryMatchingRepository, MockItemEligibilityAdapter],
) -> None:
    """Verify the unified backend/app/main.py serves both Member 3 and Member 4 routes cleanly."""
    client, _repo, _elig = unified_client
    health = client.get("/health")
    assert health.status_code == 200
    assert "member3-matching-and-location" in health.json()["modules"]
    assert "member4-communication-and-lifecycle" in health.json()["modules"]

    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/matching/generate" in paths
    assert "/api/v1/locations/discover" in paths
    assert "/api/v1/exchanges/proposals/from-match" in paths
    assert "/api/v1/chat/conversations" in paths
    assert "/api/v1/notifications" in paths
    assert "/api/v1/reviews" in paths
    assert "/api/v1/disputes" in paths
    assert "/api/v1/history/impact/community" in paths


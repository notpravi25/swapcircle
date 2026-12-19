"""FastAPI integration tests for Member 3's Location & Matching endpoints."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = str(Path(__file__).resolve().parents[1])
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.assumed_interfaces import (
    InMemoryMatchingRepository,
    InMemoryNotificationEmitter,
    get_notification_emitter,
    get_repository,
)
from app.main import app
from app.services import _engine as _  # noqa: F401
from models import (
    AvailabilityStatus,
    ItemCondition,
    ListingItem,
    PreferenceType,
    VerificationStatus,
    WantedPreference,
)


def _assert_no_raw_coordinates(obj: object) -> None:
    """Recursively verify raw GPS coordinates never leak in JSON responses."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k.lower() not in {"latitude", "longitude", "lat", "lon", "lng"}, (
                f"Sensitive coordinate key '{k}' leaked in response!"
            )
            _assert_no_raw_coordinates(v)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_raw_coordinates(item)


def _make_client() -> tuple[TestClient, InMemoryMatchingRepository, InMemoryNotificationEmitter]:
    repo = InMemoryMatchingRepository()
    notifier = InMemoryNotificationEmitter()
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_notification_emitter] = lambda: notifier
    return TestClient(app), repo, notifier


def test_auth_required_on_protected_endpoints() -> None:
    client, _, _ = _make_client()
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/locations/discover").status_code == 401
    assert client.get("/api/v1/matching/cycles").status_code == 401


def test_location_discovery_radius_filters_and_privacy() -> None:
    client, _, _ = _make_client()
    headers = {"Authorization": "Bearer user_you"}

    # Manual locality lookup
    lookup = client.get("/api/v1/locations/lookup", params={"q": "Indiranagar"}, headers=headers)
    assert lookup.status_code == 200
    assert lookup.json()["resolved_locality"] == "Indiranagar, Bengaluru"
    _assert_no_raw_coordinates(lookup.json())

    # Set GPS search location
    set_loc = client.post(
        "/api/v1/locations/search-context",
        json={"mode": "gps", "latitude": 12.9716, "longitude": 77.6412},
        headers=headers,
    )
    assert set_loc.status_code == 200
    _assert_no_raw_coordinates(set_loc.json())

    # Invalid coordinates rejected
    bad_loc = client.post(
        "/api/v1/locations/search-context",
        json={"mode": "gps", "latitude": 120.0, "longitude": 77.6},
        headers=headers,
    )
    assert bad_loc.status_code == 422

    # Default 20 km discovery excludes >30 km user_far & excludes user_you's own items
    disc20 = client.get("/api/v1/locations/discover", headers=headers)
    assert disc20.status_code == 200
    data20 = disc20.json()
    _assert_no_raw_coordinates(data20)
    names20 = {item["item_name"] for item in data20["items"]}
    assert "Steel Bottle" in names20
    assert "Atomic Habits" in names20
    assert "Film Camera" not in names20
    assert "Wireless Headphones" not in names20

    # Shrink radius to 5 km -> Whitefield (Atomic Habits, ~11.8 km) is excluded
    disc5 = client.get("/api/v1/locations/discover", params={"radius_km": 5}, headers=headers)
    assert disc5.status_code == 200
    names5 = {item["item_name"] for item in disc5.json()["items"]}
    assert "Steel Bottle" in names5
    assert "Atomic Habits" not in names5


def test_matching_lifecycle_dismiss_and_revalidation() -> None:
    client, repo, _ = _make_client()
    headers = {"Authorization": "Bearer user_you"}

    gen = client.post("/api/v1/matching/generate", headers=headers)
    assert gen.status_code == 200
    body = gen.json()
    _assert_no_raw_coordinates(body)
    assert body["total"] >= 3  # 2-way (Jacket<->Lamp), 3-way (You-Kabir-Meera), 4-way (You-Isha-Meera-Kabir)

    exchange_types = {c["exchange_type"] for c in body["cycles"]}
    assert "three_way" in exchange_types
    assert "extended_circular" in exchange_types

    three_way = next(c for c in body["cycles"] if c["exchange_type"] == "three_way")
    match_id = three_way["match_id"]

    # Detail retrieval & unauthorized user check
    detail = client.get(f"/api/v1/matching/cycles/{match_id}", headers=headers)
    assert detail.status_code == 200
    _assert_no_raw_coordinates(detail.json())

    other_detail = client.get(
        f"/api/v1/matching/cycles/{match_id}",
        headers={"Authorization": "Bearer user_rohan"},
    )
    assert other_detail.status_code == 403

    # Pre-reservation validation passes initially
    val_ok = client.post(
        "/api/v1/matching/validate",
        json={"match_id": match_id},
        headers=headers,
    )
    assert val_ok.status_code == 200
    assert val_ok.json()["is_valid"] is True

    # Simulate Member 2 reserving Kabir's Steel Bottle in another exchange
    old_bottle = repo.items["item_steel_bottle"]
    repo.items["item_steel_bottle"] = ListingItem(
        item_id=old_bottle.item_id,
        owner_id=old_bottle.owner_id,
        item_name=old_bottle.item_name,
        category_id=old_bottle.category_id,
        description=old_bottle.description,
        condition=old_bottle.condition,
        availability_status=AvailabilityStatus.AVAILABLE,
        verification_status=VerificationStatus.VERIFIED,
        is_reserved=True,
        wanted_preferences=old_bottle.wanted_preferences,
    )
    val_fail = client.post(
        "/api/v1/matching/validate",
        json={"match_id": match_id},
        headers=headers,
    )
    assert val_fail.status_code == 200
    assert val_fail.json()["is_valid"] is False
    assert any("Steel Bottle" in r for r in val_fail.json()["invalid_reasons"])

    # Dismiss suggestion hides it from user_you's cycles
    dismiss = client.post(f"/api/v1/matching/cycles/{match_id}/dismiss", headers=headers)
    assert dismiss.status_code == 200
    after_dismiss = client.get("/api/v1/matching/cycles", headers=headers)
    remaining_ids = {c["match_id"] for c in after_dismiss.json()["cycles"]}
    assert match_id not in remaining_ids


def test_wishlist_new_listing_alerts() -> None:
    client, repo, notifier = _make_client()
    headers = {"Authorization": "Bearer user_you"}

    # User You's Jacket wants Category "Home appliances" ("Desk Lamp").
    # Rohan lists a new verified Desk Lamp nearby (~8.6 km away).
    repo.items["item_new_lamp"] = ListingItem(
        item_id="item_new_lamp",
        owner_id="user_rohan",
        item_name="Study Desk Lamp",
        category_id="Home appliances",
        condition=ItemCondition.NEW,
        availability_status=AvailabilityStatus.AVAILABLE,
        verification_status=VerificationStatus.VERIFIED,
        wanted_preferences=(
            WantedPreference(
                wanted_id="w_new",
                item_id="item_new_lamp",
                preference_type=PreferenceType.SPECIFIC_ITEM,
                preferred_item_name="Denim Jacket",
            ),
        ),
    )

    resp = client.post("/api/v1/matching/alerts/check-listing/item_new_lamp", headers=headers)
    assert resp.status_code == 200
    payload = resp.json()
    assert "user_you" in payload["notified_user_ids"]
    assert payload["alert_count"] >= 1
    assert len(notifier.events) >= 1

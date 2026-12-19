"""Batch 3 regression tests: notification concurrency dedup, deterministic history ordering, privacy & DB schema."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from communication.shared.database import Base
from communication.shared.enums import NotificationEventType
from communication.tests.conftest import auth_headers


def test_concurrent_notification_deduplication_prevents_duplicates(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
) -> None:
    admin_hdrs = auth_headers(sample_users["admin"], role="ADMIN")
    alice_hdrs = auth_headers(sample_users["alice"])
    dedup = f"concurrent_alert:{uuid4()}"

    def _dispatch() -> tuple[int, str]:
        with TestClient(test_app) as c:
            r = c.post(
                "/api/v1/notifications/dispatch",
                json={
                    "user_id": str(sample_users["alice"]),
                    "event_type": NotificationEventType.RESERVATION_UPDATE.value,
                    "content": "Concurrent reservation notification",
                    "dedup_key": dedup,
                },
                headers=admin_hdrs,
            )
            return r.status_code, r.json()["notification_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_dispatch).result()
        r2 = pool.submit(_dispatch).result()

    assert r1[0] == 201 and r2[0] == 201
    assert r1[1] == r2[1]

    with TestClient(test_app) as c:
        listed = c.get("/api/v1/notifications", headers=alice_hdrs).json()
        assert listed["total"] == 1


def test_deterministic_history_sequence_and_privacy_controls(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    alice, bob, outsider, admin = (
        sample_users["alice"],
        sample_users["bob"],
        sample_users["outsider"],
        sample_users["admin"],
    )
    kb, cam = sample_items["keyboard"], sample_items["camera"]

    # Create and complete one exchange, and cancel a second one
    ex1 = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(cam)},
                {"user_id": str(bob), "offered_item_id": str(cam), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    ).json()["exchange_id"]
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex1}/accept", headers=auth_headers(u))
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex1}/confirm-availability", headers=auth_headers(u))
    client.post(f"/api/v1/exchanges/{ex1}/initiate-handover", headers=auth_headers(alice))
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex1}/confirm-handover", headers=auth_headers(u))
        client.post(f"/api/v1/exchanges/{ex1}/confirm-receipt", headers=auth_headers(u))
    assert client.post(f"/api/v1/exchanges/{ex1}/complete", headers=auth_headers(alice)).status_code == 200

    ex2 = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(cam)},
                {"user_id": str(bob), "offered_item_id": str(cam), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    ).json()["exchange_id"]
    assert client.post(
        f"/api/v1/exchanges/{ex2}/cancel",
        json={"reason": "Personal scheduling conflict"},
        headers=auth_headers(alice),
    ).status_code == 200

    # 1. Monotonic deterministic sequence_number on timeline
    timeline = client.get(
        f"/api/v1/history/exchanges/{ex1}/events", headers=auth_headers(alice)
    ).json()["events"]
    seqs = [e["sequence_number"] for e in timeline]
    assert seqs == list(range(1, len(timeline) + 1))

    # 2. User impact privacy: public & outsider do NOT see cancelled_exchanges
    pub_impact = client.get(f"/api/v1/history/impact/users/{alice}").json()
    assert pub_impact["completed_exchanges"] == 1
    assert pub_impact["cancelled_exchanges"] is None

    outsider_impact = client.get(
        f"/api/v1/history/impact/users/{alice}", headers=auth_headers(outsider)
    ).json()
    assert outsider_impact["cancelled_exchanges"] is None

    # Self and admin DO see cancelled_exchanges
    self_impact = client.get(
        f"/api/v1/history/impact/users/{alice}", headers=auth_headers(alice)
    ).json()
    assert self_impact["cancelled_exchanges"] == 1

    admin_impact = client.get(
        f"/api/v1/history/impact/users/{alice}", headers=auth_headers(admin, role="ADMIN")
    ).json()
    assert admin_impact["cancelled_exchanges"] == 1

    # 3. Item reuse privacy: unauthenticated & outsider see count only, NOT private exchange IDs
    pub_reuse = client.get(f"/api/v1/history/items/{kb}/reuse").json()
    assert pub_reuse["completed_reuse_count"] == 1
    assert pub_reuse["completed_exchange_ids"] == []

    outsider_reuse = client.get(
        f"/api/v1/history/items/{kb}/reuse", headers=auth_headers(outsider)
    ).json()
    assert outsider_reuse["completed_reuse_count"] == 1
    assert outsider_reuse["completed_exchange_ids"] == []

    # Participant & admin see exchange IDs
    part_reuse = client.get(
        f"/api/v1/history/items/{kb}/reuse", headers=auth_headers(alice)
    ).json()
    assert part_reuse["completed_exchange_ids"] == [ex1]


def test_required_database_constraints_and_indexes_present() -> None:
    tables = Base.metadata.tables

    # Verify all 15 expected tables exist
    expected_tables = {
        "exchange_cycles",
        "exchange_participants",
        "exchange_cancellations",
        "exchange_external_operations",
        "exchange_events",
        "conversations",
        "conversation_members",
        "messages",
        "notifications",
        "reviews",
        "disputes",
        "dispute_evidence",
        "dispute_responses",
        "misconduct_records",
        "user_appeals",
    }
    assert expected_tables.issubset(set(tables.keys()))

    # Verify key unique constraints
    notif_uqs = {c.name for c in tables["notifications"].constraints}
    assert "uq_notification_user_dedup" in notif_uqs

    op_uqs = {c.name for c in tables["exchange_external_operations"].constraints}
    assert "uq_exchange_external_operation_type" in op_uqs

    ev_uqs = {c.name for c in tables["exchange_events"].constraints}
    assert "uq_exchange_event_seq" in ev_uqs

    rev_uqs = {c.name for c in tables["reviews"].constraints}
    assert "uq_review_exchange_reviewer_recipient" in rev_uqs

    # Verify key composite indexes
    msg_indexes = {idx.name for idx in tables["messages"].indexes}
    assert "ix_messages_conversation_created" in msg_indexes

    notif_indexes = {idx.name for idx in tables["notifications"].indexes}
    assert "ix_notifications_user_read_created" in notif_indexes

"""Unit and integration tests for Module C – Notification System."""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from communication.shared.enums import NotificationEventType
from communication.tests.conftest import auth_headers


def test_notification_dispatch_recipient_event_type_and_read_status(
    client: TestClient,
    sample_users: dict[str, UUID],
) -> None:
    ex_id = str(uuid4())
    admin_hdrs = auth_headers(sample_users["admin"], role="ADMIN")
    alice_hdrs = auth_headers(sample_users["alice"])
    bob_hdrs = auth_headers(sample_users["bob"])

    r = client.post(
        "/api/v1/notifications/dispatch",
        json={
            "user_id": str(sample_users["alice"]),
            "event_type": NotificationEventType.RESERVATION_EXPIRY_REMINDER.value,
            "content": "Your exchange reservation expires in 6 hours.",
            "exchange_id": ex_id,
            "dedup_key": f"expiry_6h:{ex_id}",
        },
        headers=admin_hdrs,
    )
    assert r.status_code == 201
    notif = r.json()
    assert notif["user_id"] == str(sample_users["alice"])
    assert notif["event_type"] == NotificationEventType.RESERVATION_EXPIRY_REMINDER.value
    assert notif["is_read"] is False
    notif_id = notif["notification_id"]

    # Duplicate event with same dedup_key returns existing notification (no duplicate row)
    r_dup = client.post(
        "/api/v1/notifications/dispatch",
        json={
            "user_id": str(sample_users["alice"]),
            "event_type": NotificationEventType.RESERVATION_EXPIRY_REMINDER.value,
            "content": "Your exchange reservation expires in 6 hours.",
            "exchange_id": ex_id,
            "dedup_key": f"expiry_6h:{ex_id}",
        },
        headers=admin_hdrs,
    )
    assert r_dup.status_code == 201
    assert r_dup.json()["notification_id"] == notif_id

    # Alice sees 1 unread; Bob sees 0
    alice_list = client.get("/api/v1/notifications", headers=alice_hdrs).json()
    assert alice_list["total"] == 1
    assert alice_list["unread_count"] == 1
    bob_list = client.get("/api/v1/notifications", headers=bob_hdrs).json()
    assert bob_list["total"] == 0

    # Bob CANNOT read or mark Alice's notification as read
    assert client.get(f"/api/v1/notifications/{notif_id}", headers=bob_hdrs).status_code == 403
    assert client.post(f"/api/v1/notifications/{notif_id}/read", headers=bob_hdrs).status_code == 403

    # Alice marks as read
    r_read = client.post(f"/api/v1/notifications/{notif_id}/read", headers=alice_hdrs)
    assert r_read.status_code == 200
    assert r_read.json()["is_read"] is True
    assert r_read.json()["read_at"] is not None

    # Unread count is now 0
    unread = client.get("/api/v1/notifications/unread-count", headers=alice_hdrs).json()
    assert unread["unread_count"] == 0


def test_mark_all_notifications_read_and_non_admin_cannot_dispatch(
    client: TestClient,
    sample_users: dict[str, UUID],
) -> None:
    alice_hdrs = auth_headers(sample_users["alice"])
    admin_hdrs = auth_headers(sample_users["admin"], role="ADMIN")

    # Non-admin cannot call /dispatch
    r_unauth = client.post(
        "/api/v1/notifications/dispatch",
        json={
            "user_id": str(sample_users["bob"]),
            "event_type": NotificationEventType.NEW_MATCH.value,
            "content": "Fake notification",
        },
        headers=alice_hdrs,
    )
    assert r_unauth.status_code == 403

    for event_type in (
        NotificationEventType.NEW_MATCH,
        NotificationEventType.HANDOVER_REMINDER,
        NotificationEventType.MISCONDUCT_WARNING,
    ):
        client.post(
            "/api/v1/notifications/dispatch",
            json={
                "user_id": str(sample_users["alice"]),
                "event_type": event_type.value,
                "content": f"Event: {event_type.value}",
            },
            headers=admin_hdrs,
        )

    assert client.get("/api/v1/notifications/unread-count", headers=alice_hdrs).json()["unread_count"] == 3
    res = client.post("/api/v1/notifications/read-all", headers=alice_hdrs)
    assert res.status_code == 200
    assert res.json()["updated_count"] == 3
    assert client.get("/api/v1/notifications/unread-count", headers=alice_hdrs).json()["unread_count"] == 0


"""Unit and integration tests for Module B – Private and Group Chat."""

import io
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from communication.chat.ws_manager import chat_connection_manager
from communication.contracts.mocks import MockStorageAdapter
from communication.notifications.models import Notification
from communication.shared.enums import ConversationType
from communication.tests.conftest import auth_headers


def _make_png_bytes(size: tuple[int, int] = (16, 16)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(20, 120, 220)).save(buf, format="PNG")
    return buf.getvalue()


def _create_two_person_exchange(
    client: TestClient, users: dict[str, UUID], items: dict[str, UUID]
) -> str:
    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {
                    "user_id": str(users["alice"]),
                    "offered_item_id": str(items["keyboard"]),
                    "received_item_id": str(items["camera"]),
                },
                {
                    "user_id": str(users["bob"]),
                    "offered_item_id": str(items["camera"]),
                    "received_item_id": str(items["keyboard"]),
                },
            ],
        },
        headers=auth_headers(users["alice"]),
    )
    assert resp.status_code == 201
    return resp.json()["exchange_id"]


def _create_three_person_exchange(
    client: TestClient, users: dict[str, UUID], items: dict[str, UUID]
) -> str:
    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "THREE_PERSON",
            "participants": [
                {
                    "user_id": str(users["alice"]),
                    "offered_item_id": str(items["keyboard"]),
                    "received_item_id": str(items["camera"]),
                },
                {
                    "user_id": str(users["bob"]),
                    "offered_item_id": str(items["camera"]),
                    "received_item_id": str(items["bicycle"]),
                },
                {
                    "user_id": str(users["charlie"]),
                    "offered_item_id": str(items["bicycle"]),
                    "received_item_id": str(items["keyboard"]),
                },
            ],
        },
        headers=auth_headers(users["alice"]),
    )
    assert resp.status_code == 201
    return resp.json()["exchange_id"]


def test_private_conversation_and_message_persistence(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_two_person_exchange(client, sample_users, sample_items)

    conv_resp = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    )
    assert conv_resp.status_code == 201
    conv = conv_resp.json()
    assert conv["conversation_type"] == ConversationType.PRIVATE.value
    assert len(conv["members"]) == 2
    conv_id = conv["conversation_id"]

    # Send message with client_message_id and test duplicate submission idempotency
    m1 = client.post(
        f"/api/v1/chat/conversations/{conv_id}/messages",
        json={"message_text": "Hi Bob, can we meet at Central Library?", "client_message_id": "msg-001"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert m1.status_code == 201
    m1_dup = client.post(
        f"/api/v1/chat/conversations/{conv_id}/messages",
        json={"message_text": "Hi Bob, can we meet at Central Library?", "client_message_id": "msg-001"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert m1_dup.status_code == 201
    assert m1.json()["message_id"] == m1_dup.json()["message_id"]

    # History has exactly 1 persisted message
    history = client.get(
        f"/api/v1/chat/conversations/{conv_id}/messages",
        headers=auth_headers(sample_users["bob"]),
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["sender_id"] == str(sample_users["alice"])

    # Bob has 1 unread message, then marks read -> 0 unread
    bob_convs = client.get("/api/v1/chat/conversations", headers=auth_headers(sample_users["bob"]))
    assert bob_convs.json()[0]["unread_count"] == 1

    read_resp = client.post(
        f"/api/v1/chat/conversations/{conv_id}/read",
        headers=auth_headers(sample_users["bob"]),
    )
    assert read_resp.status_code == 200
    assert read_resp.json()["unread_count"] == 0

    # Verify NEW_CHAT_MESSAGE notification sent to Bob (and not Alice)
    notifs = db_session.scalars(
        select(Notification).where(
            Notification.conversation_id == UUID(conv_id),
            Notification.event_type == "NEW_CHAT_MESSAGE",
        )
    ).all()
    assert len(notifs) == 1
    assert notifs[0].user_id == sample_users["bob"]


def test_group_conversation_realtime_websocket_and_disconnect(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_three_person_exchange(client, sample_users, sample_items)
    conv_resp = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    )
    assert conv_resp.status_code == 201
    conv = conv_resp.json()
    assert conv["conversation_type"] == ConversationType.GROUP.value
    assert len(conv["members"]) == 3
    conv_id = conv["conversation_id"]

    # Connect Alice, Bob, and Charlie simultaneously via WebSocket
    with (
        client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token=dev:{sample_users['alice']}") as ws_a,
        client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token=dev:{sample_users['bob']}") as ws_b,
        client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token=dev:{sample_users['charlie']}") as ws_c,
    ):
        assert chat_connection_manager.active_count(UUID(conv_id)) == 3
        ws_a.send_json({"message_text": "Hello group! Let's coordinate Saturday."})

        ev_a = ws_a.receive_json()
        ev_b = ws_b.receive_json()
        ev_c = ws_c.receive_json()

        assert ev_a["event"] == "chat.message"
        assert ev_b["data"]["message_text"] == "Hello group! Let's coordinate Saturday."
        assert ev_c["data"]["sender_id"] == str(sample_users["alice"])

    # After context exit, disconnected WebSockets are cleaned up
    assert chat_connection_manager.active_count(UUID(conv_id)) == 0


def test_unauthorized_websocket_and_rest_access_blocked(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_two_person_exchange(client, sample_users, sample_items)
    conv_id = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    ).json()["conversation_id"]

    outsider_hdrs = auth_headers(sample_users["outsider"])
    assert (
        client.post(
            f"/api/v1/chat/conversations/{conv_id}/messages",
            json={"message_text": "Sneaking in"},
            headers=outsider_hdrs,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/chat/conversations/{conv_id}/messages",
            headers=outsider_hdrs,
        ).status_code
        == 403
    )

    # Unauthorized WebSocket connection (non-member)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/api/v1/chat/ws/{conv_id}?token=dev:{sample_users['outsider']}"
        ):
            pass
    assert exc_info.value.code == 1008

    # Missing token WebSocket connection
    with pytest.raises(WebSocketDisconnect) as exc_info2:
        with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}"):
            pass
    assert exc_info2.value.code == 1008


def test_image_attachment_validation_storage_and_authorized_access(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _create_two_person_exchange(client, sample_users, sample_items)
    conv_id = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    ).json()["conversation_id"]

    # Reject unsupported file type
    bad_type = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("script.txt", b"not an image", "text/plain")},
        headers=auth_headers(sample_users["alice"]),
    )
    assert bad_type.status_code == 400

    # Reject spoofed/corrupted PNG bytes
    corrupt_png = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("fake.png", b"not real png bytes", "image/png")},
        headers=auth_headers(sample_users["alice"]),
    )
    assert corrupt_png.status_code == 400

    # Accept valid PNG image -> stored in StoragePort, metadata in DB
    png_bytes = _make_png_bytes()
    ok_resp = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("item.png", png_bytes, "image/png")},
        data={"caption": "Close-up of keyboard keys"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert ok_resp.status_code == 201
    msg = ok_resp.json()
    assert msg["message_type"] == "IMAGE"
    assert msg["attachment_path"].endswith(".png")
    assert msg["attachment_preview_url"].startswith("https://storage.local/")
    msg_id = msg["message_id"]

    # Verify stored in StoragePort (not raw binary in DB)
    storage: MockStorageAdapter = mock_ports["storage"]  # type: ignore[assignment]
    assert storage.get_bytes("chat-attachments", msg["attachment_path"]) == png_bytes

    # Authorized participant can fetch signed URL; outsider cannot
    bob_url = client.get(
        f"/api/v1/chat/conversations/{conv_id}/messages/{msg_id}/attachment-url",
        headers=auth_headers(sample_users["bob"]),
    )
    assert bob_url.status_code == 200
    assert bob_url.json()["signed_url"].startswith("https://storage.local/")

    outsider_url = client.get(
        f"/api/v1/chat/conversations/{conv_id}/messages/{msg_id}/attachment-url",
        headers=auth_headers(sample_users["outsider"]),
    )
    assert outsider_url.status_code == 403

    # Verify IMAGE_RECEIVED notification created for Bob
    notifs = db_session.scalars(
        select(Notification).where(
            Notification.conversation_id == UUID(conv_id),
            Notification.event_type == "IMAGE_RECEIVED",
        )
    ).all()
    assert len(notifs) == 1
    assert notifs[0].user_id == sample_users["bob"]


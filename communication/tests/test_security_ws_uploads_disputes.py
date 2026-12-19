"""Batch 2 security & regression tests: WebSockets, bounded uploads, storage/moderation failures, privacy & appeals."""

import io
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from communication.chat.models import Message
from communication.contracts.mocks import (
    MockAccountModerationAdapter,
    MockStorageAdapter,
)
from communication.disputes.models import DisputeEvidence
from communication.shared.config import settings
from communication.shared.enums import (
    AppealStatus,
    DisputeCategory,
    DisputeStatus,
    MisconductAction,
)
from communication.tests.conftest import auth_headers


def _make_image(fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(10, 150, 200)).save(buf, format=fmt)
    return buf.getvalue()


def _create_two_person(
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


def test_websocket_subprotocol_auth_malformed_payloads_and_sender_spoofing(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_two_person(client, sample_users, sample_items)
    conv_id = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    ).json()["conversation_id"]

    # Authenticate via Sec-WebSocket-Protocol (no token in query string!)
    with client.websocket_connect(
        f"/api/v1/chat/ws/{conv_id}",
        subprotocols=[f"bearer.dev:{sample_users['alice']}"],
    ) as ws:
        # 1. Non-dict JSON payload -> chat.error
        ws.send_text('["not", "an", "object"]')
        err1 = ws.receive_json()
        assert err1["event"] == "chat.error"
        assert err1["error_code"] == "INVALID_PAYLOAD"

        # 2. Spoofed sender_id -> rejected
        ws.send_json({"sender_id": str(sample_users["bob"]), "message_text": "Impersonating Bob"})
        err2 = ws.receive_json()
        assert err2["event"] == "chat.error"
        assert err2["error_code"] == "FORBIDDEN_SENDER_SPOOFING"

        # 3. Oversized message (> 2000 chars) -> rejected by SendMessageRequest
        ws.send_json({"message_text": "x" * 2001})
        err3 = ws.receive_json()
        assert err3["event"] == "chat.error"
        assert err3["error_code"] == "VALIDATION_ERROR"

        # 4. Valid message succeeds with authenticated sender
        ws.send_json({"message_text": "Legit message via subprotocol auth"})
        ok = ws.receive_json()
        assert ok["event"] == "chat.message"
        assert ok["data"]["sender_id"] == str(sample_users["alice"])

    # Invalid token via Authorization header -> 1008 disconnect
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/api/v1/chat/ws/{conv_id}",
            headers={"Authorization": "Bearer invalid-token"},
        ):
            pass
    assert exc_info.value.code == 1008


def test_bounded_oversized_upload_mime_spoofing_and_storage_failure_no_orphan(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ex_id = _create_two_person(client, sample_users, sample_items)
    conv_id = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    ).json()["conversation_id"]
    alice_hdrs = auth_headers(sample_users["alice"])

    # 1. Oversized upload rejected cleanly with 413 via bounded chunk reader
    monkeypatch.setattr(settings, "max_image_size_bytes", 1024)
    r_big = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("huge.png", b"A" * 2048, "image/png")},
        headers=alice_hdrs,
    )
    assert r_big.status_code == 413
    monkeypatch.setattr(settings, "max_image_size_bytes", 5 * 1024 * 1024)

    # 2. MIME-vs-content spoofing (valid JPEG bytes sent as image/png) -> 400
    jpeg_bytes = _make_image("JPEG")
    r_spoof = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("spoof.png", jpeg_bytes, "image/png")},
        headers=alice_hdrs,
    )
    assert r_spoof.status_code == 400
    assert "does not match" in r_spoof.json()["detail"].lower()

    # 3. StoragePort failure -> 502 and ZERO orphaned Message rows created
    storage: MockStorageAdapter = mock_ports["storage"]  # type: ignore[assignment]
    storage.fail_next_upload = True
    r_fail = client.post(
        f"/api/v1/chat/conversations/{conv_id}/attachments",
        files={"file": ("ok.png", _make_image("PNG"), "image/png")},
        headers=alice_hdrs,
    )
    assert r_fail.status_code == 502
    assert db_session.scalars(select(Message).where(Message.conversation_id == UUID(conv_id))).all() == []


def test_concurrent_duplicate_client_message_id_is_idempotent(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    with TestClient(test_app) as c:
        ex_id = _create_two_person(c, sample_users, sample_items)
        conv_id = c.post(
            "/api/v1/chat/conversations",
            json={"exchange_id": ex_id},
            headers=auth_headers(sample_users["alice"]),
        ).json()["conversation_id"]

    def _send() -> tuple[int, str]:
        with TestClient(test_app) as c:
            r = c.post(
                f"/api/v1/chat/conversations/{conv_id}/messages",
                json={"message_text": "Concurrent idempotent message", "client_message_id": "dup-key-1"},
                headers=auth_headers(sample_users["alice"]),
            )
            return r.status_code, r.json().get("message_id", "")

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_send).result()
        r2 = pool.submit(_send).result()

    assert r1[0] == 201 and r2[0] == 201
    assert r1[1] == r2[1]


def test_dispute_pdf_validation_storage_failure_moderation_failure_privacy_and_duplicate_appeals(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _create_two_person(client, sample_users, sample_items)
    alice_hdrs = auth_headers(sample_users["alice"])
    bob_hdrs = auth_headers(sample_users["bob"])
    admin_hdrs = auth_headers(sample_users["admin"], role="ADMIN")

    dispute_id = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "reported_user_id": str(sample_users["bob"]),
            "dispute_category": DisputeCategory.REFUSED_HANDOVER.value,
            "description": "Participant refused to complete handover at meetup.",
        },
        headers=alice_hdrs,
    ).json()["dispute_id"]

    # 1. Spoofed PDF without %PDF- header rejected
    r_bad_pdf = client.post(
        f"/api/v1/disputes/{dispute_id}/evidence",
        files={"file": ("fake.pdf", b"<html>not a pdf</html>", "application/pdf")},
        headers=alice_hdrs,
    )
    assert r_bad_pdf.status_code == 400

    # 2. Storage failure leaves ZERO orphaned DisputeEvidence rows
    storage: MockStorageAdapter = mock_ports["storage"]  # type: ignore[assignment]
    storage.fail_next_upload = True
    r_store_fail = client.post(
        f"/api/v1/disputes/{dispute_id}/evidence",
        files={"file": ("valid.pdf", b"%PDF-1.7\nhello", "application/pdf")},
        headers=alice_hdrs,
    )
    assert r_store_fail.status_code == 502
    assert (
        db_session.scalars(
            select(DisputeEvidence).where(DisputeEvidence.dispute_id == UUID(dispute_id))
        ).all()
        == []
    )

    # 3. Moderation port failure rolls back admin misconduct decision cleanly
    mod: MockAccountModerationAdapter = mock_ports["moderation"]  # type: ignore[assignment]
    mod.fail_next = True
    r_mod_fail = client.post(
        f"/api/v1/disputes/{dispute_id}/admin-decision",
        json={
            "outcome_status": DisputeStatus.RESOLVED.value,
            "decision_reason": "Verified refusal to hand over committed item.",
            "verify_misconduct": True,
            "misconduct_action": MisconductAction.WARNING.value,
        },
        headers=admin_hdrs,
    )
    assert r_mod_fail.status_code == 502
    assert (
        client.get(f"/api/v1/disputes/{dispute_id}", headers=admin_hdrs).json()["dispute_status"]
        == DisputeStatus.SUBMITTED.value
    )

    # 4. Successful decision -> public misconduct response MUST NOT leak internal admin/dispute IDs
    r_dec = client.post(
        f"/api/v1/disputes/{dispute_id}/admin-decision",
        json={
            "outcome_status": DisputeStatus.RESOLVED.value,
            "decision_reason": "Verified refusal to hand over committed item.",
            "verify_misconduct": True,
            "misconduct_action": MisconductAction.WARNING.value,
        },
        headers=admin_hdrs,
    )
    assert r_dec.status_code == 200
    misconduct_id = r_dec.json()["misconduct_records"][0]["misconduct_id"]

    pub = client.get(f"/api/v1/disputes/users/{sample_users['bob']}/misconduct-status").json()
    assert pub["active_verified_misconduct_count"] == 1
    pub_rec = pub["verified_records"][0]
    assert "administrator_id" not in pub_rec
    assert "dispute_id" not in pub_rec
    assert "moderation_audit_ref" not in pub_rec
    assert "misconduct_id" not in pub_rec

    # 5. Duplicate open appeal rejected (409)
    r_app1 = client.post(
        f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
        json={"explanation": "I arrived late due to transit disruption."},
        headers=bob_hdrs,
    )
    assert r_app1.status_code == 201
    appeal_id = r_app1.json()["appeal_id"]

    r_app_dup = client.post(
        f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
        json={"explanation": "Submitting duplicate open appeal."},
        headers=bob_hdrs,
    )
    assert r_app_dup.status_code == 409

    # 6. Moderation failure on overturn blocks overturn; retry succeeds; re-resolving closed appeal blocked
    mod.fail_next = True
    r_over_fail = client.post(
        f"/api/v1/disputes/appeals/{appeal_id}/resolve",
        json={"appeal_status": AppealStatus.OVERTURNED.value, "resolution_reason": "Valid proof supplied."},
        headers=admin_hdrs,
    )
    assert r_over_fail.status_code == 502

    r_over_ok = client.post(
        f"/api/v1/disputes/appeals/{appeal_id}/resolve",
        json={"appeal_status": AppealStatus.OVERTURNED.value, "resolution_reason": "Valid proof supplied."},
        headers=admin_hdrs,
    )
    assert r_over_ok.status_code == 200

    # Re-resolving already closed appeal -> 409
    r_reresolve = client.post(
        f"/api/v1/disputes/appeals/{appeal_id}/resolve",
        json={"appeal_status": AppealStatus.UPHELD.value, "resolution_reason": "Changing mind."},
        headers=admin_hdrs,
    )
    assert r_reresolve.status_code == 409

    # Appealing already-overturned (inactive) misconduct -> 400
    r_inactive_app = client.post(
        f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
        json={"explanation": "Appealing already overturned record."},
        headers=bob_hdrs,
    )
    assert r_inactive_app.status_code == 400

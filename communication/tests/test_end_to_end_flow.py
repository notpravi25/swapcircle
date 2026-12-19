"""End-to-end integration tests across all 6 Member 4 modules + conflict & storage adapter tests."""

import io
from uuid import UUID, uuid4

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from communication.contracts.supabase_storage import SupabaseStorageAdapter
from communication.shared.enums import (
    DisputeCategory,
    DisputeStatus,
    ExchangeStatus,
    MisconductAction,
    ReservationState,
)
from communication.tests.conftest import auth_headers


def _make_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), color=(40, 180, 90)).save(buf, format="PNG")
    return buf.getvalue()


def test_overlapping_cycles_reservation_conflict_is_handled_safely(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    """Two candidate cycles compete for Alice's keyboard; only the first succeeds."""
    dave = uuid4()
    lamp = uuid4()

    # Cycle 1: Alice(keyboard) <-> Bob(camera)
    ex1_id = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {
                    "user_id": str(sample_users["alice"]),
                    "offered_item_id": str(sample_items["keyboard"]),
                    "received_item_id": str(sample_items["camera"]),
                },
                {
                    "user_id": str(sample_users["bob"]),
                    "offered_item_id": str(sample_items["camera"]),
                    "received_item_id": str(sample_items["keyboard"]),
                },
            ],
        },
        headers=auth_headers(sample_users["alice"]),
    ).json()["exchange_id"]

    # Cycle 2: Alice(keyboard) <-> Dave(lamp)
    ex2_id = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {
                    "user_id": str(sample_users["alice"]),
                    "offered_item_id": str(sample_items["keyboard"]),
                    "received_item_id": str(lamp),
                },
                {
                    "user_id": str(dave),
                    "offered_item_id": str(lamp),
                    "received_item_id": str(sample_items["keyboard"]),
                },
            ],
        },
        headers=auth_headers(sample_users["alice"]),
    ).json()["exchange_id"]

    # Both cycles accepted by participants
    for uid in (sample_users["alice"], sample_users["bob"]):
        assert client.post(f"/api/v1/exchanges/{ex1_id}/accept", headers=auth_headers(uid)).status_code == 200
    for uid in (sample_users["alice"], dave):
        assert client.post(f"/api/v1/exchanges/{ex2_id}/accept", headers=auth_headers(uid)).status_code == 200

    # Cycle 1 confirms availability -> succeeds & reserves keyboard
    assert client.post(
        f"/api/v1/exchanges/{ex1_id}/confirm-availability",
        headers=auth_headers(sample_users["alice"]),
    ).status_code == 200
    r1_final = client.post(
        f"/api/v1/exchanges/{ex1_id}/confirm-availability",
        headers=auth_headers(sample_users["bob"]),
    )
    assert r1_final.status_code == 200
    assert r1_final.json()["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value

    # Cycle 2 confirms availability -> hits ReservationConflictError (409)
    assert client.post(
        f"/api/v1/exchanges/{ex2_id}/confirm-availability",
        headers=auth_headers(sample_users["alice"]),
    ).status_code == 200
    r2_conflict = client.post(
        f"/api/v1/exchanges/{ex2_id}/confirm-availability",
        headers=auth_headers(dave),
    )
    assert r2_conflict.status_code == 409
    assert r2_conflict.json()["error_code"] == "RESERVATION_CONFLICT"

    ex2_state = client.get(
        f"/api/v1/exchanges/{ex2_id}", headers=auth_headers(dave)
    ).json()
    assert ex2_state["reservation_status"] == ReservationState.CONFLICT.value
    assert ex2_state["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value


def test_full_end_to_end_member4_journey_all_six_modules(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    """Exercises Modules A -> B -> C -> D -> E -> F in one connected 3-person flow."""
    # 1. Module A: Create 3-person cycle proposal & progress to READY_FOR_HANDOVER
    ex_id = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "THREE_PERSON",
            "participants": [
                {
                    "user_id": str(sample_users["alice"]),
                    "offered_item_id": str(sample_items["keyboard"]),
                    "received_item_id": str(sample_items["camera"]),
                },
                {
                    "user_id": str(sample_users["bob"]),
                    "offered_item_id": str(sample_items["camera"]),
                    "received_item_id": str(sample_items["bicycle"]),
                },
                {
                    "user_id": str(sample_users["charlie"]),
                    "offered_item_id": str(sample_items["bicycle"]),
                    "received_item_id": str(sample_items["keyboard"]),
                },
            ],
        },
        headers=auth_headers(sample_users["alice"]),
    ).json()["exchange_id"]

    for name in ("alice", "bob", "charlie"):
        assert client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users[name])).status_code == 200
    for name in ("alice", "bob", "charlie"):
        assert client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(sample_users[name]),
        ).status_code == 200

    # 2. Module B: Group chat coordination + image sharing
    conv_id = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=auth_headers(sample_users["alice"]),
    ).json()["conversation_id"]
    assert (
        client.post(
            f"/api/v1/chat/conversations/{conv_id}/messages",
            json={"message_text": "Meet at City Park entrance at 4pm?"},
            headers=auth_headers(sample_users["alice"]),
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/chat/conversations/{conv_id}/attachments",
            files={"file": ("camera.png", _make_png(), "image/png")},
            headers=auth_headers(sample_users["bob"]),
        ).status_code
        == 201
    )

    # 3. Module A: Handover + receipt confirmations -> Completed
    assert client.post(f"/api/v1/exchanges/{ex_id}/initiate-handover", headers=auth_headers(sample_users["alice"])).status_code == 200
    for name in ("alice", "bob", "charlie"):
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users[name])).status_code == 200
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(sample_users[name])).status_code == 200
    done = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["charlie"]))
    assert done.status_code == 200
    assert done.json()["exchange_status"] == ExchangeStatus.COMPLETED.value

    # 4. Module C: Verify notifications accumulated for Bob and can be marked read
    bob_notifs = client.get("/api/v1/notifications", headers=auth_headers(sample_users["bob"])).json()
    assert bob_notifs["unread_count"] >= 4
    assert client.post("/api/v1/notifications/read-all", headers=auth_headers(sample_users["bob"])).status_code == 200

    # 5. Module D: Verified post-completion reviews
    assert (
        client.post(
            "/api/v1/reviews",
            json={
                "exchange_id": ex_id,
                "reviewed_user_id": str(sample_users["bob"]),
                "communication_rating": 5,
                "condition_accuracy_rating": 5,
                "reliability_rating": 5,
                "review_text": "Awesome swap!",
            },
            headers=auth_headers(sample_users["alice"]),
        ).status_code
        == 201
    )
    assert client.get(f"/api/v1/reviews/users/{sample_users['bob']}/summary").json()["verified_review_count"] == 1

    # 6. Module E: Post-completion dispute + admin resolution without misconduct
    dispute_id = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "reported_user_id": str(sample_users["charlie"]),
            "dispute_category": DisputeCategory.OTHER.value,
            "description": "Minor accessory cable missing; resolved amicably later.",
        },
        headers=auth_headers(sample_users["bob"]),
    ).json()["dispute_id"]
    assert (
        client.post(
            f"/api/v1/disputes/{dispute_id}/admin-decision",
            json={
                "outcome_status": DisputeStatus.RESOLVED.value,
                "decision_reason": "Participants resolved missing cable amicably; no misconduct.",
                "verify_misconduct": False,
                "misconduct_action": MisconductAction.NONE.value,
            },
            headers=auth_headers(sample_users["admin"], role="ADMIN"),
        ).status_code
        == 200
    )

    # 7. Module F: Full chronological event timeline & impact tracker
    timeline = client.get(
        f"/api/v1/history/exchanges/{ex_id}/events",
        headers=auth_headers(sample_users["alice"]),
    ).json()
    event_types = [e["event_type"] for e in timeline["events"]]
    assert "PROPOSAL_CREATED" in event_types
    assert "EXCHANGE_COMPLETED" in event_types
    assert "DISPUTE_SUBMITTED" in event_types
    assert "DISPUTE_RESOLVED" in event_types

    impact = client.get("/api/v1/history/impact/community").json()
    assert impact["total_completed_exchanges"] == 1
    assert impact["total_circular_exchanges"] == 1
    assert impact["total_reused_items"] == 3


def test_supabase_storage_adapter_with_mock_http_transport() -> None:
    """Verifies SupabaseStorageAdapter HTTP requests without hitting external network."""
    def handler(request: httpx.Request) -> httpx.Response:
        if "/storage/v1/object/sign/" in str(request.url):
            return httpx.Response(200, json={"signedURL": "/object/sign/chat-attachments/a.png?token=xyz"})
        if "/storage/v1/object/" in str(request.url):
            return httpx.Response(200, json={"Key": "chat-attachments/a.png"})
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = SupabaseStorageAdapter(
        supabase_url="https://demo.supabase.co",
        service_role_key="test-service-key",
        client=http_client,
    )
    stored = adapter.upload_file("chat-attachments", "a.png", b"png-bytes", "image/png")
    assert stored.storage_path == "a.png"
    assert stored.size_bytes == 9

    signed = adapter.generate_signed_url("chat-attachments", "a.png", expires_in_seconds=120)
    assert signed == "https://demo.supabase.co/storage/v1/object/sign/chat-attachments/a.png?token=xyz"


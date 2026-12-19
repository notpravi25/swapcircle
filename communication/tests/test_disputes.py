"""Unit and integration tests for Module E – Disputes, Misconduct, and Appeals."""

import io
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from PIL import Image

from communication.contracts.mocks import MockAccountModerationAdapter
from communication.shared.enums import (
    AppealStatus,
    DisputeCategory,
    DisputeStatus,
    MisconductAction,
)
from communication.tests.conftest import auth_headers


def _make_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color=(200, 50, 50)).save(buf, format="PNG")
    return buf.getvalue()


def _create_exchange(client: TestClient, users: dict[str, UUID], items: dict[str, UUID]) -> str:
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
    return resp.json()["exchange_id"]


def test_dispute_submission_validation_and_confidentiality(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_exchange(client, sample_users, sample_items)

    # Invalid exchange ID -> 404
    r_bad_ex = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": str(uuid4()),
            "dispute_category": DisputeCategory.FAILED_TO_APPEAR.value,
            "description": "User did not appear at agreed public meetup point.",
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_bad_ex.status_code == 404

    # Non-participant dispute attempt -> 403
    r_outsider = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "dispute_category": DisputeCategory.FAILED_TO_APPEAR.value,
            "description": "Trying to report an exchange I am not part of.",
        },
        headers=auth_headers(sample_users["outsider"]),
    )
    assert r_outsider.status_code == 403

    # Valid dispute submission
    r_ok = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "reported_user_id": str(sample_users["bob"]),
            "dispute_category": DisputeCategory.CONDITION_MISREPRESENTED.value,
            "description": "The camera lens had major undisclosed cracks not shown in photos.",
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_ok.status_code == 201
    dispute = r_ok.json()
    dispute_id = dispute["dispute_id"]
    assert dispute["dispute_status"] == DisputeStatus.SUBMITTED.value

    # CRITICAL RULE: Unverified user report MUST NOT create a public misconduct warning!
    pub_status = client.get(
        f"/api/v1/disputes/users/{sample_users['bob']}/misconduct-status"
    ).json()
    assert pub_status["profile_flag"] == "No verified misconduct"
    assert pub_status["active_verified_misconduct_count"] == 0

    # Unrelated user cannot view private dispute details
    assert (
        client.get(
            f"/api/v1/disputes/{dispute_id}",
            headers=auth_headers(sample_users["outsider"]),
        ).status_code
        == 403
    )


def test_full_dispute_evidence_response_admin_decision_misconduct_and_appeal(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _create_exchange(client, sample_users, sample_items)
    alice_hdrs = auth_headers(sample_users["alice"])
    bob_hdrs = auth_headers(sample_users["bob"])
    admin_hdrs = auth_headers(sample_users["admin"], role="ADMIN")

    dispute_id = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "reported_user_id": str(sample_users["bob"]),
            "dispute_category": DisputeCategory.RECEIVED_WITHOUT_PROVIDING.value,
            "description": "Bob took the keyboard and left without providing the camera.",
        },
        headers=alice_hdrs,
    ).json()["dispute_id"]

    # Evidence upload by reporter
    ev_resp = client.post(
        f"/api/v1/disputes/{dispute_id}/evidence",
        files={"file": ("proof.png", _make_png(), "image/png")},
        data={"description": "Photo of handover receipt chat"},
        headers=alice_hdrs,
    )
    assert ev_resp.status_code == 201
    assert ev_resp.json()["signed_url"].startswith("https://storage.local/")

    # Participant response by reported user
    reply_resp = client.post(
        f"/api/v1/disputes/{dispute_id}/responses",
        json={"response_text": "I had a medical emergency and tried to reschedule handover."},
        headers=bob_hdrs,
    )
    assert reply_resp.status_code == 201
    assert len(reply_resp.json()["responses"]) == 1

    # Unauthorized administrative operation by regular user -> 403
    unauth_admin = client.post(
        f"/api/v1/disputes/{dispute_id}/admin-decision",
        json={
            "outcome_status": DisputeStatus.RESOLVED.value,
            "decision_reason": "Trying to self-approve admin decision",
            "verify_misconduct": True,
            "misconduct_action": MisconductAction.TEMPORARY_RESTRICTION.value,
        },
        headers=alice_hdrs,
    )
    assert unauth_admin.status_code == 403
    assert client.get("/api/v1/disputes/admin/all", headers=alice_hdrs).status_code == 403

    # Admin moves to UNDER_REVIEW and records verified misconduct decision
    r_review = client.patch(
        f"/api/v1/disputes/{dispute_id}/status",
        json={"status": DisputeStatus.UNDER_REVIEW.value},
        headers=admin_hdrs,
    )
    assert r_review.status_code == 200
    assert r_review.json()["dispute_status"] == DisputeStatus.UNDER_REVIEW.value

    r_decision = client.post(
        f"/api/v1/disputes/{dispute_id}/admin-decision",
        json={
            "outcome_status": DisputeStatus.RESOLVED.value,
            "decision_reason": "Evidence confirms participant took offered item without delivering committed item.",
            "verify_misconduct": True,
            "misconduct_action": MisconductAction.TEMPORARY_RESTRICTION.value,
        },
        headers=admin_hdrs,
    )
    assert r_decision.status_code == 200
    decided = r_decision.json()
    assert decided["dispute_status"] == DisputeStatus.RESOLVED.value
    assert len(decided["misconduct_records"]) == 1
    misconduct_id = decided["misconduct_records"][0]["misconduct_id"]

    # Member 2 moderation adapter was called
    mod_adapter: MockAccountModerationAdapter = mock_ports["moderation"]  # type: ignore[assignment]
    assert len(mod_adapter.applied_actions) == 1
    assert mod_adapter.applied_actions[0].applied_action == MisconductAction.TEMPORARY_RESTRICTION

    # Public profile now shows verified misconduct flag
    pub_after = client.get(
        f"/api/v1/disputes/users/{sample_users['bob']}/misconduct-status"
    ).json()
    assert pub_after["profile_flag"] == "Account restricted"
    assert pub_after["active_verified_misconduct_count"] == 1

    # Unrelated user cannot appeal Bob's misconduct
    assert (
        client.post(
            f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
            json={"explanation": "I am Alice trying to appeal Bob's record."},
            headers=alice_hdrs,
        ).status_code
        == 403
    )

    # Bob submits appeal
    appeal_resp = client.post(
        f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
        json={"explanation": "I delivered the camera the next morning and have proof."},
        headers=bob_hdrs,
    )
    assert appeal_resp.status_code == 201
    appeal_id = appeal_resp.json()["appeal_id"]
    assert appeal_resp.json()["appeal_status"] == AppealStatus.SUBMITTED.value

    # Admin resolves appeal as OVERTURNED -> clears active misconduct flag
    resolve_resp = client.post(
        f"/api/v1/disputes/appeals/{appeal_id}/resolve",
        json={
            "appeal_status": AppealStatus.OVERTURNED.value,
            "resolution_reason": "Follow-up proof confirmed camera handover was completed.",
        },
        headers=admin_hdrs,
    )
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["appeal_status"] == AppealStatus.OVERTURNED.value

    pub_cleared = client.get(
        f"/api/v1/disputes/users/{sample_users['bob']}/misconduct-status"
    ).json()
    assert pub_cleared["profile_flag"] == "No verified misconduct"
    assert pub_cleared["active_verified_misconduct_count"] == 0


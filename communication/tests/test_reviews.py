"""Unit and integration tests for Module D – Ratings and Reviews."""

from uuid import UUID

from fastapi.testclient import TestClient

from communication.tests.conftest import auth_headers


def _create_three_person_exchange(
    client: TestClient, users: dict[str, UUID], items: dict[str, UUID], complete: bool = True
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
    ex_id = resp.json()["exchange_id"]
    if not complete:
        return ex_id

    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(users[name]))
    for name in ("alice", "bob", "charlie"):
        client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(users[name]),
        )
    client.post(f"/api/v1/exchanges/{ex_id}/initiate-handover", headers=auth_headers(users["alice"]))
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(users[name]))
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(users[name]))
    done = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(users["alice"]))
    assert done.status_code == 200
    return ex_id


def test_review_before_completion_and_cancelled_rejected(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_three_person_exchange(client, sample_users, sample_items, complete=False)

    r_pending = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 5,
            "condition_accuracy_rating": 5,
            "reliability_rating": 5,
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_pending.status_code == 400

    # Cancel exchange and verify reviews remain blocked
    client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "No longer available"},
        headers=auth_headers(sample_users["alice"]),
    )
    r_cancelled = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 2,
            "condition_accuracy_rating": 2,
            "reliability_rating": 2,
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_cancelled.status_code == 400


def test_multi_participant_reviews_duplicate_nonparticipant_and_rating_calculation(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _create_three_person_exchange(client, sample_users, sample_items, complete=True)

    # Non-participant cannot submit a review
    r_outsider = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 5,
            "condition_accuracy_rating": 5,
            "reliability_rating": 5,
        },
        headers=auth_headers(sample_users["outsider"]),
    )
    assert r_outsider.status_code == 403

    # Self-review rejected
    r_self = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["alice"]),
            "communication_rating": 5,
            "condition_accuracy_rating": 5,
            "reliability_rating": 5,
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_self.status_code == 400

    # Alice reviews BOTH Bob and Charlie in a 3-person exchange
    r_ab = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 5,
            "condition_accuracy_rating": 4,
            "reliability_rating": 5,
            "review_text": "Smooth handover and camera matched photos.",
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_ab.status_code == 201
    assert r_ab.json()["is_verified"] is True
    assert r_ab.json()["overall_rating"] == 4.67

    r_ac = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["charlie"]),
            "communication_rating": 5,
            "condition_accuracy_rating": 5,
            "reliability_rating": 5,
            "review_text": "Great communication!",
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_ac.status_code == 201

    # Duplicate review (Alice -> Bob for same exchange) rejected with 409
    r_dup = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 1,
            "condition_accuracy_rating": 1,
            "reliability_rating": 1,
        },
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_dup.status_code == 409

    # Charlie also reviews Bob -> Bob now has 2 verified reviews
    r_cb = client.post(
        "/api/v1/reviews",
        json={
            "exchange_id": ex_id,
            "reviewed_user_id": str(sample_users["bob"]),
            "communication_rating": 3,
            "condition_accuracy_rating": 4,
            "reliability_rating": 3,
            "review_text": "Arrived slightly late but item was good.",
        },
        headers=auth_headers(sample_users["charlie"]),
    )
    assert r_cb.status_code == 201

    summary = client.get(f"/api/v1/reviews/users/{sample_users['bob']}/summary").json()
    assert summary["verified_review_count"] == 2
    assert summary["average_communication_rating"] == 4.0
    assert summary["average_condition_accuracy_rating"] == 4.0
    assert summary["average_reliability_rating"] == 4.0
    assert summary["average_overall_rating"] == 4.0


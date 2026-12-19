"""Unit and integration tests for Module F – Exchange History and Impact Tracker."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from communication.history.models import ExchangeEvent
from communication.shared.exceptions import BusinessRuleError
from communication.tests.conftest import auth_headers


def _run_completed_three_person_exchange(
    client: TestClient, users: dict[str, UUID], items: dict[str, UUID]
) -> str:
    ex_id = client.post(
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
    ).json()["exchange_id"]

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
    client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(users["alice"]))
    return ex_id


def test_event_recording_chronological_order_and_access_control(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _run_completed_three_person_exchange(client, sample_users, sample_items)

    # Outsider cannot view exchange event timeline or Alice's personal history
    outsider_hdrs = auth_headers(sample_users["outsider"])
    assert client.get(f"/api/v1/history/exchanges/{ex_id}/events", headers=outsider_hdrs).status_code == 403
    assert client.get(f"/api/v1/history/users/{sample_users['alice']}", headers=outsider_hdrs).status_code == 403

    # Participant retrieves chronological events
    resp = client.get(
        f"/api/v1/history/exchanges/{ex_id}/events",
        headers=auth_headers(sample_users["alice"]),
    )
    assert resp.status_code == 200
    events = resp.json()["events"]
    assert len(events) >= 10
    assert events[0]["event_type"] == "PROPOSAL_CREATED"
    assert events[-1]["event_type"] == "EXCHANGE_COMPLETED"

    timestamps = [e["created_at"] for e in events]
    assert timestamps == sorted(timestamps)

    # Personal history for Alice shows the completed exchange
    hist = client.get(
        f"/api/v1/history/users/{sample_users['alice']}",
        headers=auth_headers(sample_users["alice"]),
    )
    assert hist.status_code == 200
    assert len(hist.json()) == 1
    assert hist.json()[0]["exchange_status"] == "COMPLETED"


def test_historical_record_immutability_prevents_tampering(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _run_completed_three_person_exchange(client, sample_users, sample_items)
    ev = db_session.scalar(
        select(ExchangeEvent).where(ExchangeEvent.exchange_id == UUID(ex_id))
    )
    assert ev is not None

    # Attempting to modify an immutable history record must fail
    ev.event_type = "TAMPERED_EVENT"
    with pytest.raises(BusinessRuleError, match="immutable"):
        db_session.commit()
    db_session.rollback()

    # Attempting to delete an immutable history record must fail
    db_session.delete(ev)
    with pytest.raises(BusinessRuleError, match="immutable"):
        db_session.commit()
    db_session.rollback()


def test_impact_tracker_and_item_reuse_statistics(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    ex_id = _run_completed_three_person_exchange(client, sample_users, sample_items)

    # Item reuse history: participant sees exchange ID; unauthenticated caller sees count only
    item_reuse = client.get(
        f"/api/v1/history/items/{sample_items['keyboard']}/reuse",
        headers=auth_headers(sample_users["alice"]),
    ).json()
    assert item_reuse["completed_reuse_count"] == 1
    assert item_reuse["completed_exchange_ids"] == [ex_id]

    # Community impact statistics
    community = client.get("/api/v1/history/impact/community").json()
    assert community["total_completed_exchanges"] == 1
    assert community["total_circular_exchanges"] == 1
    assert community["total_reused_items"] == 3
    assert community["unique_participants_in_completed_exchanges"] == 3
    assert community["environmental_estimate"]["is_estimate"] is True
    assert "estimate" in community["environmental_estimate"]["disclaimer"].lower()
    assert community["environmental_estimate"]["estimated_waste_avoided_kg"] > 0

    # User impact
    user_impact = client.get(f"/api/v1/history/impact/users/{sample_users['alice']}").json()
    assert user_impact["completed_exchanges"] == 1
    assert user_impact["reused_items_contributed"] == 1
    assert user_impact["environmental_estimate"]["is_estimate"] is True


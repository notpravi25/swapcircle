"""Unit and integration tests for Module A – Exchange Lifecycle Management."""

from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from communication.contracts.mocks import (
    MockOwnershipTransferAdapter,
    MockReservationAdapter,
)
from communication.history.models import ExchangeEvent
from communication.notifications.models import Notification
from communication.shared.enums import ExchangeStatus, ReservationState
from communication.tests.conftest import auth_headers


def _create_three_person_proposal(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> dict:
    """Create A(keyboard->camera) -> B(camera->bicycle) -> C(bicycle->keyboard)."""
    payload = {
        "exchange_type": "THREE_PERSON",
        "compatibility_score": 92.5,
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
    }
    resp = client.post(
        "/api/v1/exchanges/proposals",
        json=payload,
        headers=auth_headers(sample_users["alice"]),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _advance_to_handover(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> str:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    for name in ("alice", "bob", "charlie"):
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/accept",
            headers=auth_headers(sample_users[name]),
        )
        assert r.status_code == 200
    for name in ("alice", "bob", "charlie"):
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(sample_users[name]),
        )
        assert r.status_code == 200
    r = client.post(
        f"/api/v1/exchanges/{ex_id}/initiate-handover",
        headers=auth_headers(sample_users["alice"]),
    )
    assert r.status_code == 200
    assert r.json()["exchange_status"] == ExchangeStatus.HANDOVER_IN_PROGRESS.value
    return ex_id


def test_all_participants_accept_progresses_to_owner_confirmation(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    assert exchange["exchange_status"] == ExchangeStatus.AWAITING_ACCEPTANCE.value
    assert exchange["reservation_status"] == ReservationState.NONE.value

    # First two accept -> still awaiting acceptance
    r1 = client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users["alice"]))
    assert r1.status_code == 200
    assert r1.json()["exchange_status"] == ExchangeStatus.AWAITING_ACCEPTANCE.value

    r2 = client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users["bob"]))
    assert r2.status_code == 200
    assert r2.json()["exchange_status"] == ExchangeStatus.AWAITING_ACCEPTANCE.value

    # Third accepts -> moves to AWAITING_OWNER_CONFIRMATION
    r3 = client.post(
        f"/api/v1/exchanges/{ex_id}/accept",
        headers=auth_headers(sample_users["charlie"]),
    )
    assert r3.status_code == 200
    assert r3.json()["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value
    assert all(p["acceptance_status"] == "ACCEPTED" and p["accepted_at"] for p in r3.json()["participants"])


def test_one_participant_rejects_cancels_proposal(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]

    client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users["alice"]))
    r = client.post(
        f"/api/v1/exchanges/{ex_id}/reject",
        json={"reason": "No longer interested in this item"},
        headers=auth_headers(sample_users["bob"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exchange_status"] == ExchangeStatus.CANCELLED.value
    assert body["cancellation"]["cancelled_by"] == str(sample_users["bob"])

    # Further acceptance must be rejected
    r_after = client.post(
        f"/api/v1/exchanges/{ex_id}/accept",
        headers=auth_headers(sample_users["charlie"]),
    )
    assert r_after.status_code == 409


def test_owner_availability_incomplete_does_not_reserve(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users[name]))

    r1 = client.post(
        f"/api/v1/exchanges/{ex_id}/confirm-availability",
        headers=auth_headers(sample_users["alice"]),
    )
    assert r1.status_code == 200
    body = r1.json()
    assert body["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value
    assert body["reservation_status"] == ReservationState.NONE.value

    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.NONE


def test_all_owners_confirm_reserves_and_becomes_ready_for_handover(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users[name]))

    for name in ("alice", "bob"):
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(sample_users[name]),
        )
        assert r.status_code == 200
        assert r.json()["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value

    r_final = client.post(
        f"/api/v1/exchanges/{ex_id}/confirm-availability",
        headers=auth_headers(sample_users["charlie"]),
    )
    assert r_final.status_code == 200
    body = r_final.json()
    assert body["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value
    assert body["reservation_status"] == ReservationState.ACTIVE.value
    assert len(body["reservation_ids"]) == 3

    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.ACTIVE


def test_successful_handover_and_ownership_transfer(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)

    for name in ("alice", "bob", "charlie"):
        r_h = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-handover",
            headers=auth_headers(sample_users[name]),
        )
        assert r_h.status_code == 200
        r_r = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-receipt",
            headers=auth_headers(sample_users[name]),
        )
        assert r_r.status_code == 200

    r_complete = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_complete.status_code == 200
    body = r_complete.json()
    assert body["exchange_status"] == ExchangeStatus.COMPLETED.value
    assert body["completion_processed"] is True
    assert body["completed_at"] is not None
    assert body["reservation_status"] == ReservationState.COMPLETED.value

    ownership: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    assert len(ownership.transfer_history) == 1
    transferred_ex_id, transfers = ownership.transfer_history[0]
    assert str(transferred_ex_id) == ex_id
    assert len(transfers) == 3

    # Verify history events & notifications were persisted
    events = db_session.scalars(
        select(ExchangeEvent).where(ExchangeEvent.exchange_id == UUID(ex_id))
    ).all()
    event_types = [e.event_type for e in events]
    assert "PROPOSAL_CREATED" in event_types
    assert "RESERVATION_FINALIZED" in event_types
    assert "EXCHANGE_COMPLETED" in event_types

    notifs = db_session.scalars(
        select(Notification).where(Notification.exchange_id == UUID(ex_id))
    ).all()
    assert any(n.event_type == "EXCHANGE_COMPLETION" for n in notifs)


def test_missing_handover_confirmation_blocks_completion(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)

    # Everyone confirms receipt, only 2 of 3 confirm handover
    for name in ("alice", "bob"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users[name]))
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(sample_users[name]))

    r = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["alice"]))
    assert r.status_code == 400
    assert "handover confirmation" in r.json()["detail"].lower()

    ownership: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    assert len(ownership.transfer_history) == 0


def test_missing_receipt_confirmation_blocks_completion(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)

    # Everyone confirms handover, only 2 of 3 confirm receipt
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users[name]))
    for name in ("alice", "bob"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(sample_users[name]))

    r = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["alice"]))
    assert r.status_code == 400
    assert "receipt confirmation" in r.json()["detail"].lower()

    ownership: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    assert len(ownership.transfer_history) == 0


def test_duplicate_completion_attempt_is_rejected(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users[name]))
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(sample_users[name]))

    first = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["alice"]))
    assert first.status_code == 200

    second = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["bob"]))
    assert second.status_code == 409
    assert second.json()["error_code"] == "DUPLICATE_COMPLETION"

    ownership: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    assert len(ownership.transfer_history) == 1


def test_cancellation_before_reservation(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]

    r = client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "Changed plans before reservation"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exchange_status"] == ExchangeStatus.CANCELLED.value
    assert body["cancellation"]["reservation_release_status"] == ReservationState.NONE.value


def test_cancellation_after_reservation_releases_items(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users[name]))
    for name in ("alice", "bob", "charlie"):
        client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(sample_users[name]),
        )

    r = client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "Emergency before meetup"},
        headers=auth_headers(sample_users["bob"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exchange_status"] == ExchangeStatus.CANCELLED.value
    assert body["reservation_status"] == ReservationState.RELEASED.value
    assert body["cancellation"]["reservation_release_status"] == ReservationState.RELEASED.value

    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.RELEASED


def test_cancellation_during_handover_holds_reservations_and_marks_disputed(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)
    # Alice hands over item, then Bob tries to cancel
    client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users["alice"]))

    r = client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "Trying to back out mid-handover"},
        headers=auth_headers(sample_users["bob"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exchange_status"] == ExchangeStatus.DISPUTED.value
    assert body["partial_handover_detected"] is True
    assert body["reservation_status"] == ReservationState.HELD_FOR_DISPUTE.value

    # Verify Member 2 reservations were NOT released!
    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.ACTIVE


def test_expiry_event_from_member2_releases_pre_handover_reservation(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    from datetime import timedelta
    from communication.exchange_lifecycle.models import ExchangeCycle
    from communication.shared.database import utc_now

    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(sample_users[name]))
    for name in ("alice", "bob", "charlie"):
        client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=auth_headers(sample_users[name]),
        )

    # Advance past confirmation_deadline so expiry is genuinely eligible
    ex_row = db_session.scalar(select(ExchangeCycle).where(ExchangeCycle.exchange_id == UUID(ex_id)))
    assert ex_row is not None
    ex_row.confirmation_deadline = utc_now() - timedelta(minutes=1)
    db_session.commit()

    # Regular user cannot trigger expiry
    r_unauth = client.post(
        f"/api/v1/exchanges/{ex_id}/expire",
        json={"reason": "48h window elapsed"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert r_unauth.status_code == 403

    # Admin/system triggers expiry
    r_exp = client.post(
        f"/api/v1/exchanges/{ex_id}/expire",
        json={"reason": "48h window elapsed"},
        headers=auth_headers(sample_users["admin"], role="ADMIN"),
    )
    assert r_exp.status_code == 200
    body = r_exp.json()
    assert body["exchange_status"] == ExchangeStatus.EXPIRED.value
    assert body["reservation_status"] == ReservationState.EXPIRED.value

    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.RELEASED


def test_ownership_transfer_failure_prevents_completion(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)
    for name in ("alice", "bob", "charlie"):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users[name]))
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(sample_users[name]))

    ownership: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    ownership.fail_next = True

    r = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(sample_users["alice"]))
    assert r.status_code == 502
    assert r.json()["error_code"] == "OWNERSHIP_TRANSFER_FAILED"

    # Exchange must remain HANDOVER_IN_PROGRESS (NOT COMPLETED)
    state_check = client.get(
        f"/api/v1/exchanges/{ex_id}",
        headers=auth_headers(sample_users["alice"]),
    )
    assert state_check.status_code == 200
    assert state_check.json()["exchange_status"] == ExchangeStatus.HANDOVER_IN_PROGRESS.value
    assert state_check.json()["completion_processed"] is False


def test_unauthorized_participant_operations_rejected(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    exchange = _create_three_person_proposal(client, sample_users, sample_items)
    ex_id = exchange["exchange_id"]
    outsider_hdrs = auth_headers(sample_users["outsider"])

    assert client.get(f"/api/v1/exchanges/{ex_id}", headers=outsider_hdrs).status_code == 403
    assert client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=outsider_hdrs).status_code == 403
    assert (
        client.post(
            f"/api/v1/exchanges/{ex_id}/cancel",
            json={"reason": "Not my exchange"},
            headers=outsider_hdrs,
        ).status_code
        == 403
    )


def test_report_handover_failure_moves_to_disputed_without_releasing_reservation(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    ex_id = _advance_to_handover(client, sample_users, sample_items)
    client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(sample_users["alice"]))

    r = client.post(
        f"/api/v1/exchanges/{ex_id}/report-handover-failure",
        json={"reason": "Bob received keyboard but did not provide camera"},
        headers=auth_headers(sample_users["alice"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exchange_status"] == ExchangeStatus.DISPUTED.value
    assert body["partial_handover_detected"] is True
    assert body["reservation_status"] == ReservationState.HELD_FOR_DISPUTE.value

    res_adapter: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    assert res_adapter.get_reservation_state(UUID(ex_id)) == ReservationState.ACTIVE


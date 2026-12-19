"""Phase 3 tests: reservation, cancellation, expiry, ownership transfer integrity & concurrency."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from communication.contracts.mocks import (
    MockItemEligibilityAdapter,
    MockOwnershipTransferAdapter,
    MockReservationAdapter,
)
from communication.exchange_lifecycle.models import ExchangeCycle, ExchangeExternalOperation
from communication.shared.database import utc_now
from communication.shared.enums import (
    ExchangeStatus,
    ExternalOperationStatus,
    ExternalOperationType,
    ReservationState,
)
from communication.tests.conftest import auth_headers


def _create_two_person(
    client: TestClient,
    u1: UUID,
    i1: UUID,
    u2: UUID,
    i2: UUID,
    eligibility: MockItemEligibilityAdapter,
) -> str:
    eligibility.register_item(i1, u1)
    eligibility.register_item(i2, u2)
    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(u1), "offered_item_id": str(i1), "received_item_id": str(i2)},
                {"user_id": str(u2), "offered_item_id": str(i2), "received_item_id": str(i1)},
            ],
        },
        headers=auth_headers(u1),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["exchange_id"]


def _ready_for_completion(
    client: TestClient,
    u1: UUID,
    i1: UUID,
    u2: UUID,
    i2: UUID,
    eligibility: MockItemEligibilityAdapter,
) -> str:
    ex_id = _create_two_person(client, u1, i1, u2, i2, eligibility)
    for u in (u1, u2):
        assert client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(u)).status_code == 200
    for u in (u1, u2):
        assert client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(u)
        ).status_code == 200
    assert client.post(
        f"/api/v1/exchanges/{ex_id}/initiate-handover", headers=auth_headers(u1)
    ).status_code == 200
    for u in (u1, u2):
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=auth_headers(u)).status_code == 200
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=auth_headers(u)).status_code == 200
    return ex_id


def test_external_reservation_failure_and_safe_retry(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    res: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]
    kb, cam = sample_items["keyboard"], sample_items["camera"]

    ex_id = _create_two_person(client, alice, kb, bob, cam, elig)
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(u))

    client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(alice))

    # Deterministic external reservation failure -> stays AWAITING_OWNER_CONFIRMATION
    res.fail_next_reserve = True
    r_fail = client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(bob))
    assert r_fail.status_code == 502

    state = client.get(f"/api/v1/exchanges/{ex_id}", headers=auth_headers(alice)).json()
    assert state["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value

    # Safe retry succeeds without re-confirming availability
    r_retry = client.post(f"/api/v1/exchanges/{ex_id}/retry-reservation", headers=auth_headers(alice))
    assert r_retry.status_code == 200
    assert r_retry.json()["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value
    assert r_retry.json()["reservation_status"] == ReservationState.ACTIVE.value


def test_external_reservation_timeout_marks_ambiguous_and_blocks_blind_retry(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    res: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]

    ex_id = _create_two_person(client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig)
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(u))
    client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(alice))

    res.timeout_next_reserve = True
    r_timeout = client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(bob))
    assert r_timeout.status_code == 502

    op = db_session.scalar(
        select(ExchangeExternalOperation).where(
            ExchangeExternalOperation.exchange_id == UUID(ex_id),
            ExchangeExternalOperation.operation_type == ExternalOperationType.RESERVE.value,
        )
    )
    assert op is not None
    assert op.status == ExternalOperationStatus.AMBIGUOUS.value

    # Blind retry is halted until reconciled with Member 2
    r_retry = client.post(f"/api/v1/exchanges/{ex_id}/retry-reservation", headers=auth_headers(alice))
    assert r_retry.status_code == 502
    assert "ambiguous" in r_retry.json()["detail"].lower()


def test_premature_expiry_rejected_and_release_failure_blocks_expiry_until_retry(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    res: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    alice, bob, admin = sample_users["alice"], sample_users["bob"], sample_users["admin"]

    ex_id = _create_two_person(client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig)
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(u))
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(u))

    # Premature expiry before deadline MUST be rejected
    r_early = client.post(
        f"/api/v1/exchanges/{ex_id}/expire",
        json={"reason": "Premature expiry"},
        headers=auth_headers(admin, role="ADMIN"),
    )
    assert r_early.status_code == 400
    assert "confirmation_deadline" in r_early.json()["detail"]

    # Move deadline into the past
    ex_row = db_session.scalar(select(ExchangeCycle).where(ExchangeCycle.exchange_id == UUID(ex_id)))
    assert ex_row is not None
    ex_row.confirmation_deadline = utc_now() - timedelta(minutes=5)
    db_session.commit()

    # External release failure MUST NOT mark local exchange EXPIRED
    res.fail_next_release = True
    r_rel_fail = client.post(
        f"/api/v1/exchanges/{ex_id}/expire",
        json={"reason": "Deadline elapsed"},
        headers=auth_headers(admin, role="ADMIN"),
    )
    assert r_rel_fail.status_code == 502
    state_after_fail = client.get(f"/api/v1/exchanges/{ex_id}", headers=auth_headers(alice)).json()
    assert state_after_fail["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value
    assert state_after_fail["reservation_status"] == ReservationState.ACTIVE.value

    # Retry succeeds and marks EXPIRED cleanly
    r_ok = client.post(
        f"/api/v1/exchanges/{ex_id}/expire",
        json={"reason": "Deadline elapsed"},
        headers=auth_headers(admin, role="ADMIN"),
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["exchange_status"] == ExchangeStatus.EXPIRED.value


def test_external_release_failure_on_cancel_blocks_local_cancellation_until_retry(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    res: MockReservationAdapter = mock_ports["reservation"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]

    ex_id = _create_two_person(client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig)
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/accept", headers=auth_headers(u))
    for u in (alice, bob):
        client.post(f"/api/v1/exchanges/{ex_id}/confirm-availability", headers=auth_headers(u))

    res.fail_next_release = True
    r_fail = client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "Unable to attend"},
        headers=auth_headers(alice),
    )
    assert r_fail.status_code == 502
    assert (
        client.get(f"/api/v1/exchanges/{ex_id}", headers=auth_headers(alice)).json()["exchange_status"]
        == ExchangeStatus.READY_FOR_HANDOVER.value
    )

    # Retry cancel now succeeds
    r_ok = client.post(
        f"/api/v1/exchanges/{ex_id}/cancel",
        json={"reason": "Unable to attend"},
        headers=auth_headers(alice),
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["exchange_status"] == ExchangeStatus.CANCELLED.value


def test_ownership_transfer_ambiguous_result_blocks_uncontrolled_retry(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    own: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]

    ex_id = _ready_for_completion(client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig)

    own.timeout_next = True
    r1 = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(alice))
    assert r1.status_code == 502
    assert own.call_count == 1

    # Second call MUST NOT invoke transfer_ownership again while outcome is AMBIGUOUS
    r2 = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(bob))
    assert r2.status_code == 502
    assert "ambiguous" in r2.json()["detail"].lower()
    assert own.call_count == 1


def test_local_db_failure_recovery_after_external_ownership_transfer_succeeds(
    client: TestClient,
    db_session: Session,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    """If Member 2 already succeeded (durable op=SUCCEEDED) but local completion failed, retry recovers without double-transferring."""
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    own: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]

    ex_id = _ready_for_completion(client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig)

    # Simulate durable record saved after Member 2 succeeded, before local exchange row transitioned
    db_session.add(
        ExchangeExternalOperation(
            exchange_id=UUID(ex_id),
            operation_type=ExternalOperationType.OWNERSHIP_TRANSFER.value,
            idempotency_key=f"transfer:{ex_id}",
            status=ExternalOperationStatus.SUCCEEDED.value,
            attempt_count=1,
            result_payload={
                "transferred_item_ids": [str(sample_items["keyboard"]), str(sample_items["camera"])],
                "auto_relisted": False,
            },
        )
    )
    db_session.commit()

    r_recover = client.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(alice))
    assert r_recover.status_code == 200
    assert r_recover.json()["exchange_status"] == ExchangeStatus.COMPLETED.value
    # Member 2 was NOT invoked a second time!
    assert own.call_count == 0


def test_concurrent_completion_requests_transfer_ownership_exactly_once(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    own: MockOwnershipTransferAdapter = mock_ports["ownership"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]

    with TestClient(test_app) as setup_client:
        ex_id = _ready_for_completion(
            setup_client, alice, sample_items["keyboard"], bob, sample_items["camera"], elig
        )

    def _attempt(uid: UUID) -> int:
        with TestClient(test_app) as c:
            return c.post(f"/api/v1/exchanges/{ex_id}/complete", headers=auth_headers(uid)).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_attempt, alice)
        f2 = pool.submit(_attempt, bob)
        codes = sorted([f1.result(), f2.result()])

    assert codes == [200, 409]
    assert own.call_count == 1
    assert len(own.transfer_history) == 1


def test_concurrent_reservations_for_same_item_succeed_only_once(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    elig: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    alice, bob = sample_users["alice"], sample_users["bob"]
    dave = uuid4()
    lamp = uuid4()
    kb, cam = sample_items["keyboard"], sample_items["camera"]

    with TestClient(test_app) as c:
        ex1 = _create_two_person(c, alice, kb, bob, cam, elig)
        ex2 = _create_two_person(c, alice, kb, dave, lamp, elig)
        for u in (alice, bob):
            c.post(f"/api/v1/exchanges/{ex1}/accept", headers=auth_headers(u))
        for u in (alice, dave):
            c.post(f"/api/v1/exchanges/{ex2}/accept", headers=auth_headers(u))
        c.post(f"/api/v1/exchanges/{ex1}/confirm-availability", headers=auth_headers(alice))
        c.post(f"/api/v1/exchanges/{ex2}/confirm-availability", headers=auth_headers(alice))

    def _confirm_final(ex_id: str, uid: UUID) -> int:
        with TestClient(test_app) as c:
            return c.post(
                f"/api/v1/exchanges/{ex_id}/confirm-availability",
                headers=auth_headers(uid),
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_confirm_final, ex1, bob)
        f2 = pool.submit(_confirm_final, ex2, dave)
        codes = sorted([f1.result(), f2.result()])

    assert codes == [200, 409]

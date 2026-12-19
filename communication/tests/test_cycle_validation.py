"""Phase 2 regression tests for strict connected Exchange Cycle Validation."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from communication.contracts.mocks import MockItemEligibilityAdapter
from communication.tests.conftest import auth_headers


def _make_connected_cycle(
    n: int,
    eligibility: MockItemEligibilityAdapter,
) -> tuple[list[UUID], list[dict[str, str]]]:
    users = [uuid4() for _ in range(n)]
    items = [uuid4() for _ in range(n)]
    for u, it in zip(users, items):
        eligibility.register_item(it, u)

    # Participant i offers items[i] and wants items[(i - 1) % n]
    # (forms one single connected directed cycle of length n)
    participants = [
        {
            "user_id": str(users[i]),
            "offered_item_id": str(items[i]),
            "received_item_id": str(items[(i - 1) % n]),
        }
        for i in range(n)
    ]
    return users, participants


@pytest.mark.parametrize(
    ("count", "exchange_type"),
    [
        (2, "TWO_PERSON"),
        (3, "THREE_PERSON"),
        (4, "EXTENDED_CYCLE"),
        (5, "EXTENDED_CYCLE"),
    ],
)
def test_valid_connected_cycles_accepted(
    client: TestClient,
    mock_ports: dict[str, object],
    count: int,
    exchange_type: str,
) -> None:
    eligibility: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    users, participants = _make_connected_cycle(count, eligibility)

    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={"exchange_type": exchange_type, "participants": participants},
        headers=auth_headers(users[0]),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["participant_count"] == count


def test_disconnected_two_plus_two_cycle_rejected(
    client: TestClient,
    mock_ports: dict[str, object],
) -> None:
    """Two independent 2-person swaps (A<->B and C<->D) MUST NOT pass as one 4-person cycle."""
    eligibility: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    u_a, u_b, u_c, u_d = uuid4(), uuid4(), uuid4(), uuid4()
    i_a, i_b, i_c, i_d = uuid4(), uuid4(), uuid4(), uuid4()
    for u, it in ((u_a, i_a), (u_b, i_b), (u_c, i_c), (u_d, i_d)):
        eligibility.register_item(it, u)

    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "EXTENDED_CYCLE",
            "participants": [
                {"user_id": str(u_a), "offered_item_id": str(i_a), "received_item_id": str(i_b)},
                {"user_id": str(u_b), "offered_item_id": str(i_b), "received_item_id": str(i_a)},
                {"user_id": str(u_c), "offered_item_id": str(i_c), "received_item_id": str(i_d)},
                {"user_id": str(u_d), "offered_item_id": str(i_d), "received_item_id": str(i_c)},
            ],
        },
        headers=auth_headers(u_a),
    )
    assert resp.status_code == 400
    assert "disconnected" in resp.json()["detail"].lower()


def test_disconnected_two_plus_three_cycle_rejected(
    client: TestClient,
    mock_ports: dict[str, object],
) -> None:
    eligibility: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    users1, p1 = _make_connected_cycle(2, eligibility)
    _, p2 = _make_connected_cycle(3, eligibility)

    resp = client.post(
        "/api/v1/exchanges/proposals",
        json={"exchange_type": "EXTENDED_CYCLE", "participants": p1 + p2},
        headers=auth_headers(users1[0]),
    )
    assert resp.status_code == 400
    assert "disconnected" in resp.json()["detail"].lower()


def test_invalid_cycles_rejected_duplicates_self_loop_missing_and_mismatched_items(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    alice, bob = sample_users["alice"], sample_users["bob"]
    kb, cam, bike = sample_items["keyboard"], sample_items["camera"], sample_items["bicycle"]

    # 1. Missing participant (only 1 participant -> 422 Pydantic min_length=2)
    r_one = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(cam)}
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_one.status_code == 422

    # 2. Self-exchange (A offers kb and wants kb)
    r_self = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(kb)},
                {"user_id": str(bob), "offered_item_id": str(cam), "received_item_id": str(cam)},
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_self.status_code == 400

    # 3. Duplicate participants
    r_dup_user = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(cam)},
                {"user_id": str(alice), "offered_item_id": str(cam), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_dup_user.status_code == 400

    # 4. Duplicate item IDs
    r_dup_item = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(kb)},
                {"user_id": str(bob), "offered_item_id": str(kb), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_dup_item.status_code == 400

    # 5. Requested item not offered by any participant in the cycle
    r_broken = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(bike)},
                {"user_id": str(bob), "offered_item_id": str(cam), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_broken.status_code == 400

    # 6. Malformed exchange_type mismatch (2 participants marked THREE_PERSON)
    r_type = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "THREE_PERSON",
            "participants": [
                {"user_id": str(alice), "offered_item_id": str(kb), "received_item_id": str(cam)},
                {"user_id": str(bob), "offered_item_id": str(cam), "received_item_id": str(kb)},
            ],
        },
        headers=auth_headers(alice),
    )
    assert r_type.status_code == 400

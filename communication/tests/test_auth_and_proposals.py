"""Phase 1 security & regression tests for Authentication, Authorization, and Proposal Creation."""

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from communication.contracts.mocks import MockItemEligibilityAdapter
from communication.shared.auth import CurrentUser, get_current_user, get_ws_authenticator
from communication.shared.config import Member4Settings, settings, validate_runtime_security
from communication.shared.enums import UserRole
from communication.tests.conftest import auth_headers


def test_dev_auth_is_disabled_by_default_and_production_fails_fast() -> None:
    default_cfg = Member4Settings(_env_file=None)
    assert default_cfg.allow_dev_header_auth is False
    assert default_cfg.environment == "production"

    with pytest.raises(RuntimeError, match="Unsafe configuration"):
        Member4Settings(_env_file=None, environment="production", allow_dev_header_auth=True)

    with pytest.raises(RuntimeError, match="Unsafe configuration"):
        Member4Settings(_env_file=None, environment="staging", allow_dev_header_auth=True)

    # Explicitly permitted in test/development only
    dev_cfg = Member4Settings(_env_file=None, environment="development", allow_dev_header_auth=True)
    validate_runtime_security(dev_cfg)
    assert dev_cfg.allow_dev_header_auth is True


def test_fail_closed_when_dev_auth_disabled(
    client: TestClient,
    sample_users: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "allow_dev_header_auth", False)

    # Even valid dev headers with ADMIN role MUST be rejected (401)
    resp = client.get(
        "/api/v1/exchanges",
        headers=auth_headers(sample_users["admin"], role="ADMIN"),
    )
    assert resp.status_code == 401


def test_missing_and_invalid_credentials_rejected(
    client: TestClient,
    sample_users: dict[str, UUID],
) -> None:
    # Missing credentials
    assert client.get("/api/v1/exchanges").status_code == 401
    # Malformed UUID
    assert client.get("/api/v1/exchanges", headers={"X-User-Id": "not-a-uuid"}).status_code == 401
    # Invalid role
    assert (
        client.get(
            "/api/v1/exchanges",
            headers={"X-User-Id": str(sample_users["alice"]), "X-User-Role": "SUPERROOT"},
        ).status_code
        == 401
    )


def test_trusted_auth_override_ignores_forged_headers_and_blocks_inactive_users(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
) -> None:
    # Simulate Member 2's trusted JWT dependency returning a regular active user (Alice)
    test_app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=sample_users["alice"],
        role=UserRole.USER,
        is_active=True,
    )
    with TestClient(test_app) as c:
        # Forged ADMIN header must NOT grant admin access when trusted auth says USER
        r_admin = c.get(
            "/api/v1/disputes/admin/all",
            headers=auth_headers(sample_users["admin"], role="ADMIN"),
        )
        assert r_admin.status_code == 403

    # Inactive/suspended account must be blocked even with trusted auth
    test_app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        user_id=sample_users["alice"],
        role=UserRole.USER,
        is_active=False,
    )
    with TestClient(test_app) as c:
        assert c.get("/api/v1/exchanges").status_code == 403


def test_proposal_creation_authorization_and_item_ownership_checks(
    client: TestClient,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
    mock_ports: dict[str, object],
) -> None:
    valid_payload = {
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
    }

    # 1. Outsider CANNOT create a proposal on behalf of Alice & Bob -> 403
    r_outsider = client.post(
        "/api/v1/exchanges/proposals",
        json=valid_payload,
        headers=auth_headers(sample_users["outsider"], role="USER"),
    )
    assert r_outsider.status_code == 403

    # 2. Forged item ownership (Alice claiming Bob's camera) -> 400 with generic message
    forged_payload = {
        "exchange_type": "TWO_PERSON",
        "participants": [
            {
                "user_id": str(sample_users["alice"]),
                "offered_item_id": str(sample_items["camera"]),  # Actually Bob's!
                "received_item_id": str(sample_items["keyboard"]),
            },
            {
                "user_id": str(sample_users["bob"]),
                "offered_item_id": str(sample_items["keyboard"]),  # Actually Alice's!
                "received_item_id": str(sample_items["camera"]),
            },
        ],
    }
    r_forged = client.post(
        "/api/v1/exchanges/proposals",
        json=forged_payload,
        headers=auth_headers(sample_users["alice"], role="USER"),
    )
    assert r_forged.status_code == 400
    assert str(sample_items["camera"]) not in r_forged.json()["detail"]

    # 3. Unavailable item rejected via Member 2 ItemEligibilityPort
    eligibility: MockItemEligibilityAdapter = mock_ports["eligibility"]  # type: ignore[assignment]
    eligibility.register_item(sample_items["camera"], sample_users["bob"], is_available=False)
    r_unavail = client.post(
        "/api/v1/exchanges/proposals",
        json=valid_payload,
        headers=auth_headers(sample_users["alice"], role="USER"),
    )
    assert r_unavail.status_code == 400

    # Restore availability and test strict_registry with unknown item
    eligibility.register_item(sample_items["camera"], sample_users["bob"], is_available=True)
    eligibility.strict_registry = True
    unknown_item = uuid4()
    r_unknown = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": "TWO_PERSON",
            "participants": [
                {
                    "user_id": str(sample_users["alice"]),
                    "offered_item_id": str(unknown_item),
                    "received_item_id": str(sample_items["camera"]),
                },
                {
                    "user_id": str(sample_users["bob"]),
                    "offered_item_id": str(sample_items["camera"]),
                    "received_item_id": str(unknown_item),
                },
            ],
        },
        headers=auth_headers(sample_users["alice"], role="USER"),
    )
    assert r_unknown.status_code == 400
    eligibility.strict_registry = False

    # 4. Trusted Member 3 SERVICE principal can submit finalized candidate cycles -> 201
    r_service = client.post(
        "/api/v1/exchanges/proposals",
        json=valid_payload,
        headers=auth_headers(sample_users["matching_service"], role="SERVICE"),
    )
    assert r_service.status_code == 201

    # 5. Legitimate participant can initiate a valid proposal -> 201
    r_user = client.post(
        "/api/v1/exchanges/proposals",
        json=valid_payload,
        headers=auth_headers(sample_users["alice"], role="USER"),
    )
    assert r_user.status_code == 201


def test_ws_authenticator_is_injectable_dependency(
    test_app: FastAPI,
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> None:
    with TestClient(test_app) as c:
        ex_id = c.post(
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
        conv_id = c.post(
            "/api/v1/chat/conversations",
            json={"exchange_id": ex_id},
            headers=auth_headers(sample_users["alice"]),
        ).json()["conversation_id"]

    # Override WS authenticator as Member 2 would in production
    test_app.dependency_overrides[get_ws_authenticator] = lambda: (
        lambda token: CurrentUser(user_id=sample_users["alice"], role=UserRole.USER)
        if token == "trusted-jwt-alice"
        else (_ for _ in ()).throw(ValueError("bad"))
    )
    with TestClient(test_app) as c:
        with c.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token=trusted-jwt-alice") as ws:
            ws.send_json({"message_text": "Authenticated via injectable WS dependency!"})
            event = ws.receive_json()
            assert event["event"] == "chat.message"
            assert event["data"]["sender_id"] == str(sample_users["alice"])


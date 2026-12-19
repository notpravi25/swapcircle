"""Genuine end-to-end Member 2 <-> Member 4 live integration tests (NO Member 2 mocks).

Wires Member 4's routers and services directly to Member 2's real production services:
- Real Supabase JWT verification (`app.core.security.decode_supabase_jwt` + `get_or_sync_user`)
- Real Item eligibility & ownership validation (`app.services.reservation_service.validate_items_eligibility`)
- Real atomic reservations & release (`app.services.reservation_service`)
- Real atomic ownership transfer (`app.services.ownership_service.execute_atomic_ownership_transfer`)
- Real account moderation & immutable audit logs (`app.models.user`, `app.services.audit_service`)
- Real local StorageService (`app.services.storage_service.StorageService`)

Note: Tests run against SQLite (PostgreSQL is not installed in the local test environment).
"""

from __future__ import annotations

import base64
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from io import BytesIO
import json
from pathlib import Path
import sys
import threading
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.websockets import WebSocketDisconnect

# Ensure `backend/app` is importable the same way unified `uvicorn app.main:app --app-dir backend` runs
BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if BACKEND_DIR not in sys.path:
    sys.path.append(BACKEND_DIR)

from app.core.config import get_settings as get_m2_settings
from app.core.rate_limit import rate_limiter as m2_rate_limiter
from app.core.enums import (
    AccountStatus as M2AccountStatus,
    AvailabilityStatus as M2AvailabilityStatus,
    EmailVerificationStatus as M2EmailVerificationStatus,
    ExchangeStatus as M2ExchangeStatus,
    ItemCategory as M2ItemCategory,
    ItemCondition as M2ItemCondition,
    ReservationStatus as M2ReservationStatus,
    UserRole as M2UserRole,
    VerificationStatus as M2VerificationStatus,
)
from app.database.base import Base as M2Base
from app.database.connection import get_db as m2_get_db
from app.main import app as unified_app
from app.models.admin import AdminAuditLog as M2AdminAuditLog
from app.models.exchange import (
    ExchangeCycle as M2ExchangeCycle,
    ItemOwnershipHistory as M2ItemOwnershipHistory,
    Reservation as M2Reservation,
)
from app.models.item import Item as M2Item
from app.models.user import User as M2User
from app.services.storage_service import StorageService as M2StorageService

from communication.contracts.mocks import get_ownership_transfer_port
from communication.contracts.ports import ItemReservationSpec, ItemTransferSpec, OwnershipTransferResult
from communication.exchange_lifecycle.models import ExchangeCycle as M4ExchangeCycle
from communication.exchange_lifecycle.models import ExchangeExternalOperation
from communication.integrations.member2_bridge import (
    Member2OwnershipTransferAdapter,
    Member2ReservationAdapter,
    wire_member2_into_member4,
)
from communication.shared.database import Base as M4Base, get_db as m4_get_db
from communication.shared.enums import (
    DisputeCategory,
    DisputeStatus,
    ExchangeStatus,
    ExchangeType,
    ExternalOperationStatus,
    ExternalOperationType,
    MisconductAction,
    ReservationState,
)

TEST_JWT_SECRET = "live-m2-m4-integration-jwt-secret-key-32-bytes!"


def _make_supabase_jwt(
    auth_sub: str,
    *,
    expired: bool = False,
    secret: str = TEST_JWT_SECRET,
) -> str:
    now = datetime.now(timezone.utc)
    exp = now - timedelta(minutes=10) if expired else now + timedelta(hours=1)
    payload: dict[str, object] = {
        "sub": auth_sub,
        "aud": "authenticated",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "email": f"{auth_sub}@swapcircle.test",
        "email_confirmed_at": now.isoformat(),
        "user_metadata": {"display_name": auth_sub, "email_verified": True},
    }
    header_b64 = (
        base64.urlsafe_b64encode(
            json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    payload_b64 = (
        base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig_b64 = (
        base64.urlsafe_b64encode(
            hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{header_b64}.{payload_b64}.{sig_b64}"


def _jwt_headers(auth_sub: str, *, expired: bool = False, secret: str = TEST_JWT_SECRET) -> dict[str, str]:
    return {"Authorization": f"Bearer {_make_supabase_jwt(auth_sub, expired=expired, secret=secret)}"}


def _make_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(40, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def live_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[dict[str, object], None, None]:
    """Spin up real Member 2 + Member 4 SQLite databases wired together with ZERO Member 2 mocks."""
    m2_db_file = tmp_path / "m2_live.db"
    m4_db_file = tmp_path / "m4_live.db"
    storage_dir = tmp_path / "m2_storage"

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{m2_db_file.as_posix()}")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    get_m2_settings.cache_clear()

    m2_engine = create_engine(
        f"sqlite:///{m2_db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    m4_engine = create_engine(
        f"sqlite:///{m4_db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    for eng in (m2_engine, m4_engine):
        @event.listens_for(eng, "connect")
        def _sqlite_pragmas(dbapi_conn, _rec):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.close()

    M2Base.metadata.create_all(bind=m2_engine)
    M4Base.metadata.create_all(bind=m4_engine)

    M2SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=m2_engine)
    M4SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=m4_engine)
    real_storage = M2StorageService()

    # Seed real Member 2 users & items with valid UUID primary keys
    users: dict[str, dict[str, str]] = {}
    items: dict[str, str] = {}

    db = M2SessionLocal()
    try:
        for key, display_name, role, acc_status in [
            ("admin", "Platform Admin", M2UserRole.ADMIN.value, M2AccountStatus.ACTIVE.value),
            ("alice", "Alice", M2UserRole.USER.value, M2AccountStatus.ACTIVE.value),
            ("bob", "Bob", M2UserRole.USER.value, M2AccountStatus.ACTIVE.value),
            ("charlie", "Charlie", M2UserRole.USER.value, M2AccountStatus.ACTIVE.value),
            ("dave", "Dave", M2UserRole.USER.value, M2AccountStatus.ACTIVE.value),
            ("eve", "Eve", M2UserRole.USER.value, M2AccountStatus.ACTIVE.value),
            ("suspended", "Suspended Sam", M2UserRole.USER.value, M2AccountStatus.SUSPENDED.value),
        ]:
            uid = str(uuid4())
            auth_sub = f"auth-{key}-{uid[:8]}"
            db.add(
                M2User(
                    user_id=uid,
                    auth_user_id=auth_sub,
                    display_name=display_name,
                    role=role,
                    account_status=acc_status,
                    verification_status=M2EmailVerificationStatus.VERIFIED.value,
                )
            )
            users[key] = {"user_id": uid, "auth_sub": auth_sub}
        db.flush()

        for item_key, owner_key, name, avail, verif in [
            ("alice_cam", "alice", "Vintage Camera", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("bob_bike", "bob", "City Bicycle", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("charlie_guitar", "charlie", "Acoustic Guitar", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("dave_lamp", "dave", "Desk Lamp", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("eve_books", "eve", "Sci-Fi Box Set", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("alice_unverified", "alice", "Pending Watch", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.PENDING.value),
            ("bob_unavailable", "bob", "Paused Keyboard", M2AvailabilityStatus.UNAVAILABLE.value, M2VerificationStatus.VERIFIED.value),
            ("suspended_item", "suspended", "Suspended Speaker", M2AvailabilityStatus.AVAILABLE.value, M2VerificationStatus.VERIFIED.value),
        ]:
            iid = str(uuid4())
            db.add(
                M2Item(
                    item_id=iid,
                    owner_id=users[owner_key]["user_id"],
                    item_name=name,
                    category_id=M2ItemCategory.OTHER.value,
                    description=f"Real Member 2 listing for {name}",
                    condition=M2ItemCondition.GOOD.value,
                    availability_status=avail,
                    verification_status=verif,
                )
            )
            items[item_key] = iid
        db.commit()
    finally:
        db.close()

    def _override_m2_db() -> Generator[Session, None, None]:
        s = M2SessionLocal()
        try:
            yield s
        finally:
            s.close()

    def _override_m4_db() -> Generator[Session, None, None]:
        s = M4SessionLocal()
        try:
            yield s
        finally:
            s.close()

    saved_overrides = dict(unified_app.dependency_overrides)
    unified_app.dependency_overrides[m2_get_db] = _override_m2_db
    unified_app.dependency_overrides[m4_get_db] = _override_m4_db
    wire_member2_into_member4(
        unified_app,
        m2_session_factory=M2SessionLocal,
        m2_storage=real_storage,
    )

    m2_rate_limiter.reset()
    try:
        with TestClient(unified_app) as client:
            yield {
                "client": client,
                "users": users,
                "items": items,
                "m2_session_factory": M2SessionLocal,
                "m4_session_factory": M4SessionLocal,
                "storage_dir": storage_dir,
            }
    finally:
        m2_rate_limiter.reset()
        unified_app.dependency_overrides.clear()
        unified_app.dependency_overrides.update(saved_overrides)
        m2_engine.dispose()
        m4_engine.dispose()
        get_m2_settings.cache_clear()


def _create_three_way_proposal(
    client: TestClient,
    users: dict[str, dict[str, str]],
    items: dict[str, str],
    *,
    deadline: datetime | None = None,
) -> dict:
    payload: dict[str, object] = {
        "exchange_type": ExchangeType.THREE_PERSON.value,
        "participants": [
            {
                "user_id": users["alice"]["user_id"],
                "offered_item_id": items["alice_cam"],
                "received_item_id": items["charlie_guitar"],
            },
            {
                "user_id": users["bob"]["user_id"],
                "offered_item_id": items["bob_bike"],
                "received_item_id": items["alice_cam"],
            },
            {
                "user_id": users["charlie"]["user_id"],
                "offered_item_id": items["charlie_guitar"],
                "received_item_id": items["bob_bike"],
            },
        ],
    }
    if deadline is not None:
        payload["confirmation_deadline"] = deadline.isoformat()

    resp = client.post(
        "/api/v1/exchanges/proposals",
        json=payload,
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _advance_to_ready_for_handover(
    client: TestClient,
    ex_id: str,
    participant_keys: list[str],
    users: dict[str, dict[str, str]],
) -> dict:
    for key in participant_keys:
        r = client.post(
            f"/api/v1/exchanges/{ex_id}/accept",
            headers=_jwt_headers(users[key]["auth_sub"]),
        )
        assert r.status_code == 200, r.text
    last = None
    for key in participant_keys:
        last = client.post(
            f"/api/v1/exchanges/{ex_id}/confirm-availability",
            headers=_jwt_headers(users[key]["auth_sub"]),
        )
        assert last.status_code == 200, last.text
    assert last is not None
    return last.json()


# ---------------------------------------------------------------------------
# 1. Authentication, Active-User Validation, RBAC & WebSocket JWT Security
# ---------------------------------------------------------------------------


def test_live_auth_active_user_rbac_and_websocket_jwt(live_env: dict[str, object]) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]

    # Missing, forged, and expired JWTs are rejected with 401
    assert client.get("/api/v1/exchanges").status_code == 401
    assert (
        client.get(
            "/api/v1/exchanges",
            headers=_jwt_headers(users["alice"]["auth_sub"], secret="wrong-secret-key-at-least-32-bytes!"),
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/exchanges",
            headers=_jwt_headers(users["alice"]["auth_sub"], expired=True),
        ).status_code
        == 401
    )

    # Suspended Member 2 user with a valid JWT is blocked by Member 4 active-user enforcement
    suspended_resp = client.get(
        "/api/v1/exchanges",
        headers=_jwt_headers(users["suspended"]["auth_sub"]),
    )
    assert suspended_resp.status_code == 403

    # Regular user cannot forge admin role via headers to access admin endpoints
    forged_admin_headers = {
        **_jwt_headers(users["alice"]["auth_sub"]),
        "X-User-Role": "ADMIN",
        "X-User-Id": users["admin"]["user_id"],
    }
    assert client.get("/api/v1/disputes/admin/all", headers=forged_admin_headers).status_code == 403
    # Real Member 2 admin JWT succeeds
    assert (
        client.get(
            "/api/v1/disputes/admin/all",
            headers=_jwt_headers(users["admin"]["auth_sub"]),
        ).status_code
        == 200
    )

    # Non-participant cannot read or accept another user's exchange
    exchange = _create_three_way_proposal(client, users, items)
    ex_id = exchange["exchange_id"]
    assert (
        client.get(
            f"/api/v1/exchanges/{ex_id}",
            headers=_jwt_headers(users["dave"]["auth_sub"]),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/exchanges/{ex_id}/accept",
            headers=_jwt_headers(users["dave"]["auth_sub"]),
        ).status_code
        == 403
    )

    # Optional-auth endpoint uses Member 2 JWT (anonymous hides cancelled_exchanges; self reveals it)
    anon_impact = client.get(f"/api/v1/history/impact/users/{users['alice']['user_id']}").json()
    assert anon_impact["cancelled_exchanges"] is None
    self_impact = client.get(
        f"/api/v1/history/impact/users/{users['alice']['user_id']}",
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    ).json()
    assert self_impact["cancelled_exchanges"] == 0

    # WebSocket chat verifies Member 2 real JWT & rejects invalid/expired/suspended/non-participant sockets
    conv = client.post(
        "/api/v1/chat/conversations",
        json={"exchange_id": ex_id},
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert conv.status_code == 201, conv.text
    conv_id = conv.json()["conversation_id"]

    # Invalid JWT rejected with 1008
    with pytest.raises(WebSocketDisconnect) as exc_invalid:
        with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token=not-a-valid-jwt"):
            pass
    assert exc_invalid.value.code == 1008

    # Suspended user JWT rejected with 1008
    suspended_jwt = _make_supabase_jwt(users["suspended"]["auth_sub"])
    with pytest.raises(WebSocketDisconnect) as exc_susp:
        with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token={suspended_jwt}"):
            pass
    assert exc_susp.value.code == 1008

    # Non-participant valid Member 2 JWT rejected with 1008
    dave_jwt = _make_supabase_jwt(users["dave"]["auth_sub"])
    with pytest.raises(WebSocketDisconnect) as exc_nonpart:
        with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token={dave_jwt}"):
            pass
    assert exc_nonpart.value.code == 1008

    # Valid participant Member 2 JWT connects and sends/receives real-time messages
    alice_jwt = _make_supabase_jwt(users["alice"]["auth_sub"])
    bob_jwt = _make_supabase_jwt(users["bob"]["auth_sub"])
    with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token={alice_jwt}") as ws_a:
        with client.websocket_connect(f"/api/v1/chat/ws/{conv_id}?token={bob_jwt}") as ws_b:
            ws_a.send_json({"message_text": "Hello from real M2 JWT!"})
            msg_a = ws_a.receive_json()
            msg_b = ws_b.receive_json()
            assert msg_a["event"] == "chat.message"
            assert msg_b["data"]["sender_id"] == users["alice"]["user_id"]
            assert msg_b["data"]["message_text"] == "Hello from real M2 JWT!"


# ---------------------------------------------------------------------------
# 2. Real Member 2 Item Ownership, Verification & Availability Checks
# ---------------------------------------------------------------------------


def test_live_item_eligibility_ownership_verification_and_availability(
    live_env: dict[str, object],
) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]

    # Forged ownership: Alice claims Bob's bike as her offered item -> 400
    forged_owner = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {
                    "user_id": users["alice"]["user_id"],
                    "offered_item_id": items["bob_bike"],
                    "received_item_id": items["alice_cam"],
                },
                {
                    "user_id": users["bob"]["user_id"],
                    "offered_item_id": items["alice_cam"],
                    "received_item_id": items["bob_bike"],
                },
            ],
        },
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert forged_owner.status_code == 400

    # Unverified Member 2 item rejected -> 400
    unverified = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {
                    "user_id": users["alice"]["user_id"],
                    "offered_item_id": items["alice_unverified"],
                    "received_item_id": items["bob_bike"],
                },
                {
                    "user_id": users["bob"]["user_id"],
                    "offered_item_id": items["bob_bike"],
                    "received_item_id": items["alice_unverified"],
                },
            ],
        },
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert unverified.status_code == 400

    # Unavailable Member 2 item rejected -> 400
    unavailable = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {
                    "user_id": users["alice"]["user_id"],
                    "offered_item_id": items["alice_cam"],
                    "received_item_id": items["bob_unavailable"],
                },
                {
                    "user_id": users["bob"]["user_id"],
                    "offered_item_id": items["bob_unavailable"],
                    "received_item_id": items["alice_cam"],
                },
            ],
        },
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert unavailable.status_code == 400

    # Suspended Member 2 user's item rejected -> 400
    suspended_owner = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {
                    "user_id": users["alice"]["user_id"],
                    "offered_item_id": items["alice_cam"],
                    "received_item_id": items["suspended_item"],
                },
                {
                    "user_id": users["suspended"]["user_id"],
                    "offered_item_id": items["suspended_item"],
                    "received_item_id": items["alice_cam"],
                },
            ],
        },
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert suspended_owner.status_code == 400

    # Legitimate 3-person cycle with verified, available, accurately owned items succeeds
    created = _create_three_way_proposal(client, users, items)
    assert created["exchange_status"] == ExchangeStatus.AWAITING_ACCEPTANCE.value


# ---------------------------------------------------------------------------
# 3. Real Atomic Reservations, Conflicts, Duplicate Idempotency & Concurrency
# ---------------------------------------------------------------------------


def test_live_atomic_reservation_conflict_duplicate_and_concurrency(
    live_env: dict[str, object],
) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]
    M2SessionLocal: sessionmaker = live_env["m2_session_factory"]  # type: ignore[assignment]

    # Cycle 1 (Alice, Bob, Charlie) reserves via Member 2's real ReservationService
    ex1 = _create_three_way_proposal(client, users, items)
    ex1_id = ex1["exchange_id"]

    # Create competing Cycle 2 (Bob + Dave sharing bob_bike) BEFORE Cycle 1 reserves
    ex2_resp = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {
                    "user_id": users["bob"]["user_id"],
                    "offered_item_id": items["bob_bike"],
                    "received_item_id": items["dave_lamp"],
                },
                {
                    "user_id": users["dave"]["user_id"],
                    "offered_item_id": items["dave_lamp"],
                    "received_item_id": items["bob_bike"],
                },
            ],
        },
        headers=_jwt_headers(users["bob"]["auth_sub"]),
    )
    assert ex2_resp.status_code == 201, ex2_resp.text
    ex2_id = ex2_resp.json()["exchange_id"]

    # Cycle 1 completes acceptance + availability confirmation -> real Member 2 reservations created!
    ex1_ready = _advance_to_ready_for_handover(client, ex1_id, ["alice", "bob", "charlie"], users)
    assert ex1_ready["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value
    assert ex1_ready["reservation_status"] == ReservationState.ACTIVE.value
    assert len(ex1_ready["reservation_ids"]) == 3

    # Verify directly in Member 2's real database
    db = M2SessionLocal()
    try:
        m2_res = (
            db.query(M2Reservation)
            .filter(
                M2Reservation.exchange_id == ex1_id,
                M2Reservation.reservation_status == M2ReservationStatus.ACTIVE.value,
            )
            .all()
        )
        assert len(m2_res) == 3
        m2_ex1 = db.query(M2ExchangeCycle).filter(M2ExchangeCycle.exchange_id == ex1_id).first()
        assert m2_ex1 is not None
        assert m2_ex1.exchange_status == M2ExchangeStatus.RESERVED.value
    finally:
        db.close()

    # Duplicate/idempotent reserve_items call returns exact same active reservation IDs
    adapter = Member2ReservationAdapter(session_factory=M2SessionLocal)
    dup_res = adapter.reserve_items(
        exchange_id=UUID(ex1_id),
        items=[
            ItemReservationSpec(item_id=UUID(items["alice_cam"]), owner_id=UUID(users["alice"]["user_id"])),
            ItemReservationSpec(item_id=UUID(items["bob_bike"]), owner_id=UUID(users["bob"]["user_id"])),
            ItemReservationSpec(item_id=UUID(items["charlie_guitar"]), owner_id=UUID(users["charlie"]["user_id"])),
        ],
    )
    assert dup_res.success is True
    assert set(str(r) for r in dup_res.reservation_ids) == set(ex1_ready["reservation_ids"])

    # Cycle 2 tries to reserve overlapping bob_bike -> Member 2 enforces 409 RESERVATION_CONFLICT!
    assert client.post(f"/api/v1/exchanges/{ex2_id}/accept", headers=_jwt_headers(users["bob"]["auth_sub"])).status_code == 200
    assert client.post(f"/api/v1/exchanges/{ex2_id}/accept", headers=_jwt_headers(users["dave"]["auth_sub"])).status_code == 200
    assert client.post(f"/api/v1/exchanges/{ex2_id}/confirm-availability", headers=_jwt_headers(users["bob"]["auth_sub"])).status_code == 200
    conflict_resp = client.post(
        f"/api/v1/exchanges/{ex2_id}/confirm-availability",
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    )
    assert conflict_resp.status_code == 409
    ex2_state = client.get(f"/api/v1/exchanges/{ex2_id}", headers=_jwt_headers(users["bob"]["auth_sub"])).json()
    assert ex2_state["exchange_status"] == ExchangeStatus.AWAITING_OWNER_CONFIRMATION.value
    assert ex2_state["reservation_status"] == ReservationState.CONFLICT.value

    # Cancel Cycle 1 -> Member 2 releases real reservations -> Cycle 2 retry now succeeds!
    cancel_ex1 = client.post(
        f"/api/v1/exchanges/{ex1_id}/cancel",
        json={"reason": "Schedule changed"},
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert cancel_ex1.status_code == 200
    assert cancel_ex1.json()["exchange_status"] == ExchangeStatus.CANCELLED.value

    retry_ex2 = client.post(
        f"/api/v1/exchanges/{ex2_id}/retry-reservation",
        headers=_jwt_headers(users["bob"]["auth_sub"]),
    )
    assert retry_ex2.status_code == 200, retry_ex2.text
    assert retry_ex2.json()["exchange_status"] == ExchangeStatus.READY_FOR_HANDOVER.value
    assert retry_ex2.json()["reservation_status"] == ReservationState.ACTIVE.value

    # Cancel Cycle 2 so items are free for a true multi-threaded concurrency race test
    assert (
        client.post(
            f"/api/v1/exchanges/{ex2_id}/cancel",
            json={"reason": "Free for concurrency test"},
            headers=_jwt_headers(users["bob"]["auth_sub"]),
        ).status_code
        == 200
    )

    # True multi-threaded concurrent reservation race on shared item (dave_lamp)
    c1 = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {"user_id": users["dave"]["user_id"], "offered_item_id": items["dave_lamp"], "received_item_id": items["alice_cam"]},
                {"user_id": users["alice"]["user_id"], "offered_item_id": items["alice_cam"], "received_item_id": items["dave_lamp"]},
            ],
        },
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    ).json()["exchange_id"]
    c2 = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {"user_id": users["dave"]["user_id"], "offered_item_id": items["dave_lamp"], "received_item_id": items["eve_books"]},
                {"user_id": users["eve"]["user_id"], "offered_item_id": items["eve_books"], "received_item_id": items["dave_lamp"]},
            ],
        },
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    ).json()["exchange_id"]

    # Bring both competing cycles to 1 confirmation away from reservation
    for cid, other_key in [(c1, "alice"), (c2, "eve")]:
        assert client.post(f"/api/v1/exchanges/{cid}/accept", headers=_jwt_headers(users["dave"]["auth_sub"])).status_code == 200
        assert client.post(f"/api/v1/exchanges/{cid}/accept", headers=_jwt_headers(users[other_key]["auth_sub"])).status_code == 200
        assert client.post(f"/api/v1/exchanges/{cid}/confirm-availability", headers=_jwt_headers(users["dave"]["auth_sub"])).status_code == 200

    barrier = threading.Barrier(2)

    def _fire_final_confirm(cid: str, user_key: str) -> int:
        barrier.wait()
        r = client.post(
            f"/api/v1/exchanges/{cid}/confirm-availability",
            headers=_jwt_headers(users[user_key]["auth_sub"]),
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_fire_final_confirm, c1, "alice")
        f2 = pool.submit(_fire_final_confirm, c2, "eve")
        statuses = sorted([f1.result(), f2.result()])

    assert statuses == [200, 409]

    # Verify Member 2's DB has EXACTLY ONE active reservation for dave_lamp
    db = M2SessionLocal()
    try:
        active_lamp = (
            db.query(M2Reservation)
            .filter(
                M2Reservation.item_id == items["dave_lamp"],
                M2Reservation.reservation_status == M2ReservationStatus.ACTIVE.value,
            )
            .all()
        )
        assert len(active_lamp) == 1
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 4. Cancellation (Pre/Post Handover) & Expiry Reservation Release
# ---------------------------------------------------------------------------


def test_live_cancellation_and_expiry_release_real_reservations(
    live_env: dict[str, object],
) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]
    M2SessionLocal: sessionmaker = live_env["m2_session_factory"]  # type: ignore[assignment]
    M4SessionLocal: sessionmaker = live_env["m4_session_factory"]  # type: ignore[assignment]

    # Part A: Admin expiry after confirmation_deadline releases real Member 2 reservations as EXPIRED
    ex_exp = _create_three_way_proposal(client, users, items)
    ex_exp_id = ex_exp["exchange_id"]
    _advance_to_ready_for_handover(client, ex_exp_id, ["alice", "bob", "charlie"], users)

    # Premature expiry rejected before deadline
    premature = client.post(
        f"/api/v1/exchanges/{ex_exp_id}/expire",
        json={"reason": "Too early"},
        headers=_jwt_headers(users["admin"]["auth_sub"]),
    )
    assert premature.status_code == 400

    # Non-admin cannot trigger expiry
    assert (
        client.post(
            f"/api/v1/exchanges/{ex_exp_id}/expire",
            json={"reason": "Unauthorized"},
            headers=_jwt_headers(users["alice"]["auth_sub"]),
        ).status_code
        == 403
    )

    # Backdate deadline past now and trigger real admin expiry
    m4_db = M4SessionLocal()
    try:
        row = m4_db.scalar(select(M4ExchangeCycle).where(M4ExchangeCycle.exchange_id == UUID(ex_exp_id)))
        assert row is not None
        row.confirmation_deadline = datetime.now(timezone.utc) - timedelta(minutes=5)
        m4_db.commit()
    finally:
        m4_db.close()

    expired = client.post(
        f"/api/v1/exchanges/{ex_exp_id}/expire",
        json={"reason": "Reservation window elapsed"},
        headers=_jwt_headers(users["admin"]["auth_sub"]),
    )
    assert expired.status_code == 200, expired.text
    assert expired.json()["exchange_status"] == ExchangeStatus.EXPIRED.value
    assert expired.json()["reservation_status"] == ReservationState.EXPIRED.value

    m2_db = M2SessionLocal()
    try:
        m2_rows = m2_db.query(M2Reservation).filter(M2Reservation.exchange_id == ex_exp_id).all()
        assert len(m2_rows) == 3
        assert all(r.reservation_status == M2ReservationStatus.EXPIRED.value for r in m2_rows)
        m2_ex = m2_db.query(M2ExchangeCycle).filter(M2ExchangeCycle.exchange_id == ex_exp_id).first()
        assert m2_ex is not None and m2_ex.exchange_status == M2ExchangeStatus.EXPIRED.value
    finally:
        m2_db.close()

    # Idempotent retry of release_reservations on already-expired exchange succeeds safely
    adapter = Member2ReservationAdapter(session_factory=M2SessionLocal)
    idemp_rel = adapter.release_reservations(UUID(ex_exp_id), reason="expired: retry")
    assert idemp_rel.success is True
    assert idemp_rel.state == ReservationState.EXPIRED

    # Part B: Cancellation AFTER handover starts must NOT release real Member 2 reservations!
    ex_hand = _create_three_way_proposal(client, users, items)
    ex_hand_id = ex_hand["exchange_id"]
    _advance_to_ready_for_handover(client, ex_hand_id, ["alice", "bob", "charlie"], users)
    assert (
        client.post(
            f"/api/v1/exchanges/{ex_hand_id}/initiate-handover",
            headers=_jwt_headers(users["alice"]["auth_sub"]),
        ).status_code
        == 200
    )

    mid_cancel = client.post(
        f"/api/v1/exchanges/{ex_hand_id}/cancel",
        json={"reason": "Changed my mind mid-handover"},
        headers=_jwt_headers(users["bob"]["auth_sub"]),
    )
    assert mid_cancel.status_code == 200
    assert mid_cancel.json()["exchange_status"] == ExchangeStatus.DISPUTED.value
    assert mid_cancel.json()["reservation_status"] == ReservationState.HELD_FOR_DISPUTE.value

    # Verify directly in Member 2's DB that all 3 reservations remain ACTIVE (held safely!)
    m2_db = M2SessionLocal()
    try:
        held = m2_db.query(M2Reservation).filter(M2Reservation.exchange_id == ex_hand_id).all()
        assert len(held) == 3
        assert all(r.reservation_status == M2ReservationStatus.ACTIVE.value for r in held)
    finally:
        m2_db.close()


# ---------------------------------------------------------------------------
# 5. Atomic Ownership Transfer, No Auto-Relist, Duplicate Block & Failure Rollback
# ---------------------------------------------------------------------------


def test_live_atomic_ownership_transfer_no_auto_relist_and_failure_safety(
    live_env: dict[str, object],
) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]
    M2SessionLocal: sessionmaker = live_env["m2_session_factory"]  # type: ignore[assignment]

    ex = _create_three_way_proposal(client, users, items)
    ex_id = ex["exchange_id"]
    _advance_to_ready_for_handover(client, ex_id, ["alice", "bob", "charlie"], users)
    assert (
        client.post(
            f"/api/v1/exchanges/{ex_id}/initiate-handover",
            headers=_jwt_headers(users["alice"]["auth_sub"]),
        ).status_code
        == 200
    )

    # Confirm handover for all 3, but receipt for only 2 -> completion MUST be blocked!
    for key in ("alice", "bob", "charlie"):
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200
    for key in ("alice", "bob"):
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200

    blocked = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert blocked.status_code == 400

    # Confirm final receipt -> real Member 2 atomic ownership transfer runs!
    assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=_jwt_headers(users["charlie"]["auth_sub"])).status_code == 200
    done = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert done.status_code == 200, done.text
    assert done.json()["exchange_status"] == ExchangeStatus.COMPLETED.value
    assert done.json()["completion_processed"] is True

    # Verify directly in Member 2's real DB:
    # 1) Originals frozen as 'exchanged'
    # 2) 3 immutable ItemOwnershipHistory rows with exact cycle edges
    # 3) 3 new receiver-owned Item rows with availability_status='unavailable' (NO auto-relist!)
    # 4) All reservations & M2 exchange marked 'completed'
    m2_db = M2SessionLocal()
    try:
        orig_ids = [items["alice_cam"], items["bob_bike"], items["charlie_guitar"]]
        originals = m2_db.query(M2Item).filter(M2Item.item_id.in_(orig_ids)).all()
        assert len(originals) == 3
        assert all(i.availability_status == M2AvailabilityStatus.EXCHANGED.value for i in originals)

        history = (
            m2_db.query(M2ItemOwnershipHistory)
            .filter(M2ItemOwnershipHistory.exchange_id == ex_id)
            .all()
        )
        assert len(history) == 3
        edges = {(h.item_id, h.previous_owner_id, h.new_owner_id) for h in history}
        assert edges == {
            (items["alice_cam"], users["alice"]["user_id"], users["bob"]["user_id"]),
            (items["bob_bike"], users["bob"]["user_id"], users["charlie"]["user_id"]),
            (items["charlie_guitar"], users["charlie"]["user_id"], users["alice"]["user_id"]),
        }

        new_items = m2_db.query(M2Item).filter(M2Item.parent_item_id.in_(orig_ids)).all()
        assert len(new_items) == 3
        assert all(ni.availability_status == M2AvailabilityStatus.UNAVAILABLE.value for ni in new_items)
        new_owner_by_parent = {ni.parent_item_id: ni.owner_id for ni in new_items}
        assert new_owner_by_parent == {
            items["alice_cam"]: users["bob"]["user_id"],
            items["bob_bike"]: users["charlie"]["user_id"],
            items["charlie_guitar"]: users["alice"]["user_id"],
        }

        m2_res = m2_db.query(M2Reservation).filter(M2Reservation.exchange_id == ex_id).all()
        assert all(r.reservation_status == M2ReservationStatus.COMPLETED.value for r in m2_res)
        m2_ex = m2_db.query(M2ExchangeCycle).filter(M2ExchangeCycle.exchange_id == ex_id).first()
        assert m2_ex is not None and m2_ex.exchange_status == M2ExchangeStatus.COMPLETED.value
    finally:
        m2_db.close()

    # Duplicate completion attempt is rejected (409) without double-transferring
    dup = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["bob"]["auth_sub"]),
    )
    assert dup.status_code == 409

    # Failed ownership transfer rollback safety: mutate owner in Member 2 DB before transfer
    ex_fail = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {"user_id": users["dave"]["user_id"], "offered_item_id": items["dave_lamp"], "received_item_id": items["eve_books"]},
                {"user_id": users["eve"]["user_id"], "offered_item_id": items["eve_books"], "received_item_id": items["dave_lamp"]},
            ],
        },
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    ).json()["exchange_id"]
    _advance_to_ready_for_handover(client, ex_fail, ["dave", "eve"], users)
    assert client.post(f"/api/v1/exchanges/{ex_fail}/initiate-handover", headers=_jwt_headers(users["dave"]["auth_sub"])).status_code == 200
    for key in ("dave", "eve"):
        assert client.post(f"/api/v1/exchanges/{ex_fail}/confirm-handover", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200
        assert client.post(f"/api/v1/exchanges/{ex_fail}/confirm-receipt", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200

    # Corrupt owner_id on eve_books in Member 2 DB so execute_atomic_ownership_transfer fails mid-loop
    m2_db = M2SessionLocal()
    try:
        eve_item = m2_db.query(M2Item).filter(M2Item.item_id == items["eve_books"]).first()
        assert eve_item is not None
        eve_item.owner_id = users["alice"]["user_id"]
        m2_db.commit()
    finally:
        m2_db.close()

    fail_resp = client.post(
        f"/api/v1/exchanges/{ex_fail}/complete",
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    )
    assert fail_resp.status_code == 502

    # Member 4 stays HANDOVER_IN_PROGRESS (NOT COMPLETED) and Member 2 rolled back completely
    m4_fail_state = client.get(f"/api/v1/exchanges/{ex_fail}", headers=_jwt_headers(users["dave"]["auth_sub"])).json()
    assert m4_fail_state["exchange_status"] == ExchangeStatus.HANDOVER_IN_PROGRESS.value
    assert m4_fail_state["completion_processed"] is False

    m2_db = M2SessionLocal()
    try:
        assert (
            m2_db.query(M2ItemOwnershipHistory)
            .filter(M2ItemOwnershipHistory.exchange_id == ex_fail)
            .count()
            == 0
        )
        dave_item = m2_db.query(M2Item).filter(M2Item.item_id == items["dave_lamp"]).first()
        assert dave_item is not None and dave_item.availability_status == M2AvailabilityStatus.AVAILABLE.value
    finally:
        m2_db.close()


# ---------------------------------------------------------------------------
# 6. Ambiguous External Operation Tracking & Durable Recovery
# ---------------------------------------------------------------------------


def test_live_ambiguous_external_operation_recovery(live_env: dict[str, object]) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]
    M2SessionLocal: sessionmaker = live_env["m2_session_factory"]  # type: ignore[assignment]
    M4SessionLocal: sessionmaker = live_env["m4_session_factory"]  # type: ignore[assignment]

    ex_id = client.post(
        "/api/v1/exchanges/proposals",
        json={
            "exchange_type": ExchangeType.TWO_PERSON.value,
            "participants": [
                {"user_id": users["dave"]["user_id"], "offered_item_id": items["dave_lamp"], "received_item_id": items["eve_books"]},
                {"user_id": users["eve"]["user_id"], "offered_item_id": items["eve_books"], "received_item_id": items["dave_lamp"]},
            ],
        },
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    ).json()["exchange_id"]
    _advance_to_ready_for_handover(client, ex_id, ["dave", "eve"], users)
    assert client.post(f"/api/v1/exchanges/{ex_id}/initiate-handover", headers=_jwt_headers(users["dave"]["auth_sub"])).status_code == 200
    for key in ("dave", "eve"):
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-handover", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200
        assert client.post(f"/api/v1/exchanges/{ex_id}/confirm-receipt", headers=_jwt_headers(users[key]["auth_sub"])).status_code == 200

    real_adapter = Member2OwnershipTransferAdapter(session_factory=M2SessionLocal)
    call_count = 0

    class _TimeoutOnceWrapper:
        def transfer_ownership(
            self,
            exchange_id: UUID,
            transfers: list[ItemTransferSpec],
            idempotency_key: str | None = None,
        ) -> OwnershipTransferResult:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # Simulate real Member 2 transfer committing, then network timeout returning ambiguous
                real_adapter.transfer_ownership(exchange_id, transfers, idempotency_key=idempotency_key)
                raise TimeoutError("Simulated connection drop after Member 2 commit")
            return real_adapter.transfer_ownership(exchange_id, transfers, idempotency_key=idempotency_key)

    unified_app.dependency_overrides[get_ownership_transfer_port] = lambda: _TimeoutOnceWrapper()

    # 1. First completion hits simulated timeout -> 502, op marked AMBIGUOUS, M4 stays HANDOVER_IN_PROGRESS
    first = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    )
    assert first.status_code == 502
    assert call_count == 1

    # 2. Blind retry MUST be blocked (502 ExternalServiceError) without calling Member 2 a second time!
    blind_retry = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["eve"]["auth_sub"]),
    )
    assert blind_retry.status_code == 502
    assert call_count == 1

    # 3. Reconcile durable operation record (operator verified Member 2 already completed) -> mark SUCCEEDED
    m4_db = M4SessionLocal()
    try:
        op = m4_db.scalar(
            select(ExchangeExternalOperation).where(
                ExchangeExternalOperation.exchange_id == UUID(ex_id),
                ExchangeExternalOperation.operation_type
                == ExternalOperationType.OWNERSHIP_TRANSFER.value,
            )
        )
        assert op is not None
        assert op.status == ExternalOperationStatus.AMBIGUOUS.value
        op.status = ExternalOperationStatus.SUCCEEDED.value
        op.result_payload = {
            "transferred_item_ids": [items["dave_lamp"], items["eve_books"]],
            "auto_relisted": False,
        }
        m4_db.commit()
    finally:
        m4_db.close()

    # 4. Retry now finishes Member 4 cleanly to COMPLETED WITHOUT invoking Member 2 again!
    recovered = client.post(
        f"/api/v1/exchanges/{ex_id}/complete",
        headers=_jwt_headers(users["dave"]["auth_sub"]),
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["exchange_status"] == ExchangeStatus.COMPLETED.value
    assert call_count == 1  # Zero duplicate calls to Member 2!


# ---------------------------------------------------------------------------
# 7. Real Moderation, Evidence Storage, Immutable Audit Logs & Appeal Reversal
# ---------------------------------------------------------------------------


def test_live_moderation_storage_audit_log_and_appeal_reversal(
    live_env: dict[str, object],
) -> None:
    client: TestClient = live_env["client"]  # type: ignore[assignment]
    users: dict[str, dict[str, str]] = live_env["users"]  # type: ignore[assignment]
    items: dict[str, str] = live_env["items"]  # type: ignore[assignment]
    M2SessionLocal: sessionmaker = live_env["m2_session_factory"]  # type: ignore[assignment]
    storage_dir: Path = live_env["storage_dir"]  # type: ignore[assignment]

    ex = _create_three_way_proposal(client, users, items)
    ex_id = ex["exchange_id"]

    # Alice submits a dispute against Bob
    dispute_resp = client.post(
        "/api/v1/disputes",
        json={
            "exchange_id": ex_id,
            "reported_user_id": users["bob"]["user_id"],
            "dispute_category": DisputeCategory.FAILED_TO_APPEAR.value,
            "description": "Bob did not arrive at the agreed handover location.",
        },
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert dispute_resp.status_code == 201, dispute_resp.text
    dispute_id = dispute_resp.json()["dispute_id"]

    # Upload real PNG evidence through Member2StorageAdapter -> written to Member 2 local storage
    ev_resp = client.post(
        f"/api/v1/disputes/{dispute_id}/evidence",
        files={"file": ("proof.png", _make_png_bytes(), "image/png")},
        data={"description": "Timestamped meeting location proof"},
        headers=_jwt_headers(users["alice"]["auth_sub"]),
    )
    assert ev_resp.status_code == 201, ev_resp.text
    storage_path = ev_resp.json()["storage_path"]
    assert (storage_dir / "dispute-evidence" / storage_path).is_file()

    # Non-admin cannot issue admin decision
    assert (
        client.post(
            f"/api/v1/disputes/{dispute_id}/admin-decision",
            json={
                "outcome_status": DisputeStatus.RESOLVED.value,
                "decision_reason": "Unauthorized attempt",
                "verify_misconduct": True,
                "misconduct_user_id": users["bob"]["user_id"],
                "misconduct_action": MisconductAction.TEMPORARY_RESTRICTION.value,
            },
            headers=_jwt_headers(users["alice"]["auth_sub"]),
        ).status_code
        == 403
    )

    # Real Member 2 Admin issues TEMPORARY_RESTRICTION -> suspends Bob in Member 2 DB & logs AdminAuditLog
    decision = client.post(
        f"/api/v1/disputes/{dispute_id}/admin-decision",
        json={
            "outcome_status": DisputeStatus.RESOLVED.value,
            "decision_reason": "Verified repeated no-show during scheduled handover.",
            "verify_misconduct": True,
            "misconduct_user_id": users["bob"]["user_id"],
            "misconduct_action": MisconductAction.TEMPORARY_RESTRICTION.value,
        },
        headers=_jwt_headers(users["admin"]["auth_sub"]),
    )
    assert decision.status_code == 200, decision.text
    misconduct_id = decision.json()["misconduct_records"][0]["misconduct_id"]

    m2_db = M2SessionLocal()
    try:
        bob_row = m2_db.query(M2User).filter(M2User.user_id == users["bob"]["user_id"]).first()
        assert bob_row is not None and bob_row.account_status == M2AccountStatus.SUSPENDED.value
        logs = (
            m2_db.query(M2AdminAuditLog)
            .filter(M2AdminAuditLog.affected_entity_id == users["bob"]["user_id"])
            .all()
        )
        assert len(logs) == 1
        assert logs[0].administrator_id == users["admin"]["user_id"]
        assert logs[0].action_type == "MISCONDUCT_TEMPORARY_RESTRICTION"
    finally:
        m2_db.close()

    # Bob is IMMEDIATELY blocked from ordinary Member 4 & Member 2 active-user operations (403)
    assert client.get("/api/v1/exchanges", headers=_jwt_headers(users["bob"]["auth_sub"])).status_code == 403

    # Bob CAN still submit an appeal against his own active misconduct record!
    appeal_resp = client.post(
        f"/api/v1/disputes/misconduct/{misconduct_id}/appeals",
        json={"explanation": "I had a medical emergency and attached hospital documentation."},
        headers=_jwt_headers(users["bob"]["auth_sub"]),
    )
    assert appeal_resp.status_code == 201, appeal_resp.text
    appeal_id = appeal_resp.json()["appeal_id"]

    # Admin overturns the appeal -> Member 2 restores Bob to ACTIVE and writes a 2nd immutable AdminAuditLog
    overturn = client.post(
        f"/api/v1/disputes/appeals/{appeal_id}/resolve",
        json={
            "appeal_status": "OVERTURNED",
            "resolution_reason": "Verified emergency documentation; lifting temporary suspension.",
        },
        headers=_jwt_headers(users["admin"]["auth_sub"]),
    )
    assert overturn.status_code == 200, overturn.text

    m2_db = M2SessionLocal()
    try:
        bob_row = m2_db.query(M2User).filter(M2User.user_id == users["bob"]["user_id"]).first()
        assert bob_row is not None and bob_row.account_status == M2AccountStatus.ACTIVE.value
        logs = (
            m2_db.query(M2AdminAuditLog)
            .filter(M2AdminAuditLog.affected_entity_id == users["bob"]["user_id"])
            .order_by(M2AdminAuditLog.created_at.asc())
            .all()
        )
        assert len(logs) == 2
        assert logs[1].action_type == "MISCONDUCT_NONE"
    finally:
        m2_db.close()

    # Bob's access is immediately restored (200)
    assert client.get("/api/v1/exchanges", headers=_jwt_headers(users["bob"]["auth_sub"])).status_code == 200

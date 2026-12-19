"""Shared pytest fixtures using isolated in-memory SQLite + mock Member 2 ports."""

from collections.abc import Generator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from communication.contracts.mocks import (
    MockAccountModerationAdapter,
    MockItemEligibilityAdapter,
    MockOwnershipTransferAdapter,
    MockReservationAdapter,
    MockStorageAdapter,
    get_account_moderation_port,
    get_item_eligibility_port,
    get_ownership_transfer_port,
    get_reservation_port,
    get_storage_port,
)
from communication.router import register_member4_routes
from communication.shared.config import settings
from communication.shared.database import Base, get_db


def auth_headers(user_id: UUID, role: str = "USER", name: str = "Test User") -> dict[str, str]:
    """Dev auth headers matching communication.shared.auth.get_current_user in test mode."""
    return {
        "X-User-Id": str(user_id),
        "X-User-Role": role,
        "X-User-Name": name,
    }


@pytest.fixture()
def enable_test_dev_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicitly opt into dev header auth ONLY inside test fixtures."""
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "allow_dev_header_auth", True)


@pytest.fixture()
def db_engine(tmp_path: Path):
    db_file = tmp_path / "member4_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session_factory(db_engine):
    return sessionmaker(
        bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )


@pytest.fixture()
def db_session(db_session_factory) -> Generator[Session, None, None]:
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def sample_users() -> dict[str, UUID]:
    return {
        "alice": uuid4(),
        "bob": uuid4(),
        "charlie": uuid4(),
        "outsider": uuid4(),
        "admin": uuid4(),
        "matching_service": uuid4(),
    }


@pytest.fixture()
def sample_items() -> dict[str, UUID]:
    return {
        "keyboard": uuid4(),
        "camera": uuid4(),
        "bicycle": uuid4(),
    }


@pytest.fixture()
def mock_ports(
    sample_users: dict[str, UUID],
    sample_items: dict[str, UUID],
) -> dict[str, object]:
    eligibility = MockItemEligibilityAdapter()
    eligibility.register_item(sample_items["keyboard"], sample_users["alice"])
    eligibility.register_item(sample_items["camera"], sample_users["bob"])
    eligibility.register_item(sample_items["bicycle"], sample_users["charlie"])
    return {
        "eligibility": eligibility,
        "reservation": MockReservationAdapter(),
        "ownership": MockOwnershipTransferAdapter(),
        "moderation": MockAccountModerationAdapter(),
        "storage": MockStorageAdapter(),
    }


@pytest.fixture()
def test_app(
    enable_test_dev_auth: None,
    db_session_factory,
    mock_ports: dict[str, object],
) -> FastAPI:
    app = FastAPI()
    register_member4_routes(app)

    def _override_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_item_eligibility_port] = lambda: mock_ports["eligibility"]
    app.dependency_overrides[get_reservation_port] = lambda: mock_ports["reservation"]
    app.dependency_overrides[get_ownership_transfer_port] = lambda: mock_ports["ownership"]
    app.dependency_overrides[get_account_moderation_port] = lambda: mock_ports["moderation"]
    app.dependency_overrides[get_storage_port] = lambda: mock_ports["storage"]
    return app


@pytest.fixture()
def client(test_app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(test_app) as test_client:
        yield test_client

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app.core.enums import AvailabilityStatus, ExchangeStatus, ReservationStatus
from app.database.base import utc_now
from app.models import ExchangeCycle, ExchangeParticipant, Item, ItemOwnershipHistory, Reservation
from app.services import ownership_service, reservation_service
from tests.conftest import TEST_CRON_SECRET, make_jwt


def test_atomic_reservation_conflict_and_concurrency(test_env, seed_circle):
    client, SessionLocal = test_env
    seed_circle()

    def attempt_reserve(exchange_id: str, item_ids: list[str], auth_sub: str) -> int:
        res = client.post(
            "/api/v1/reservations",
            headers={"Authorization": f"Bearer {make_jwt(auth_sub)}"},
            json={"exchange_id": exchange_id, "item_ids": item_ids},
        )
        return res.status_code

    # Two competing exchanges try to reserve Kabir's Steel Bottle simultaneously.
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(attempt_reserve, "ex_1042", ["item_headphones", "item_bottle", "item_book"], "auth_you")
        f2 = pool.submit(attempt_reserve, "ex_1043", ["item_bottle", "item_lamp"], "auth_rohan")
        statuses = sorted([f1.result(), f2.result()])

    assert statuses == [201, 409]

    # Verify DB invariants: no partial reservation left by the losing exchange.
    db = SessionLocal()
    active_reservations = db.query(Reservation).filter(Reservation.reservation_status == ReservationStatus.ACTIVE.value).all()
    winner_exchanges = {r.exchange_id for r in active_reservations}
    assert len(winner_exchanges) == 1
    winner = next(iter(winner_exchanges))
    expected_count = 3 if winner == "ex_1042" else 2
    assert len(active_reservations) == expected_count
    db.close()


def test_reservation_blocks_before_all_confirm_and_expiry_skips_handover(test_env, seed_circle):
    client, SessionLocal = test_env
    seed_circle()

    # Unconfirm one owner -> reservation MUST be rejected (Doc Sec. 8.2 & 9.2)
    db = SessionLocal()
    part = db.query(ExchangeParticipant).filter(
        ExchangeParticipant.exchange_id == "ex_1042",
        ExchangeParticipant.user_id == "usr_meera",
    ).first()
    part.availability_confirmation = False
    db.commit()
    db.close()

    res = client.post(
        "/api/v1/reservations",
        headers={"Authorization": f"Bearer {make_jwt('auth_you')}"},
        json={"exchange_id": "ex_1042", "item_ids": ["item_headphones", "item_bottle", "item_book"]},
    )
    assert res.status_code == 409

    # Restore confirmation & reserve ex_1042, then reserve nothing else.
    db = SessionLocal()
    part = db.query(ExchangeParticipant).filter(
        ExchangeParticipant.exchange_id == "ex_1042",
        ExchangeParticipant.user_id == "usr_meera",
    ).first()
    part.availability_confirmation = True
    db.commit()
    reservation_service.reserve_cycle_items(
        db, exchange_id="ex_1042", item_ids=["item_headphones", "item_bottle", "item_book"]
    )
    # Move deadline to past while exchange is RESERVED -> expiry MUST release it.
    db.query(Reservation).filter(Reservation.exchange_id == "ex_1042").update(
        {"expires_at": utc_now() - timedelta(hours=1)}
    )
    db.commit()
    db.close()

    # Wrong cron secret blocked
    bad_cron = client.post("/api/v1/internal/jobs/expire-reservations", headers={"X-Cron-Secret": "wrong"})
    assert bad_cron.status_code == 401

    cron = client.post("/api/v1/internal/jobs/expire-reservations", headers={"X-Cron-Secret": TEST_CRON_SECRET})
    assert cron.status_code == 200
    assert cron.json()["expired_exchange_count"] == 1
    assert cron.json()["released_reservation_count"] == 3

    # Verify handover_in_progress is NEVER auto-expired or released
    db = SessionLocal()
    ex = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == "ex_1043").first()
    ex.exchange_status = ExchangeStatus.AWAITING_OWNER_AVAILABILITY_CONFIRMATION.value
    db.commit()
    reservation_service.reserve_cycle_items(db, exchange_id="ex_1043", item_ids=["item_bottle", "item_lamp"])
    ex.exchange_status = ExchangeStatus.HANDOVER_IN_PROGRESS.value
    db.query(Reservation).filter(Reservation.exchange_id == "ex_1043").update(
        {"expires_at": utc_now() - timedelta(hours=2)}
    )
    db.commit()
    db.close()

    cron2 = client.post("/api/v1/internal/jobs/expire-reservations", headers={"X-Cron-Secret": TEST_CRON_SECRET})
    assert cron2.json()["expired_exchange_count"] == 0

    release_blocked = client.post(
        "/api/v1/reservations/ex_1043/release",
        headers={"Authorization": f"Bearer {make_jwt('auth_kabir')}"},
        json={"reason": "Trying to cancel mid-handover"},
    )
    assert release_blocked.status_code == 409


def test_atomic_ownership_transfer_partial_block_and_no_auto_relist(test_env, seed_circle):
    client, SessionLocal = test_env
    seed_circle()
    db = SessionLocal()

    reservation_service.reserve_cycle_items(
        db, exchange_id="ex_1042", item_ids=["item_headphones", "item_bottle", "item_book"]
    )
    ex = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == "ex_1042").first()
    ex.exchange_status = ExchangeStatus.HANDOVER_IN_PROGRESS.value

    # Only 2 of 3 confirm handover/receipt -> partial handover MUST block completion
    parts = db.query(ExchangeParticipant).filter(ExchangeParticipant.exchange_id == "ex_1042").all()
    for p in parts:
        p.handover_confirmation = True
        p.receipt_confirmation = p.user_id != "usr_meera"
    db.commit()

    try:
        ownership_service.execute_atomic_ownership_transfer(db, "ex_1042")
        assert False, "Expected partial handover error"
    except Exception as exc:
        assert "handover and receipt" in str(exc)

    # Now all 3 confirm -> atomic transfer succeeds
    for p in parts:
        p.receipt_confirmation = True
    db.commit()

    result = ownership_service.execute_atomic_ownership_transfer(db, "ex_1042")
    assert result.already_completed is False
    assert result.transferred_count == 3
    assert len(result.new_item_ids) == 3

    # Original listings frozen as exchanged; new owner listings start UNAVAILABLE (Doc Sec. 8.3)
    old_hp = db.query(Item).filter(Item.item_id == "item_headphones").first()
    assert old_hp.availability_status == AvailabilityStatus.EXCHANGED.value

    new_hp = db.query(Item).filter(Item.parent_item_id == "item_headphones").first()
    assert new_hp is not None
    assert new_hp.owner_id == "usr_kabir"
    assert new_hp.availability_status == AvailabilityStatus.UNAVAILABLE.value

    history = db.query(ItemOwnershipHistory).filter(ItemOwnershipHistory.exchange_id == "ex_1042").all()
    assert len(history) == 3

    # Idempotent retry produces no duplicate rows
    retry = ownership_service.execute_atomic_ownership_transfer(db, "ex_1042")
    assert retry.already_completed is True
    assert db.query(ItemOwnershipHistory).filter(ItemOwnershipHistory.exchange_id == "ex_1042").count() == 3
    db.close()

    # Ownership history endpoint returns records to participant
    hist_res = client.get(
        "/api/v1/items/item_headphones/ownership-history",
        headers={"Authorization": f"Bearer {make_jwt('auth_kabir')}"},
    )
    assert hist_res.status_code == 200
    assert len(hist_res.json()) == 1
    assert hist_res.json()[0]["previous_owner_id"] == "usr_you"
    assert hist_res.json()[0]["new_owner_id"] == "usr_kabir"


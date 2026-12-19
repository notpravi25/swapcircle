from io import BytesIO
from unittest.mock import patch

from PIL import Image

from app.core.enums import ExchangeStatus
from app.core.rate_limit import rate_limiter
from app.models import ExchangeCycle, ExchangeParticipant, ImageVerificationRecord, ItemOwnershipHistory
from app.services import ownership_service, reservation_service
from tests.conftest import make_jwt


def _sample_jpeg() -> bytes:
    img = Image.new("RGB", (32, 32), color=(40, 140, 200))
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_admin_private_verification_evidence_access(test_env, seed_circle):
    client, SessionLocal = test_env
    seed_circle()
    you_headers = {"Authorization": f"Bearer {make_jwt('auth_you')}"}
    admin_headers = {"Authorization": f"Bearer {make_jwt('auth_admin')}"}

    upload = client.post(
        "/api/v1/items/item_headphones/images",
        headers=you_headers,
        data={"image_type": "geotag_verification"},
        files={"file": ("proof.jpg", _sample_jpeg(), "image/jpeg")},
    )
    assert upload.status_code == 201
    image_id = upload.json()["image_id"]

    db = SessionLocal()
    rec = db.query(ImageVerificationRecord).filter(ImageVerificationRecord.image_id == image_id).first()
    assert rec is not None
    verification_id = rec.verification_id
    db.close()

    # Regular user forbidden on admin evidence endpoint
    assert client.get(f"/api/v1/admin/verifications/{verification_id}/evidence", headers=you_headers).status_code == 403

    # Admin gets signed URL pointing to protected local private route
    ev = client.get(f"/api/v1/admin/verifications/{verification_id}/evidence", headers=admin_headers)
    assert ev.status_code == 200
    signed_url = ev.json()["signed_original_url"]
    assert signed_url.startswith("/api/v1/media/private-dev/")

    # Regular user denied on private media route; admin succeeds
    assert client.get(signed_url, headers=you_headers).status_code == 403
    assert client.get(signed_url, headers=admin_headers).status_code == 200


def test_ownership_transfer_rolls_back_completely_on_failure(test_env, seed_circle):
    _client, SessionLocal = test_env
    seed_circle()
    db = SessionLocal()

    reservation_service.reserve_cycle_items(
        db, exchange_id="ex_1042", item_ids=["item_headphones", "item_bottle", "item_book"]
    )
    ex = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == "ex_1042").first()
    ex.exchange_status = ExchangeStatus.HANDOVER_IN_PROGRESS.value
    for p in db.query(ExchangeParticipant).filter(ExchangeParticipant.exchange_id == "ex_1042").all():
        p.handover_confirmation = True
        p.receipt_confirmation = True
    db.commit()

    # Force a crash right before commit -> entire transfer must roll back cleanly.
    with patch.object(db, "commit", side_effect=RuntimeError("simulated DB failure")):
        try:
            ownership_service.execute_atomic_ownership_transfer(db, "ex_1042")
            assert False, "Expected simulated failure"
        except RuntimeError:
            pass

    db.expire_all()
    assert db.query(ItemOwnershipHistory).filter(ItemOwnershipHistory.exchange_id == "ex_1042").count() == 0
    ex_after = db.query(ExchangeCycle).filter(ExchangeCycle.exchange_id == "ex_1042").first()
    assert ex_after.exchange_status == ExchangeStatus.HANDOVER_IN_PROGRESS.value
    db.close()


def test_rate_limiter_enforces_429(monkeypatch):
    rate_limiter.reset()
    allowed_1, _ = rate_limiter.allow("test-ip", limit=2, window_seconds=60)
    allowed_2, _ = rate_limiter.allow("test-ip", limit=2, window_seconds=60)
    allowed_3, retry_after = rate_limiter.allow("test-ip", limit=2, window_seconds=60)
    assert allowed_1 is True
    assert allowed_2 is True
    assert allowed_3 is False
    assert retry_after >= 1
    rate_limiter.reset()

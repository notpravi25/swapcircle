from io import BytesIO

from PIL import Image

from app.services.geotag_service import extract_gps_from_exif
from tests.conftest import make_jwt


def _make_jpeg_bytes(*, lat: float | None = None, lon: float | None = None) -> bytes:
    img = Image.new("RGB", (64, 64), color=(120, 180, 90))
    buf = BytesIO()
    if lat is not None and lon is not None:
        exif = Image.Exif()
        lat_ref = "N" if lat >= 0 else "S"
        lon_ref = "E" if lon >= 0 else "W"
        abs_lat = abs(lat)
        abs_lon = abs(lon)
        lat_deg = int(abs_lat)
        lat_min = int((abs_lat - lat_deg) * 60)
        lat_sec = (abs_lat - lat_deg - lat_min / 60) * 3600
        lon_deg = int(abs_lon)
        lon_min = int((abs_lon - lon_deg) * 60)
        lon_sec = (abs_lon - lon_deg - lon_min / 60) * 3600
        gps_ifd = {
            1: lat_ref,
            2: (float(lat_deg), float(lat_min), round(lat_sec, 4)),
            3: lon_ref,
            4: (float(lon_deg), float(lon_min), round(lon_sec, 4)),
        }
        exif[0x8825] = gps_ifd  # GPSInfo IFD
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def test_item_crud_separate_status_and_owner_guard(test_env, seed_circle):
    client, _ = test_env
    seed_circle()
    you_headers = {"Authorization": f"Bearer {make_jwt('auth_you')}"}
    kabir_headers = {"Authorization": f"Bearer {make_jwt('auth_kabir')}"}

    # usable_with_defects requires defect description
    bad = client.post(
        "/api/v1/items",
        headers=you_headers,
        json={
            "item_name": "Old Camera",
            "category_id": "electronics",
            "description": "Vintage film camera body",
            "condition": "usable_with_defects",
        },
    )
    assert bad.status_code == 422

    # Valid creation
    created = client.post(
        "/api/v1/items",
        headers=you_headers,
        json={
            "item_name": "Mechanical Keyboard",
            "category_id": "electronics",
            "description": "Tactile switches, lightly used for 6 months.",
            "condition": "like_new",
            "wanted_items": [
                {"preference_type": "category", "preferred_category": "books", "description": "Sci-fi novels"}
            ],
        },
    )
    assert created.status_code == 201
    item_id = created.json()["item_id"]
    assert created.json()["verification_status"] == "pending"
    assert created.json()["availability_status"] == "available"

    # Non-owner edit rejected
    hijack = client.patch(
        f"/api/v1/items/{item_id}",
        headers=kabir_headers,
        json={"item_name": "Stolen Title"},
    )
    assert hijack.status_code == 403

    # Owner toggles availability without losing verification status
    tog = client.patch(
        f"/api/v1/items/{item_id}/availability",
        headers=you_headers,
        json={"availability_status": "unavailable"},
    )
    assert tog.status_code == 200
    assert tog.json()["availability_status"] == "unavailable"
    assert tog.json()["verification_status"] == "pending"

    # Owner cannot force exchanged status manually
    bad_toggle = client.patch(
        f"/api/v1/items/{item_id}/availability",
        headers=you_headers,
        json={"availability_status": "exchanged"},
    )
    assert bad_toggle.status_code == 422


def test_geotag_verification_and_exif_stripping(test_env, seed_circle):
    client, _ = test_env
    seed_circle()
    you_headers = {"Authorization": f"Bearer {make_jwt('auth_you')}"}

    # Reject fake image bytes
    fake = client.post(
        "/api/v1/items/item_headphones/images",
        headers=you_headers,
        data={"image_type": "geotag_verification"},
        files={"file": ("evil.jpg", b"not actually an image", "image/jpeg")},
    )
    assert fake.status_code == 415

    # Missing EXIF must NEVER silently verify (Doc Sec. 4.3)
    new_item = client.post(
        "/api/v1/items",
        headers=you_headers,
        json={
            "item_name": "Tripod",
            "category_id": "electronics",
            "description": "Aluminum camera tripod",
            "condition": "good",
        },
    ).json()
    no_exif = client.post(
        f"/api/v1/items/{new_item['item_id']}/images",
        headers=you_headers,
        data={"image_type": "geotag_verification"},
        files={"file": ("whatsapp.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert no_exif.status_code == 201
    assert no_exif.json()["verification_status"] == "requires_manual_review"
    assert "original_storage_path" not in no_exif.json()

    # Valid geotag near Rushikonda (17.7815, 83.3770) -> verified + public copy stripped!
    geotag_bytes = _make_jpeg_bytes(lat=17.7800, lon=83.3750)
    ok = client.post(
        f"/api/v1/items/{new_item['item_id']}/images",
        headers=you_headers,
        data={"image_type": "geotag_verification"},
        files={"file": ("camera.jpg", geotag_bytes, "image/jpeg")},
    )
    assert ok.status_code == 201
    assert ok.json()["verification_status"] == "verified"

    # Fetch public sanitized image and verify zero GPS EXIF tags remain
    public_url = ok.json()["storage_path"]
    rel_url = public_url.split("/api/v1", 1)[1]
    img_resp = client.get(f"/api/v1{rel_url}")
    assert img_resp.status_code == 200
    assert extract_gps_from_exif(img_resp.content) is None
    with Image.open(BytesIO(img_resp.content)) as sanitized_img:
        assert not sanitized_img.getexif().get_ifd(0x8825)

    # Far-away GPS (Delhi vs Visakhapatnam) -> failed
    far_item = client.post(
        "/api/v1/items",
        headers=you_headers,
        json={
            "item_name": "Far Guitar",
            "category_id": "musical_instruments",
            "description": "Acoustic guitar far away",
            "condition": "good",
        },
    ).json()
    far_res = client.post(
        f"/api/v1/items/{far_item['item_id']}/images",
        headers=you_headers,
        data={"image_type": "geotag_verification"},
        files={"file": ("far.jpg", _make_jpeg_bytes(lat=28.6139, lon=77.2090), "image/jpeg")},
    )
    assert far_res.status_code == 201
    assert far_res.json()["verification_status"] == "failed"

    # Public media endpoint must block private buckets
    leak = client.get("/api/v1/media/public/item-verification-originals/anything.jpg")
    assert leak.status_code == 403


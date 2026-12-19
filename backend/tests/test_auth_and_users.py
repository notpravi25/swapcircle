from tests.conftest import make_jwt


def test_health_ok(test_env):
    client, _ = test_env
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_auth_missing_expired_and_forged_tokens(test_env):
    client, _ = test_env

    missing = client.get("/api/v1/users/me")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    expired = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {make_jwt('auth_exp', expired=True)}"},
    )
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "INVALID_TOKEN"

    forged = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {make_jwt('auth_fake', secret='wrong-secret-key-at-least-32-bytes')}"},
    )
    assert forged.status_code == 401


def test_auth_sync_and_public_profile_hides_exact_gps(test_env):
    client, _ = test_env
    headers = {"Authorization": f"Bearer {make_jwt('auth_alice', email='alice@example.com')}"}

    sync = client.post("/api/v1/auth/sync", headers=headers)
    assert sync.status_code == 200
    user_id = sync.json()["user_id"]
    assert sync.json()["role"] == "user"

    # Second sync is idempotent
    sync2 = client.post("/api/v1/auth/sync", headers=headers)
    assert sync2.json()["user_id"] == user_id

    # Save private location
    loc = client.put(
        "/api/v1/users/me/location",
        headers=headers,
        json={"latitude": 17.7815, "longitude": 83.3770, "locality": "Rushikonda"},
    )
    assert loc.status_code == 200
    assert "latitude" not in loc.json()
    assert "longitude" not in loc.json()

    # Public profile must NEVER expose exact GPS, email, or auth_user_id
    pub = client.get(f"/api/v1/users/{user_id}/public")
    assert pub.status_code == 200
    body = pub.json()
    assert body["locality"] == "Rushikonda"
    assert "latitude" not in body
    assert "longitude" not in body
    assert "auth_user_id" not in body
    assert "email" not in body


def test_suspended_user_cannot_create_listing(test_env, seed_circle):
    client, SessionLocal = test_env
    seed_circle()
    from app.models import User

    db = SessionLocal()
    user = db.query(User).filter(User.user_id == "usr_rohan").first()
    user.account_status = "suspended"
    db.commit()
    db.close()

    headers = {"Authorization": f"Bearer {make_jwt('auth_rohan')}"}
    res = client.post(
        "/api/v1/items",
        headers=headers,
        json={
            "item_name": "Blocked Item",
            "category_id": "books",
            "description": "Should be rejected",
            "condition": "good",
        },
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "ACCOUNT_RESTRICTED"


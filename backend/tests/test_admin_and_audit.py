from tests.conftest import make_jwt


def test_admin_rbac_moderation_config_and_audit_logs(test_env, seed_circle):
    client, _ = test_env
    seed_circle()
    user_headers = {"Authorization": f"Bearer {make_jwt('auth_you')}"}
    admin_headers = {"Authorization": f"Bearer {make_jwt('auth_admin')}"}

    # Regular user forbidden on admin routes
    assert client.get("/api/v1/admin/stats", headers=user_headers).status_code == 403
    assert client.get("/api/v1/admin/audit-logs", headers=user_headers).status_code == 403
    assert (
        client.put(
            "/api/v1/admin/config",
            headers=user_headers,
            json={"configs": {"default_search_radius_km": 30}, "reason": "Unauthorized attempt"},
        ).status_code
        == 403
    )

    # Admin stats succeed
    stats = client.get("/api/v1/admin/stats", headers=admin_headers)
    assert stats.status_code == 200
    assert stats.json()["total_users"] == 5
    assert stats.json()["total_items"] == 4

    # Admin CANNOT arbitrarily mark a listing exchanged (Doc Sec. 2.2 & 17.5)
    bypass = client.patch(
        "/api/v1/admin/listings/item_headphones/moderate",
        headers=admin_headers,
        json={"availability_status": "exchanged", "reason": "Trying to bypass handover"},
    )
    assert bypass.status_code == 403

    # Admin moderates listing & updates platform config -> BOTH write audit logs
    mod = client.patch(
        "/api/v1/admin/listings/item_lamp/moderate",
        headers=admin_headers,
        json={"verification_status": "requires_manual_review", "reason": "Flagged for photo re-check"},
    )
    assert mod.status_code == 200

    cfg = client.put(
        "/api/v1/admin/config",
        headers=admin_headers,
        json={"configs": {"default_search_radius_km": 30}, "reason": "Expanding campus radius"},
    )
    assert cfg.status_code == 200
    assert cfg.json()["default_search_radius_km"] == {"value": 30}

    logs = client.get("/api/v1/admin/audit-logs", headers=admin_headers)
    assert logs.status_code == 200
    actions = {entry["action_type"] for entry in logs.json()}
    assert "MODERATE_LISTING" in actions
    assert "UPDATE_PLATFORM_CONFIG" in actions


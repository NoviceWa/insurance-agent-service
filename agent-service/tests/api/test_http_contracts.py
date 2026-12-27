from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from redis.exceptions import RedisError

import app.core.rate_limit as rl_mod
import app.core.security as security_mod
from app.core.security import hash_password
from app.main import app
from app.modules.auth.router import get_auth_service
from app.modules.auth.service import AuthService
from app.modules.pricing.router import get_pricing_service
from app.modules.pricing.service import PricingService


class _DummyBeginCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


async def test_health_generates_and_echoes_x_request_id(
    api_client: httpx.AsyncClient,
) -> None:
    res_auto = await api_client.get("/health")
    assert res_auto.status_code == 200
    assert res_auto.json() == {"status": "ok"}
    assert len(res_auto.headers.get("X-Request-ID", "")) >= 12

    res_echo = await api_client.get("/health", headers={"X-Request-ID": "req-custom-001"})
    assert res_echo.status_code == 200
    assert res_echo.headers["X-Request-ID"] == "req-custom-001"


async def test_protected_route_rejects_anonymous_and_legacy_x_user_id_backdoor(
    api_client: httpx.AsyncClient,
) -> None:
    res_anon = await api_client.get("/api/v1/insurance-plans")
    assert res_anon.status_code == 401
    assert res_anon.json()["code"] == "UNAUTHORIZED"

    # P0 安全回归：旧版 x-user-id 请求头后门必须彻底失效
    res_backdoor = await api_client.get(
        "/api/v1/insurance-plans",
        headers={"x-user-id": "1"},
    )
    assert res_backdoor.status_code == 401
    assert res_backdoor.json()["code"] == "UNAUTHORIZED"


async def test_login_sets_httponly_cookie_and_logout_revokes_dual_tokens(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rl_mod.redis_client, "eval", AsyncMock(return_value=1))
    mock_redis_set = AsyncMock()
    monkeypatch.setattr(security_mod.redis_client, "set", mock_redis_set)

    fake_user = SimpleNamespace(
        id=7,
        username="alice",
        email="alice@example.com",
        display_name="Alice",
        password_hash=hash_password("Pass123456"),
        status="active",
    )
    auth_service = AuthService(session=SimpleNamespace(begin=_DummyBeginCtx))
    auth_service.repository = SimpleNamespace(
        find_by_username_or_email=AsyncMock(return_value=fake_user),
    )
    app.dependency_overrides[get_auth_service] = lambda: auth_service

    login_res = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "Pass123456"},
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["user"]["username"] == "alice"
    assert "password_hash" not in body["user"]

    set_cookie_header = login_res.headers.get("set-cookie", "")
    assert "refresh_token=" in set_cookie_header
    assert "HttpOnly" in set_cookie_header
    assert "Path=/api/v1/auth" in set_cookie_header

    refresh_cookie = login_res.cookies.get("refresh_token")
    assert refresh_cookie

    # 携带 Bearer access_token + refresh_token Cookie 请求登出 -> 双 Token 全部写入黑名单
    logout_res = await api_client.post(
        "/api/v1/auth/logout",
        headers={
            "Authorization": f"Bearer {body['access_token']}",
            "Cookie": f"refresh_token={refresh_cookie}",
        },
    )
    assert logout_res.status_code == 200
    assert logout_res.json() == {"ok": True}
    assert mock_redis_set.await_count == 2
    revoked_keys = [call.args[0] for call in mock_redis_set.await_args_list]
    assert all(k.startswith("jwt:blacklist:") for k in revoked_keys)
    assert revoked_keys[0] != revoked_keys[1]


async def test_refresh_rotates_token_and_revokes_consumed_refresh_jti(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.security import create_refresh_token, decode_token_payload

    monkeypatch.setattr(rl_mod.redis_client, "eval", AsyncMock(return_value=1))
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=0))
    mock_redis_set = AsyncMock()
    monkeypatch.setattr(security_mod.redis_client, "set", mock_redis_set)

    fake_user = SimpleNamespace(
        id=7,
        username="alice",
        email="alice@example.com",
        display_name="Alice",
        status="active",
    )
    auth_service = AuthService(session=SimpleNamespace(begin=_DummyBeginCtx))
    auth_service.repository = SimpleNamespace(find_by_id=AsyncMock(return_value=fake_user))
    app.dependency_overrides[get_auth_service] = lambda: auth_service

    old_refresh = create_refresh_token(7)
    old_jti = decode_token_payload(old_refresh, expected_type="refresh")["jti"]

    res = await api_client.post(
        "/api/v1/auth/refresh",
        headers={"Cookie": f"refresh_token={old_refresh}"},
    )
    assert res.status_code == 200
    assert res.json()["access_token"]
    new_refresh = res.cookies.get("refresh_token")
    assert new_refresh and new_refresh != old_refresh

    # 旧 refresh_token 使用一次后必须立即被写入黑名单，防止 Cookie 泄漏后被无限次重放
    mock_redis_set.assert_awaited_once()
    assert mock_redis_set.await_args.args[0] == f"jwt:blacklist:{old_jti}"


async def test_route_rate_limit_degrades_to_memory_and_returns_429_envelope(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rl_mod.redis_client,
        "eval",
        AsyncMock(side_effect=RedisError("redis unreachable")),
    )

    fake_user = SimpleNamespace(
        id=1,
        username="bob",
        email="bob@example.com",
        display_name="Bob",
        status="active",
    )

    class _FakeAuthService:
        async def register(self, _data):
            from app.modules.auth.schemas import AuthResponse, UserResponse

            return (
                AuthResponse(
                    access_token="tok",
                    user=UserResponse.model_validate(fake_user),
                ),
                "ref-tok",
            )

    app.dependency_overrides[get_auth_service] = lambda: _FakeAuthService()

    payload = {"username": "bob", "email": "bob@example.com", "password": "Password123"}
    # /register 限流阈值为 5 次 / 60 秒
    for _ in range(5):
        ok_res = await api_client.post("/api/v1/auth/register", json=payload)
        assert ok_res.status_code == 200

    blocked_res = await api_client.post("/api/v1/auth/register", json=payload)
    assert blocked_res.status_code == 429
    assert blocked_res.json()["code"] == "TOO_MANY_REQUESTS"


async def test_pricing_schema_serializes_schema_alias_and_calculate_returns_400_on_missing_field(
    api_client: httpx.AsyncClient,
) -> None:
    fake_schema_row = SimpleNamespace(
        id=10,
        product_id=1,
        scenario="premium_by_coverage",
        schema_version="v1",
        schema_json={
            "fields": [
                {"key": "insured.age", "label": "被保人年龄", "required": True},
            ]
        },
    )
    fake_binding = SimpleNamespace(
        adapter_id="mock-1",
        external_product_code="EXT-01",
        api_code=None,
        mock_config={"base_premium": "600.00"},
    )

    pricing_service = PricingService(session=SimpleNamespace(begin=_DummyBeginCtx))
    pricing_service.repository = SimpleNamespace(
        find_active_schema=AsyncMock(return_value=fake_schema_row),
        find_active_binding=AsyncMock(return_value=fake_binding),
        add_quote=AsyncMock(),
    )
    pricing_service.product_repository = SimpleNamespace(
        find_by_id=AsyncMock(return_value=None),
    )
    app.dependency_overrides[get_pricing_service] = lambda: pricing_service

    schema_res = await api_client.get("/api/v1/products/1/pricing-schema")
    assert schema_res.status_code == 200
    schema_body = schema_res.json()
    # 验证 FastAPI response_model 按 serialization_alias 输出 "schema" 而非 "schema_json"
    assert "schema" in schema_body
    assert "schema_json" not in schema_body
    assert "schema_data" not in schema_body

    calc_missing = await api_client.post(
        "/api/v1/premium/calculate",
        json={"product_id": 1, "answers": {"insured.age": "   "}},
    )
    assert calc_missing.status_code == 400
    assert calc_missing.json()["code"] == "MISSING_PRICING_PARAMS"
    assert "insured.age" in calc_missing.json()["message"]

from datetime import timedelta
from unittest.mock import AsyncMock

from fastapi.security import HTTPAuthorizationCredentials
import jwt
import pytest
from redis.exceptions import RedisError

import app.core.security as security_mod
from app.core.security import (
    UnauthorizedError,
    _create_token,
    create_access_token,
    create_refresh_token,
    decode_token,
    decode_token_payload,
    get_current_user_id,
    hash_password,
    revoke_token,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    hashed = hash_password("SafePass#2026")
    assert hashed != "SafePass#2026"
    assert verify_password("SafePass#2026", hashed) is True
    assert verify_password("WrongPass#2026", hashed) is False


def test_access_and_refresh_token_type_isolation() -> None:
    access = create_access_token(42)
    refresh = create_refresh_token(42)

    assert decode_token(access, expected_type="access") == 42
    assert decode_token(refresh, expected_type="refresh") == 42

    with pytest.raises(jwt.InvalidTokenError):
        decode_token(access, expected_type="refresh")

    with pytest.raises(jwt.InvalidTokenError):
        decode_token(refresh, expected_type="access")


def test_expired_token_rejected() -> None:
    expired = _create_token(
        user_id=7,
        token_type="access",
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(expired, expected_type="access")


async def test_revoke_token_writes_redis_blacklist_with_positive_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_set = AsyncMock()
    monkeypatch.setattr(security_mod.redis_client, "set", mock_set)

    token = create_access_token(99)
    payload = decode_token_payload(token, expected_type="access")

    await revoke_token(token, expected_type="access")

    mock_set.assert_awaited_once()
    args, kwargs = mock_set.await_args
    assert args == (f"jwt:blacklist:{payload['jti']}", "1")
    assert 0 < kwargs["ex"] <= 30 * 60


async def test_revoke_token_skips_mismatched_or_expired_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_set = AsyncMock()
    monkeypatch.setattr(security_mod.redis_client, "set", mock_set)

    access = create_access_token(99)
    expired = _create_token(99, "access", timedelta(seconds=-2))

    await revoke_token(access, expected_type="refresh")
    await revoke_token(expired, expected_type="access")

    mock_set.assert_not_awaited()


async def test_get_current_user_id_enforces_blacklist_and_tolerates_redis_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(UnauthorizedError):
        await get_current_user_id(None)

    token = create_access_token(108)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    # 命中黑名单 -> 401
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=1))
    with pytest.raises(UnauthorizedError):
        await get_current_user_id(creds)

    # 未命中黑名单 -> 正常放行
    monkeypatch.setattr(security_mod.redis_client, "exists", AsyncMock(return_value=0))
    assert await get_current_user_id(creds) == 108

    # Redis 故障 -> 优雅降级放行合法签名 Token，不把整站鉴权拖成 500
    monkeypatch.setattr(
        security_mod.redis_client,
        "exists",
        AsyncMock(side_effect=RedisError("redis down")),
    )
    assert await get_current_user_id(creds) == 108


def test_production_mode_rejects_default_insecure_jwt_secret() -> None:
    from pydantic import ValidationError
    from app.core.config import AppSettings, AuthSettings, DEFAULT_INSECURE_JWT_SECRET, Settings

    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(
            app=AppSettings(APP_NAME="prod-service", APP_DEBUG=False),
            auth=AuthSettings(JWT_SECRET_KEY=DEFAULT_INSECURE_JWT_SECRET),
        )

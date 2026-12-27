from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from redis.exceptions import RedisError

import app.core.rate_limit as rl_mod
from app.core.rate_limit import (
    DistributedRateLimiter,
    SlidingWindowRateLimiter,
    _get_client_ip,
)


def test_sliding_window_blocks_at_limit_and_recovers_after_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 1000.0
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: now)

    limiter = SlidingWindowRateLimiter()
    assert limiter.check("login:1.1.1.1", max_requests=2, window_seconds=60) is True

    now = 1010.0
    assert limiter.check("login:1.1.1.1", max_requests=2, window_seconds=60) is True

    # 窗口内第 3 次被拦截
    now = 1059.0
    assert limiter.check("login:1.1.1.1", max_requests=2, window_seconds=60) is False

    # 第 1 条记录滑出 60s 窗口后恢复放行 1 次
    now = 1060.1
    assert limiter.check("login:1.1.1.1", max_requests=2, window_seconds=60) is True
    assert limiter.check("login:1.1.1.1", max_requests=2, window_seconds=60) is False


async def test_distributed_rate_limiter_passes_expected_lua_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_eval = AsyncMock(side_effect=[1, 0])
    monkeypatch.setattr(rl_mod.redis_client, "eval", mock_eval)

    limiter = DistributedRateLimiter()
    assert await limiter.check("auth_login:2.2.2.2", max_requests=10, window_seconds=60) is True
    assert await limiter.check("auth_login:2.2.2.2", max_requests=10, window_seconds=60) is False

    args, _ = mock_eval.await_args_list[0]
    assert args[1] == 1
    assert args[2] == "rate_limit:auth_login:2.2.2.2"
    assert args[4] == "60"
    assert args[5] == "10"


async def test_distributed_rate_limiter_falls_back_to_memory_when_redis_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rl_mod.redis_client,
        "eval",
        AsyncMock(side_effect=RedisError("connection refused")),
    )
    limiter = DistributedRateLimiter()

    assert await limiter.check("chat:3.3.3.3", max_requests=2, window_seconds=60) is True
    assert await limiter.check("chat:3.3.3.3", max_requests=2, window_seconds=60) is True
    # 降级后本地内存限流依然生效，而不是无条件放行
    assert await limiter.check("chat:3.3.3.3", max_requests=2, window_seconds=60) is False


def test_get_client_ip_prefers_leftmost_x_forwarded_for() -> None:
    proxied_req = SimpleNamespace(
        headers={"X-Forwarded-For": "203.0.113.8, 10.0.0.2"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert _get_client_ip(proxied_req) == "203.0.113.8"

    direct_req = SimpleNamespace(
        headers={},
        client=SimpleNamespace(host="192.168.1.50"),
    )
    assert _get_client_ip(direct_req) == "192.168.1.50"

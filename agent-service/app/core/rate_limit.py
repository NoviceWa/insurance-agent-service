from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
import time
from uuid import uuid4

from fastapi import Request
from redis.exceptions import RedisError

from app.core.exceptions import ApplicationError
from app.core.logging import get_logger
from app.infra.redis import redis_client

logger = get_logger(__name__)

# Redis 原子滑动窗口 Lua 脚本（1 次网络往返完成清理、计数、写入与续期，无并发竞态）
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window))
return 1
"""


class TooManyRequestsError(ApplicationError):
    """请求过于频繁触发限流"""

    status_code = 429
    code = "TOO_MANY_REQUESTS"
    message = "请求过于频繁，请稍后再试"


class SlidingWindowRateLimiter:
    """本地内存滑动窗口限流器（作为 Redis 不可用时的兜底降级方案）"""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._buckets[key]

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= max_requests:
            return False

        bucket.append(now)
        return True

    def reset(self) -> None:
        self._buckets.clear()


class DistributedRateLimiter:
    """基于 Redis ZSET + Lua 的分布式滑动窗口限流器（异常自动降级到内存限流）"""

    def __init__(self) -> None:
        self._fallback = SlidingWindowRateLimiter()

    async def check(
        self,
        key: str,
        max_requests: int,
        window_seconds: int,
    ) -> bool:
        redis_key = f"rate_limit:{key}"
        now = time.time()
        member = f"{now}:{uuid4().hex[:8]}"
        try:
            allowed = await redis_client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                redis_key,
                str(now),
                str(window_seconds),
                str(max_requests),
                member,
            )
            return bool(allowed)
        except RedisError:
            logger.warning("Redis 限流异常，自动降级为本地内存限流", key=key)
            return self._fallback.check(key, max_requests, window_seconds)

    def reset(self) -> None:
        self._fallback.reset()


rate_limiter = DistributedRateLimiter()


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(
    scope: str,
    max_requests: int,
    window_seconds: int,
) -> Callable[[Request], Awaitable[None]]:
    """FastAPI 依赖工厂：按 scope + 客户端 IP 执行分布式滑动窗口限流"""

    async def dependency(request: Request) -> None:
        client_ip = _get_client_ip(request)
        key = f"{scope}:{client_ip}"
        if not await rate_limiter.check(key, max_requests, window_seconds):
            raise TooManyRequestsError

    return dependency
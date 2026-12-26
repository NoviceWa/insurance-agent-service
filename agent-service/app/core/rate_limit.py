from collections import defaultdict, deque
from collections.abc import Callable
import time

from fastapi import Request

from app.core.exceptions import ApplicationError


class TooManyRequestsError(ApplicationError):
    """请求过于频繁触发限流"""

    status_code = 429
    code = "TOO_MANY_REQUESTS"
    message = "请求过于频繁，请稍后再试"


class SlidingWindowRateLimiter:
    """基于内存的滑动窗口限流器（单实例可用；多实例部署时可替换为 Redis ZSET）"""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._buckets[key]

        # 淘汰窗口之外的过期时间戳
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= max_requests:
            return False

        bucket.append(now)
        return True

    def reset(self) -> None:
        """清空所有限流计数（用于单元测试隔离）"""
        self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(
    scope: str,
    max_requests: int,
    window_seconds: int,
) -> Callable[[Request], None]:
    """FastAPI 依赖工厂：按 scope + 客户端 IP 执行滑动窗口限流"""

    def dependency(request: Request) -> None:
        client_ip = _get_client_ip(request)
        key = f"{scope}:{client_ip}"
        if not rate_limiter.check(key, max_requests, window_seconds):
            raise TooManyRequestsError

    return dependency

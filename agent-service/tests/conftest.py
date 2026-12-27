import os
from collections.abc import AsyncIterator

# 在导入任何 app.* 模块前预设测试环境变量，确保无 .env 的 CI 环境也能直接收集并运行测试；
# 使用 setdefault 保留本地 .env 中的 DB/Redis 连接配置，便于按需运行 -m integration 真库测试。
os.environ.setdefault("APP_NAME", "insurance-agent-service-test")
os.environ.setdefault("APP_DEBUG", "true")
os.environ.setdefault("DEEPSEEK_API_KEY", "test-deepseek-key-no-network")
os.environ.setdefault("MINERU_TOKEN", "test-mineru-token-no-network")
os.environ.setdefault("DASHSCOPE_API_KEY", "test-dashscope-key-no-network")
os.environ.setdefault(
    "JWT_SECRET_KEY",
    "test-jwt-secret-key-at-least-32-bytes-for-hs256",
)

import httpx
import pytest

from app.core.rate_limit import rate_limiter
from app.main import app


@pytest.fixture(autouse=True)
def _reset_local_state() -> None:
    """每个测试用例前后自动清空本地内存限流桶与 FastAPI 依赖覆盖"""
    rate_limiter.reset()
    yield
    rate_limiter.reset()
    app.dependency_overrides.clear()


@pytest.fixture
async def api_client() -> AsyncIterator[httpx.AsyncClient]:
    """不启动端口、不触发 lifespan 外部连接的进程内 ASGI 测试客户端"""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        yield client

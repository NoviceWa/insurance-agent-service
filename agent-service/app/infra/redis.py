from redis.asyncio import Redis

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 全局异步 Redis 客户端（内部自带连接池，无需每次请求新建连接）
redis_client: Redis = Redis.from_url(
    settings.redis.url,
    decode_responses=True,
    socket_connect_timeout=3,
    socket_timeout=3,
)


async def check_redis() -> None:
    """应用启动时预检 Redis 连通性（Fail Fast）"""
    await redis_client.ping()
    logger.info("Redis连接池初始化成功~✅️")


async def close_redis() -> None:
    """应用关闭时优雅释放 Redis 连接池"""
    await redis_client.aclose()
    logger.info("Redis连接池已关闭")
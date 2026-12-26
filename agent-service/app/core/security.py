from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.exceptions import ApplicationError

import time
from uuid import uuid4

from redis.exceptions import RedisError

from app.core.logging import get_logger
from app.infra.redis import redis_client

logger = get_logger(__name__)

# 1. 密码哈希器（Argon2id 算法，pwdlib 官方推荐）
password_hasher = PasswordHash.recommended()

# 2. Swagger/FastAPI Bearer 认证提取器（auto_error=False 允许我们自行处理兼容逻辑）
bearer_scheme = HTTPBearer(auto_error=False)


class UnauthorizedError(ApplicationError):
    """未登录或访问令牌无效"""

    status_code = 401
    code = "UNAUTHORIZED"
    message = "未登录或访问令牌无效"


def hash_password(password: str) -> str:
    """将明文密码加密为 Argon2 哈希串（存入数据库 password_hash 字段）"""
    return password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """校验明文密码与数据库中的密码哈希是否匹配"""
    return password_hasher.verify(plain_password, password_hash)


def _create_token(
    user_id: int,
    token_type: Literal["access", "refresh"],
    expires_delta: timedelta,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),  # Subject：用户 ID
        "type": token_type,   # 区分 access 和 refresh
        "jti": uuid4().hex,   # JWT ID：唯一编号，用于 Redis 黑名单精准吊销
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(
        payload,
        settings.auth.jwt_secret_key,
        algorithm=settings.auth.jwt_algorithm,
    )


def create_access_token(user_id: int) -> str:
    """签发短期访问令牌（默认 30 分钟）"""
    return _create_token(
        user_id=user_id,
        token_type="access",
        expires_delta=timedelta(minutes=settings.auth.access_token_expire_minutes),
    )


def create_refresh_token(user_id: int) -> str:
    """签发长期刷新令牌（默认 7 天）"""
    return _create_token(
        user_id=user_id,
        token_type="refresh",
        expires_delta=timedelta(days=settings.auth.refresh_token_expire_days),
    )


def decode_token(
    token: str,
    expected_type: Literal["access", "refresh"],
) -> int:
    """解析并校验 JWT，返回 user_id；无效、过期或类型不符时抛出 jwt.InvalidTokenError"""
    payload = jwt.decode(
        token,
        settings.auth.jwt_secret_key,
        algorithms=[settings.auth.jwt_algorithm],
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Token type mismatch")

    sub = payload.get("sub")
    if not sub:
        raise jwt.InvalidTokenError("Missing subject")
    return int(sub)


def decode_token_payload(
    token: str,
    expected_type: Literal["access", "refresh"],
) -> dict:
    """解析并校验 JWT，返回完整 payload（包含 sub、jti、exp）"""
    payload = jwt.decode(
        token,
        settings.auth.jwt_secret_key,
        algorithms=[settings.auth.jwt_algorithm],
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Token type mismatch")

    if not payload.get("sub"):
        raise jwt.InvalidTokenError("Missing subject")
    return payload


def decode_token(
    token: str,
    expected_type: Literal["access", "refresh"],
) -> int:
    """解析并校验 JWT，返回 user_id"""
    payload = decode_token_payload(token, expected_type=expected_type)
    return int(payload["sub"])


async def revoke_token(
    token: str,
    expected_type: Literal["access", "refresh"],
) -> None:
    """将尚未过期的 Token 加入 Redis 黑名单，TTL 设为剩余有效期（到期自动清理）"""
    try:
        payload = decode_token_payload(token, expected_type=expected_type)
    except (jwt.InvalidTokenError, ValueError):
        return  # 已过期或无效的 Token 无需再拉黑

    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return

    ttl = int(exp - time.time())
    if ttl <= 0:
        return

    try:
        await redis_client.set(f"jwt:blacklist:{jti}", "1", ex=ttl)
    except RedisError:
        logger.warning("写入 JWT 黑名单失败（Redis 不可用）", jti=jti)


async def is_token_revoked(jti: str | None) -> bool:
    """检查 Token 是否已被吊销（在 Redis 黑名单中）"""
    if not jti:
        return False
    try:
        return bool(await redis_client.exists(f"jwt:blacklist:{jti}"))
    except RedisError:
        logger.warning("查询 JWT 黑名单失败（Redis 不可用）", jti=jti)
        return False


async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> int:
    """
    获取当前登录用户 ID（严格 JWT Bearer 鉴权 + Redis 黑名单校验）
    """
    if credentials is None:
        raise UnauthorizedError

    try:
        payload = decode_token_payload(credentials.credentials, expected_type="access")
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise UnauthorizedError from exc

    if await is_token_revoked(payload.get("jti")):
        raise UnauthorizedError

    return user_id
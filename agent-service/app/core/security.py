from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.exceptions import ApplicationError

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
        "sub": str(user_id),  # JWT 标准规定 sub（主题/用户标识）为字符串
        "type": token_type,   # 区分 access 和 refresh，防止拿 refresh 当 access 用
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


async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    x_user_id: Annotated[int | None, Header(alias="x-user-id")] = None,
) -> int:
    """
    获取当前登录用户 ID（平滑兼容模式）：
    1. 优先校验 Authorization: Bearer <access_token>
    2. 未传 Authorization 时，暂时回退读取 x-user-id（方便兼容旧前端）
    """
    if credentials is not None:
        try:
            return decode_token(credentials.credentials, expected_type="access")
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise UnauthorizedError from exc

    if x_user_id is not None:
        return x_user_id

    raise UnauthorizedError
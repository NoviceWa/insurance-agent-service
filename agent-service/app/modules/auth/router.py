from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limit import rate_limit
from app.infra.database import get_session
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
)
from app.modules.auth.service import AuthService

from typing import Annotated
from fastapi.security import HTTPAuthorizationCredentials
from app.core.security import bearer_scheme, revoke_token

router = APIRouter(prefix="/api/v1/auth", tags=["认证接口"])


def get_auth_service(
    session: AsyncSession = Depends(get_session),
) -> AuthService:
    return AuthService(session)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    """将 refresh_token 写入 HttpOnly Cookie"""
    response.set_cookie(
        key=settings.auth.refresh_cookie_name,
        value=refresh_token,
        httponly=True,
        secure=settings.auth.refresh_cookie_secure,
        samesite="lax",
        max_age=settings.auth.refresh_token_expire_days * 24 * 60 * 60,
        path="/api/v1/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    """清除 refresh_token Cookie（path 必须与 set_cookie 保持一致）"""
    response.delete_cookie(
        key=settings.auth.refresh_cookie_name,
        httponly=True,
        secure=settings.auth.refresh_cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit("auth_register", max_requests=5, window_seconds=60))],
)
async def register(
    data: RegisterRequest,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """用户注册"""
    auth_response, refresh_token = await service.register(data)
    _set_refresh_cookie(response, refresh_token)
    return auth_response


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit("auth_login", max_requests=10, window_seconds=60))],
)
async def login(
    data: LoginRequest,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """用户登录"""
    auth_response, refresh_token = await service.login(data)
    _set_refresh_cookie(response, refresh_token)
    return auth_response


@router.post(
    "/refresh",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit("auth_refresh", max_requests=20, window_seconds=60))],
)
async def refresh(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    """刷新 access_token"""
    refresh_token = request.cookies.get(settings.auth.refresh_cookie_name)
    auth_response, new_refresh_token = await service.refresh(refresh_token)
    _set_refresh_cookie(response, new_refresh_token)
    return auth_response


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> LogoutResponse:
    """退出登录：清除 Cookie 并将当前双 Token 加入 Redis 黑名单"""
    if credentials is not None:
        await revoke_token(credentials.credentials, expected_type="access")

    refresh_token = request.cookies.get(settings.auth.refresh_cookie_name)
    if refresh_token:
        await revoke_token(refresh_token, expected_type="refresh")

    _clear_refresh_cookie(response)
    return LogoutResponse(ok=True)
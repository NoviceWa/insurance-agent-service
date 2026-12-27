import jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token_payload,
    hash_password,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.modules.auth.exceptions import (
    InactiveUserError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    UserExistsError,
    UserNotFoundError,
)
from app.modules.auth.models import User
from app.modules.auth.repository import UserRepository
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserResponse,
)


class AuthService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = UserRepository(session)

    async def register(
        self,
        data: RegisterRequest,
    ) -> tuple[AuthResponse, str]:
        """用户注册：查重 -> 哈希密码落库 -> 签发双 Token"""
        try:
            async with self.session.begin():
                if await self.repository.exists_by_username_or_email(
                    data.username,
                    data.email,
                ):
                    raise UserExistsError

                user = User(
                    username=data.username,
                    email=data.email,
                    password_hash=hash_password(data.password),
                    display_name=data.username,
                    status="active",
                )
                await self.repository.add(user)
        except IntegrityError as exc:
            raise UserExistsError from exc

        return self._build_auth_result(user)

    async def login(
        self,
        data: LoginRequest,
    ) -> tuple[AuthResponse, str]:
        """用户登录：按用户名或邮箱查用户 -> 校验密码与状态 -> 签发双 Token"""
        user = await self.repository.find_by_username_or_email(data.username)
        if user is None or not verify_password(data.password, user.password_hash):
            raise InvalidCredentialsError

        if user.status != "active":
            raise InactiveUserError

        return self._build_auth_result(user)


    async def refresh(
        self,
        refresh_token: str | None,
    ) -> tuple[AuthResponse, str]:
        """刷新令牌：校验 refresh_token 与黑名单 -> 查库确认用户存在且未被停用 -> 签发新双 Token"""
        if not refresh_token:
            raise InvalidRefreshTokenError

        try:
            payload = decode_token_payload(refresh_token, expected_type="refresh")
            user_id = int(payload["sub"])
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise InvalidRefreshTokenError from exc

        if await is_token_revoked(payload.get("jti")):
            raise InvalidRefreshTokenError

        user = await self.repository.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError
        if user.status != "active":
            raise InactiveUserError

        # 单次消费轮换（Refresh Token Rotation）：签发新令牌前将旧 refresh_token 加入黑名单防重放
        await revoke_token(refresh_token, expected_type="refresh")
        return self._build_auth_result(user)

    def _build_auth_result(self, user: User) -> tuple[AuthResponse, str]:
        access_token = create_access_token(user.id)
        refresh_token = create_refresh_token(user.id)
        auth_response = AuthResponse(
            access_token=access_token,
            user=UserResponse.model_validate(user),
        )
        return auth_response, refresh_token
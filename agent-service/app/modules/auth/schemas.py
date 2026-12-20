from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    """用户注册请求"""

    username: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("username", "email", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("邮箱格式不正确，必须包含 @")
        return value

class LoginRequest(BaseModel):
    """用户登录请求（username 支持用户名或邮箱）"""

    username: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def strip_username(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class UserResponse(BaseModel):
    """对外返回的用户信息（刻意排除 password_hash）"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    display_name: str


class AuthResponse(BaseModel):
    """注册 / 登录 / 刷新接口的统一响应"""

    access_token: str
    token_type: str = "Bearer"
    user: UserResponse


class LogoutResponse(BaseModel):
    """退出登录响应"""

    ok: bool = True
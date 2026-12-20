from app.core.exceptions import ApplicationError


class InvalidRegisterRequestError(ApplicationError):
    """注册参数不合法（用户名为空、邮箱格式错误或密码少于 6 位）"""

    status_code = 400
    code = "INVALID_REGISTER_REQUEST"
    message = "注册信息不合法：用户名不能为空、邮箱需包含@且密码至少6位"


class UserExistsError(ApplicationError):
    """用户名或邮箱已被注册"""

    status_code = 409
    code = "USER_EXISTS"
    message = "用户名或邮箱已存在"


class InvalidCredentialsError(ApplicationError):
    """用户名/邮箱或密码错误"""

    status_code = 400
    code = "INVALID_CREDENTIALS"
    message = "用户名/邮箱或密码错误"


class InvalidRefreshTokenError(ApplicationError):
    """Refresh Token 缺失、无效或已过期"""

    status_code = 401
    code = "INVALID_REFRESH_TOKEN"
    message = "Refresh token is invalid or expired"


class UserNotFoundError(ApplicationError):
    """用户不存在"""

    status_code = 404
    code = "USER_NOT_FOUND"
    message = "用户不存在"


class InactiveUserError(ApplicationError):
    """用户已被停用"""

    status_code = 400
    code = "INACTIVE_USER"
    message = "用户已被停用"
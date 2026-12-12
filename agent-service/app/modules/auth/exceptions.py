

from app.core.exceptions import ApplicationError

class InvalidRegisterRequest(ApplicationError):
    """ 注册信息不符合要求 """
    status_code=400
    code = "INVALID_REGISTER_REQUEST"
    message = '注册参数不合法'

    def __init__(self, message:str|None=None):
        self.message=message or self.message
        super().__init__(self.message)
    

class UserExists(ApplicationError):
    """用户名或邮箱已被注册。"""

    status_code = 409
    code = "USER_EXISTS"
    message = "用户名或邮箱已存在"


class InvalidCredentials(ApplicationError):
    """账号或密码不正确。"""

    status_code = 400
    code = "INVALID_CREDENTIALS"
    message = "用户名/邮箱或密码错误"


class Unauthorized(ApplicationError):
    """缺少登录凭据或访问令牌无效。"""

    status_code = 401
    code = "UNAUTHORIZED"
    message = "无效的 Token"

    def __init__(self, message: str | None = None):
        self.message = message or self.message
        super().__init__(self.message)
    
class InvalidRefreshToken(ApplicationError):
    """刷新令牌缺失、无效或过期。"""

    status_code = 401
    code = "INVALID_REFRESH_TOKEN"
    message = "令牌无效或已过期"


class UserNotFound(ApplicationError):
    """令牌对应的用户已不存在。"""

    status_code = 404
    code = "USER_NOT_FOUND"
    message = "用户不存在"


class InactiveUser(ApplicationError):
    """用户账号已停用。"""

    status_code = 400
    code = "INACTIVE_USER"
    message = "用户已被停用"
from fastapi import APIRouter, Cookie, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.infra.database import get_session
from .schemas import AuthResponse, LoginRequest, LogoutResponse, RegisterRequest
from .service import AuthService

# 认证接口共用这个路径，写入和删除刷新 Cookie 时也使用同一个路径。
AUTH_PATH = "/api/v1/auth"
router = APIRouter(prefix=AUTH_PATH, tags=["认证接口"])


def get_auth_service(session: AsyncSession = Depends(get_session)) -> AuthService:
    # FastAPI 先为当前请求提供数据库会话，再用它创建 AuthService。
    return AuthService(session)


def _set_refresh_cookie(response: Response, token: str) -> None:
    auth = settings.auth
    # 把刷新令牌写入 Set-Cookie 响应头，浏览器收到后负责保存。
    response.set_cookie(
        key="refresh_token",
        value=token,
        httponly=True,  # 页面里的 JavaScript 不能读取这个 Cookie。
        samesite="lax",  # 限制浏览器在跨站请求中携带这个 Cookie。
        secure=auth.cookie_secure,  # HTTPS 部署时开启，本地 HTTP 开发时关闭。
        path=AUTH_PATH,
        max_age=auth.refresh_token_expire_days * 86400,  # Cookie 有效期以秒为单位。
    )


@router.post("/register", response_model=AuthResponse)
async def register(request: RegisterRequest,response: Response,service: AuthService = Depends(get_auth_service)) -> AuthResponse:
    # 注册成功后签发两种令牌：访问令牌随 JSON 返回，刷新令牌写入 Cookie。
    result, token = await service.register(request)
    _set_refresh_cookie(response, token)
    return result


@router.post("/login", response_model=AuthResponse)
async def login(request: LoginRequest,response: Response,service: AuthService = Depends(get_auth_service)) -> AuthResponse:
    # Service 校验账号和密码，路由把刷新令牌写进响应的 Cookie。
    result, token = await service.login(request)
    _set_refresh_cookie(response, token)
    return result


@router.post("/refresh", response_model=AuthResponse)
async def refresh(response: Response,refresh_token: str | None = Cookie(default=None, alias="refresh_token"),service: AuthService = Depends(get_auth_service)) -> AuthResponse:
    # FastAPI 从请求 Cookie 读取旧令牌，验证通过后用新令牌覆盖它。
    result, token = await service.refresh(refresh_token)
    _set_refresh_cookie(response, token)
    return result


@router.post("/logout", response_model=LogoutResponse)
async def logout(response: Response) -> LogoutResponse:
    # 通知浏览器删除刷新 Cookie
    response.delete_cookie("refresh_token", path=AUTH_PATH)
    return LogoutResponse()

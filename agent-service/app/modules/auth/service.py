from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from .exceptions import InactiveUser,InvalidCredentials,InvalidRefreshToken,InvalidRegisterRequest,UserExists,UserNotFound
from .models import User
from .repository import UserRepository
from .schemas import AuthResponse,LoginRequest,RegisterRequest,UserSummary
from .security import create_access_token,create_refresh_token,decode_token,hash_pwd,verify_pwd


DEMO_PLACEHOLDER_HASH = "$2a$12$demo.password.hash.placeholder"
DEMO_DEFAULT_PASSWORD = "123456"

class AuthService:
    def __init__(self,session:AsyncSession):
        self.session = session
        self.repository = UserRepository(session)

    
    async def register(self,request:RegisterRequest)->tuple:
        # 1. 效验用户的用户名和邮箱情况
        username = request.username.strip()
        email = request.email.strip()
        pwd = request.password
        if not username or '@' not in email or len(pwd)<6:
            raise InvalidRegisterRequest("用户名不能为空，邮箱须包含 @，密码至少 6 位")
        if len(username) > 80 or len(email) > 160:
            raise InvalidRegisterRequest("用户名最多 80 字符，邮箱最多 160 字符")
        
        # 2. 查重并写入新用户
        try:
            async with self.session.begin():
                if await self.repository.exists_by_username_or_email(username,email):
                    raise UserExists()
                
                user =User(username=username,email=email,display_name=username,
                           password_hash=await run_in_threadpool(hash_pwd,request.password))
                
                await self.repository.add(user)
                await self.session.flush()
                await self.session.refresh(user)
        except IntegrityError as exc:
            # 同时注册时最终由数据库唯一约束进行拦截
            if getattr(exc.orig,'sqlstate',None) == '23505':
                raise UserExists() from exc
            raise
            
        # 3. 提交成功后签发令牌
        return self._issue_tokens(user)
    async def login(self,request:LoginRequest)->tuple:
        # 1. 检查账号和密码是否为空
        account = request.account.strip()
        if not account or not request.password:
            raise InvalidCredentials()
        
        async with self.session.begin():
            # 2. 支持用户名或邮箱查询
            user = await self.repository.get_by_username_or_email(account)
            if not user:
                raise InvalidCredentials()
            if user.status != "active":
                raise InactiveUser()

            # 3. 让数据库初始化时自带的 demo 账号能首次登录
            if (user.password_hash == DEMO_PLACEHOLDER_HASH and request.password == DEMO_DEFAULT_PASSWORD):
                user.password_hash = await run_in_threadpool(hash_pwd, request.password)
                await self.session.flush()
            elif not await run_in_threadpool(verify_pwd, request.password, user.password_hash):
                raise InvalidCredentials()

        # 4. 签发访问令牌和刷新令牌。
        return self._issue_tokens(user)

    async def refresh(self, refresh_token: str | None) -> tuple:
        # 1. 验证刷新令牌。
        if not refresh_token:
            raise InvalidRefreshToken()
        payload = decode_token(refresh_token, "refresh")

        # 2. 确认用户仍然存在且处于启用状态。
        user = await self.repository.get_by_id(payload["user_id"])
        if user is None:
            raise UserNotFound()
        if user.status != "active":
            raise InactiveUser()

        # 3. 签发新的访问令牌和刷新令牌。
        return self._issue_tokens(user)

    @staticmethod
    def _issue_tokens(user: User) -> tuple[AuthResponse, str]:
        response = AuthResponse(
            access_token=create_access_token(user.id, user.username),
            user=UserSummary.model_validate(user),
        )
        return response, create_refresh_token(user.id, user.username)

            

        

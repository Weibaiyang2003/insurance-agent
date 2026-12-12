from app.common.schemas import BaseSchema
from pydantic import BaseModel,Field
class RegisterRequest(BaseSchema):
    username: str = ""
    email: str = ""
    password: str = ""

class LoginRequest(BaseSchema):
    account: str = Field(default="", description="用户名或用户邮箱")
    password: str = ""

class UserSummary(BaseSchema):
    id:int
    username:str
    email:str
    display_name:str|None

class AuthResponse(BaseModel):
    access_token:str
    token_type:str='Bearer'
    user:UserSummary

class LogoutResponse(BaseModel):
    ok:bool=True

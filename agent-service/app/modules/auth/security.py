from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

import jwt
from fastapi import Header
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import settings
from .exceptions import InvalidRefreshToken, Unauthorized


TokenType = Literal["access", "refresh"]
password_hasher = PasswordHash.recommended()


def hash_pwd(pwd:str)->str:
    return password_hasher.hash(pwd)

def verify_pwd(plain_pwd:str,hash_pwd:str)->bool:
    try:
        return password_hasher.verify(plain_pwd,hash_pwd)
    except UnknownHashError:
        return False
    

def _create_token(user_id:int,username:str,token_type:TokenType,lifetime:timedelta)->str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub":str(user_id),
        'user_id':user_id,
        "username":username,
        "type":token_type,
        'iat':now, # 创建事件
        "exp":now+lifetime,
        'jti':str(uuid4())
    }
    auth = settings.auth

    return jwt.encode(payload,auth.jwt_secret.get_secret_value(),algorithm=auth.jwt_algorithm)

def create_access_token(user_id:int,username:str)->str:
    lifetime = timedelta(minutes=settings.auth.access_token_expire_minutes)
    return _create_token(user_id,username,'access',lifetime)

def create_refresh_token(user_id:int,username:str)->str:
    lifetime = timedelta(settings.auth.refresh_token_expire_days)
    return _create_token(user_id,username,'refresh',lifetime)


def _token_error(expected_type:TokenType,message:str)->Unauthorized|InvalidRefreshToken:
    if expected_type=='refresh':
        # 令牌无效或已过期
        return InvalidRefreshToken()
    return Unauthorized(message)

def decode_token(token:str,expected_type:TokenType)->dict:
    auth =settings.auth
    try:
        payload = jwt.decode(token,auth.jwt_secret.get_secret_value(),algorithms=[auth.jwt_algorithm],
                             options={'require':['sub','iat','exp']})
    except jwt.ExpiredSignatureError:
        raise _token_error(expected_type, "Token 已过期，请重新登录") from None
    except jwt.InvalidTokenError:
        raise _token_error(expected_type, "无效的 Token") from None
    # 访问令牌和刷新令牌各自只能用于对应的接口。
    if payload.get("type") != expected_type:
        raise _token_error(expected_type, "无效的 Token")
    if type(payload.get("user_id")) is not int:
        raise _token_error(expected_type, "无效的认证凭据")
    return payload



def get_current_user_id(authorization:Annotated[str|None,Header()]=None)->int:
    # 请求头是 Bearer token
    parts = authorization.split() if authorization else []
    if len(parts)!=2 or parts[0].lower() !="bearer":
        raise Unauthorized("没有认证请求")
    return decode_token(parts[1],'access')['user_id']

def get_optional_user_id(authorization: Annotated[str | None, Header()] = None,) -> int | None:
    # 留给公开试算接口用。没传 Authorization 就按匿名处理
    if authorization is None:
        return None
    return get_current_user_id(authorization)

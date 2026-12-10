from typing import Annotated

from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import APIRouter, Depends, Request, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent
from app.infra.database import get_session
from .schema import ChatRequest
from .service import ChatService

router = APIRouter(prefix="/api/v1/chat", tags=["与AI对话接口"])


def get_chat_service(
    request: Request,
    session: AsyncSession = Depends(get_session)
):
    # 1.创建ChatService
    agent = request.app.state.agent
    return ChatService(session, agent)

async def get_prepared_chat(
    request: ChatRequest,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatService = Depends(get_chat_service),
) -> dict:
    return await service.prepare_chat(user_id, request)

# sse两步走：
# 1.响应类型response_class=EventSourceResponse，标记响应格式是event_stream格式
# 2.返回值必须用ServerSentEvent包装

@router.post("", response_class=EventSourceResponse)
async def chat(
    request: ChatRequest,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatService=Depends(get_chat_service),
    prepared: dict=Depends(get_prepared_chat)
):
    # Generator, 用yield不断生成内容，形成动态列表
    async for sse in service.chat_stream(user_id, request,prepared=prepared):
        yield sse

# from asyncio import sleep
# import asyncio
# from app.modules.chat.schema import ChatRequest
# from .service import ChatService
# from typing import Annotated
# from app.infra.database import get_session
# from fastapi import APIRouter,Request,Header,Depends
# from fastapi.sse import EventSourceResponse,ServerSentEvent
# router = APIRouter(prefix='/api/v1/chat',tags=['与AI对话的接口'])

# # 复用---agent和数据库会话连接
# def get_chat_service(http_request:Request,session=Depends(get_session)):
#     # http_request当前请求处理的http对象---访问请求头，以及通过.app访问应用
#     return ChatService(session,http_request.app.state.agent)

# @router.post("",response_class=EventSourceResponse)
# # EventSourceResponse---继承流式响应StreamingResponse-----更适合ai聊天
# async def chat(request:ChatRequest,
#                user_id:Annotated[int,Header(alias=('x-user-id'))],
#                 service=Depends(get_chat_service)):
#     # 不断的返回sse响应内容-- Generator, 用yield不断生成内容，形成动态列表
#     async for content in service.chat_stream(user_id,request):
#         yield content
from typing import Annotated

from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.auth.security import get_current_user_id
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
    user_id: int = Depends(get_current_user_id),
    service: ChatService = Depends(get_chat_service),
) -> dict:
    return await service.prepare_chat(user_id, request)

# sse两步走：
# 1.响应类型response_class=EventSourceResponse，标记响应格式是event_stream格式
# 2.返回值必须用ServerSentEvent包装

@router.post("", response_class=EventSourceResponse)
async def chat(
    request: ChatRequest,
    user_id: int = Depends(get_current_user_id),
    service: ChatService=Depends(get_chat_service),
    prepared: dict=Depends(get_prepared_chat)
):
    # Generator, 用yield不断生成内容，形成动态列表
    async for sse in service.chat_stream(user_id, request,prepared=prepared):
        yield sse


from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage,HumanMessage,ToolMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4
from app.common.clause_sources import (
    add_clause_sources_to_index,
    find_referenced_clause_sources,
)
from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from .schema import ChatRequest
import asyncio
from app.core.logging import get_logger
logger = get_logger(__name__)

def collect_additional_info(messages: list,user_message_id: str,sent_items: set,) -> list[dict]:
    """提取本轮工具数据，并补回本轮回答再次引用的历史条款来源。"""

    # sent_items 避免重复状态快照和父子图事件反复发送同一张卡片、同一条来源。
    # 找到最后一条用户消息。
    last_user_index = -1
    for index, message in enumerate(messages):
        if isinstance(message, HumanMessage):
            last_user_index = index

    # 只处理当前请求这一轮。
    if last_user_index < 0 or messages[last_user_index].id != user_message_id:
        return []

    packets = []

    # 只检查本轮用户消息之后产生的消息。
    for message in messages[last_user_index + 1:]:
        if not isinstance(message, ToolMessage):
            continue
        if message.status != "success":
            continue
        if not isinstance(message.artifact, dict):
            continue

        for field, id_field in (
            ("clause_sources", "source_id"),
            ("candidate_products", "id"),
        ):
            fresh = []

            for item in message.artifact.get(field) or []:
                item_id = item.get(id_field)
                if item_id is None:
                    continue

                key = (field, str(item_id))
                if key in sent_items:
                    continue

                sent_items.add(key)
                fresh.append(item)
            # 条款和产品分别组成事件数据，匹配当前前端的解析方式。
            if fresh:
                packets.append({field: fresh})

    # 本轮可能没有重新调用工具，而是直接引用之前检索过的条款。
    answer_text = "\n".join(
        message.text
        for message in messages[last_user_index + 1:]
        if isinstance(message, AIMessage) and not message.tool_calls
    )
    if answer_text:
        source_index: dict[str, dict] = {}
        add_clause_sources_to_index(messages, source_index)
        fresh_sources = []
        for source in find_referenced_clause_sources(answer_text, source_index):
            key = ("clause_sources", str(source["source_id"]))
            if key not in sent_items:
                sent_items.add(key)
                fresh_sources.append(source)
        # 只补充实际引用的旧条款，产品卡片仍由本轮工具结果提供。
        if fresh_sources:
            packets.append({"clause_sources": fresh_sources})

    return packets



class ChatService:

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.agent = agent
        self.session = session
        self.repository = ChatThreadRepository(session)

    async def chat_stream(self, user_id: int, request: ChatRequest):
        """实现Agent流式对话的函数"""

        # 1.校验，判断当前thread_id是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, request.thread_id)
        if not chat_thread:
            # 指定会话不属于当前用户
            raise ChatThreadNotFound()
        # 结束校验产生的只读隐式事务，避免在 LLM 长流期间占用数据库连接
        await self.session.rollback()

        # 2.组织消息
        user_message = HumanMessage(content=request.message,id=str(uuid4()),)
        _input = {"messages": [user_message]}

        # 每个请求单独记录，不同轮次互不影响。
        sent_items = set()

        # 3.组织config，实现会话记忆
        config = {"configurable": {"thread_id": str(request.thread_id)}}



        # 4.调用Agent实现流式输出，并兜底运行时的异常情况
        try:
            stream = await self.agent.astream_events(
                _input,
                config,
                version="v3"
            )

            # 5.返回结果
            async with stream:
                # 使退出流式输出后自动关闭资源
                async for event in stream:
                    # 判断事件类型，可以是messages、interrupts等等
                    method = event.get('method')
                    event_data = event.get("params",{}).get("data")
                    if method == "values":
                        if not isinstance(event_data,dict):
                            continue
                        packets = collect_additional_info(event_data.get("messages",[]),user_message.id,sent_items)
                        for packet in packets:
                            yield ServerSentEvent(event='additional_info',data=packet)
                    # raw_data = event.get("params", {}).get("data")
                    elif method == "messages":
                        if not event_data:
                            continue
                        data = event_data[0]
                        if isinstance(data, AIMessage):
                            # 排除工具调用中的中间消息和空文本消息
                            if not data.tool_calls and data.text:
                                yield ServerSentEvent(data=data.text, event="message")
                        elif isinstance(data, dict):
                            delta = data.get("delta")
                            if isinstance(delta, dict) and delta.get("text"):
                                yield ServerSentEvent(data=delta["text"], event="message")
            
        except asyncio.CancelledError:
            logger.info(
                "客户端取消流式对话",
                user_id=user_id,
                thread_id=str(request.thread_id),
            )
            raise
        except Exception:
            logger.exception(
                "流式对话执行异常",
                user_id=user_id,
                thread_id = str(request.thread_id)
            )
            payload = {
                    "code": "STREAM_ERROR",
                    "message": "对话生成失败，请稍后重试",
                }
            yield ServerSentEvent(data=payload, event="error")
            return
        # . 对话正常结束后刷新会话活跃时间（单点异常不影响已生成的回答）
        try:
            await self.repository.touch(user_id, request.thread_id)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            logger.exception(
                "更新会话活跃时间失败",
                user_id=user_id,
                thread_id=str(request.thread_id),
            )

        yield ServerSentEvent(data="END", event="done")

from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage,HumanMessage,ToolMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4
from app.infra.tracing import get_langfuse_handler
from app.common.clause_sources import (
    add_clause_sources_to_index,
    find_referenced_clause_sources,
)
from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from .schema import ChatRequest
import asyncio,json
from langgraph.types import Command
from app.core.logging import get_logger
from app.common.interrupts import extract_pending_interrupt,iter_state_message_lists
from .exceptions import ChatInterruptPending, ChatInterruptNotFound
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
            ("plan_items", "id"),
            ("policies", "id"),
        ):
            fresh = []

            for item in message.artifact.get(field) or []:
                if not isinstance(item,dict):
                    continue
                item_id = item.get(id_field)
                if item_id is None:
                    continue

                key = (field, str(item_id))
                if key in sent_items:
                    continue

                sent_items.add(key)
                fresh.append(item)
            # 各类卡片分别发送，匹配前端对 additional_info 的解析。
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

def build_auto_thread_title(message: str | None, max_length: int = 20) -> str | None:
    """从第一条有效业务消息生成标题。"""
    title = " ".join((message or "").split())
    if not title:
        return None

    from app.agents.intent_router import match_social_intent

    if match_social_intent(title):
        return None
    return title[:max_length]

class ChatService:

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.agent = agent
        self.session = session
        self.repository = ChatThreadRepository(session)



    async def prepare_chat(self,user_id:int,request:ChatRequest)->dict:
        # 在正式进行sse之前，检查会话归属和待审批状态

        # 1. 效验指定会话是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id,request.thread_id)
        if not chat_thread:
            raise ChatThreadNotFound()
        # 结束会话归属查询产生的只读事务，让数据库连接及时归还连接池,只有读，没有对数据库的写入
        await self.session.rollback()

        # 2. 读取主图以及子图的中断状态
        # 组织config，实现会话记忆
        # 让工具知道查询、保存谁的方案,LangChain 调用工具时，会把运行配置注入RunnableConfig
        config = {
            "configurable":{
                'thread_id':str(request.thread_id),
                'user_id':user_id,
            }
        }
        # 取会话状态中的快照信息--审批可能暂停在保险顾问子图里，需要一起读取子图状态
        snapshot = await self.agent.aget_state(config=config,subgraphs=True)

        pending = extract_pending_interrupt(state_snapshot=snapshot)

        # 3. 审批请求必须有待处理的中断，普通消息必须没有
        if request.decision:
            if not pending:
                raise ChatInterruptNotFound()
        elif pending:
            raise ChatInterruptPending()
        
        # 构造新消息/恢复执行时，复用本次的读取结果
        return {"config":config,"snapshot":snapshot}

    async def chat_stream(self, user_id: int, request: ChatRequest,prepared:dict|None=None):
        """实现Agent流式对话的函数"""

        # 1. 正式聊天前的准备
        if not prepared:
            prepared = await self.prepare_chat(user_id,request)
        config = prepared['config']
        snapshot = prepared['snapshot']

        # 每个轮次单独记录，互不影响
        sent_items = set()

        # 初始化本轮的卡片列表
        deferred_cards: list[dict] = []

        # 父图和子图可能重复报告同一个中断，每次请求只发送一次。
        sent_interrupts = set()

        # 2.组织消息
        if request.decision:
            # 审批属于原来的那一轮对话，沿用最近的一条用户消息
            previous_messages = snapshot.values.get('messages',[])
            lastest_user_message = next((message for message in reversed(previous_messages) if isinstance(message,HumanMessage)),None)
            user_message_id = lastest_user_message.id if lastest_user_message else None

            # 恢复前的卡片已经发送过，只登记去重，不再次发送
            for message in iter_state_message_lists(snapshot):
                collect_additional_info(message,user_message_id,sent_items)
            # 把审批结果交回暂停的打断处 
            _input = Command(resume=request.decision.model_dump(exclude_none=True))

            """
            暂停前：候选产品、条款已经展示
            恢复前：把这些数据登记为“已发送”
            恢复后：跳过旧数据，发送新保存的 plan_items
            """
        else:
            user_message = HumanMessage(content=request.message,id=str(uuid4()),)
            user_message_id = user_message.id
            _input = {"messages": [user_message]}


        

        # 4.调用Agent实现流式输出，并兜底运行时的异常情况
        try:
            handler = get_langfuse_handler()
            if handler is not None:
                config = {
                    **config,
                    "run_name": "insurance-agent",
                    "callbacks": [handler],
                    "metadata": {
                        **config.get("metadata", {}),
                        "langfuse_session_id": str(request.thread_id),
                        "langfuse_user_id": str(user_id),
                    },
                }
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
                    params = event.get("params") or {}
                    event_data = params.get("data")
                    if method == "values":
                        if isinstance(event_data,dict):
                            packets = collect_additional_info(
                                event_data.get("messages") or [], user_message_id, sent_items
                            )
                            for packet in packets:
                                if "clause_sources" in packet:
                                    # 条款来源一收到就发送到前端，前端可以渲染可点击角标
                                    yield ServerSentEvent(event="additional_info", data=packet)
                                else:
                                    deferred_cards.append(packet)
                        # 中断信息在params.interrupts中，不在data中
                        for pending in params.get("interrupts") or []:
                            interrupt_data = extract_pending_interrupt({'interrupts':[pending]})
                            if not interrupt_data:
                                continue
                            interrupt_id = pending.get('id') if isinstance(pending,dict) else getattr(pending,'id',None)
                            key = str(interrupt_id) if interrupt_id else json.dumps(interrupt_data,ensure_ascii=False,sort_keys=True)

                            if key in sent_interrupts:
                                continue
                            sent_interrupts.add(key)
                            for packet in deferred_cards:
                                yield ServerSentEvent(event="additional_info", data=packet)
                            deferred_cards.clear()
                            yield ServerSentEvent(event="interrupt", data=interrupt_data)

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
            # 正文输出完成后，按收集顺序发送剩余卡片。
            for packet in deferred_cards:
                yield ServerSentEvent(event="additional_info", data=packet)
            deferred_cards.clear()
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
        # 对话正常结束后刷新会话活跃时间（单点异常不影响已生成的回答）
        try:
            auto_title = None if request.decision else build_auto_thread_title(request.message)
            await self.repository.touch(user_id, request.thread_id, auto_title=auto_title)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            logger.exception(
                "更新会话活跃时间失败",
                user_id=user_id,
                thread_id=str(request.thread_id),
            )

        yield ServerSentEvent(data="END", event="done")

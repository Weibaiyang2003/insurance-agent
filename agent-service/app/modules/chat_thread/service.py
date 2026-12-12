from langchain_core.messages import HumanMessage, AIMessage,ToolMessage,BaseMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession
from app.common.clause_sources import (
    add_clause_sources_to_index,
    find_referenced_clause_sources,
)
from app.common.interrupts import extract_pending_interrupt

from .exceptions import ChatThreadNotFound
from .repository import ChatThreadRepository
from .models import ChatThread
from .schemas import ChatHistoryResponse, ChatMessageResponse

class ChatThreadService:

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.session = session
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def add(self, user_id: int , title: str) -> ChatThread:
        # 用上下文管理，开启事务，运行完成，自动commit，出现异常，自动rollback
        async with self.session.begin():
            # 创建对象，对象 映射 到数据库 一条数据
            chat_thread = ChatThread(user_id = user_id, title = title)
            # 新增对象，就是插入一条数据
            await self.repository.add(chat_thread)

            await self.session.flush()
            await self.session.refresh(chat_thread)

            return chat_thread

    async def list_by_user(self, user_id: int):
        return await self.repository.list_by_user_id(user_id)

    async def remove(self, user_id: int, id: str):
        async with self.session.begin():
            # 1.查询会话，校验会话是否属于当前用户
            chat_thread = await self.repository.required_owner(user_id, id)
            if not chat_thread:
                raise ChatThreadNotFound()
            # 2.删除会话的历史消息（State的所有的快照）
            await self.agent.checkpointer.adelete_thread(id)
            # 3.删除会话
            await self.repository.delete(chat_thread)

    async def rename(self, user_id: int , id: str, title: str):
        async with self.session.begin():
            # 1.查询会话，校验会话是否属于当前用户
            chat_thread = await self.repository.required_owner(user_id, id)
            if not chat_thread:
                # raise:扔出去一个异常，代码会立刻终止，结束运行，把异常扔给调用者
                # 自定义异常
                raise ChatThreadNotFound()
            # 2.修改标题
            chat_thread.title = title
            # 3.刷新数据
            await self.session.flush()
            await self.session.refresh(chat_thread)
            # 4.返回
            return chat_thread

    @staticmethod
    def build_history_messages(raw_messages: list[BaseMessage]) -> list[ChatMessageResponse]:
        """ 把 Checkpointer 消息转换成前端需要的会话历史。"""

        # 每遇到一条用户消息，就开始新的一轮。
        # 用户消息1 → AI调用工具 → 工具结果 → AI最终回答1
        # 用户消息2 → AI最终回答2
        turns: list[list[BaseMessage]] = []
        

        for message in raw_messages:
            if isinstance(message, HumanMessage):
                turns.append([message])
            elif turns:
                turns[-1].append(message)

        history = []

        # 随轮次累积已经出现的来源，供后续回答再次引用。
        source_index: dict[str, dict] = {}

        for turn in turns:
            add_clause_sources_to_index(turn, source_index)
            history.append(ChatMessageResponse(role="user",content=turn[0].text))

            # 从后向前找到本轮最后一条非空回答。
            # 带 tool_calls 的 AI 消息属于调用工具的中间过程。
            # next(..., None) :没有匹配项时返回 None。
            answer = next(
                (message
                    for message in reversed(turn)
                    if isinstance(message, AIMessage)
                    and not message.tool_calls
                    and message.text
                ),
                None,
            )

            if answer is None:
                continue

            additional_info = {
                "clause_sources": [],
                "candidate_products": [],
            }
            # 每轮单独去重，下一轮仍然可以引用相同条款或产品。
            seen = set()

            for message in turn:
                if not isinstance(message, ToolMessage):
                    continue

                # 只提取成功的工具结果中的结构化数据。
                if message.status != "success" or not isinstance(message.artifact, dict):
                    continue

                for field, id_field in (
                    ("clause_sources", "source_id"),
                    ("candidate_products", "id"),
                    ("plan_items", "id"),
                    ("policies", "id"),
                ):
                    for item in message.artifact.get(field) or []:
                        if not isinstance(item, dict):
                            continue

                        item_id = item.get(id_field)
                        if item_id is None:
                            continue

                        # 字段名也参与去重，区分条款与产品。
                        key = (field, str(item_id))
                        if key in seen:
                            continue

                        seen.add(key)
                        # 有方案项或保单时才创建对应列表，避免给普通聊天附上空卡片。
                        additional_info.setdefault(field, []).append(item)

            # 回答可以复用之前检索过的条款；只补回实际引用且尚未添加的来源。
            # source_index 按轮累积，因此不会用后续轮次的工具结果填充早期回答。
            for source in find_referenced_clause_sources(answer.text, source_index):
                key = ("clause_sources", str(source["source_id"]))
                if key not in seen:
                    seen.add(key)
                    additional_info["clause_sources"].append(source)

            # 将本轮工具结果和实际引用的历史条款附到最终回答上。
            history.append(
                ChatMessageResponse(
                    role="assistant",
                    content=answer.text,
                    additional_info=additional_info,
                )
            )

        return history



    async def get_chat_history(self, user_id: int, thread_id: str):
        # 1.校验当前会话是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, thread_id)
        if not chat_thread:
            # raise: 就是指扔出去一个异常，代码会立刻终止，结束运行，把异常扔给调用者
            raise ChatThreadNotFound()
        # 结束归属查询产生的只读事务，释放连接
        await self.session.rollback()
        # 2.查询会话历史
        config = {"configurable": {"thread_id": thread_id,'user_id':user_id}}
        state_snapshot = await self.agent.aget_state(config,subgraphs=True)

        # 3.封装历史消息--- 按轮次恢复正文、条款来源和产品卡片
        raw_messages = state_snapshot.values.get('messages', [])
        messages = self.build_history_messages(raw_messages)

        return ChatHistoryResponse(
            thread_id = thread_id,
            messages = messages,
            interrupt=extract_pending_interrupt(state_snapshot)
        )

            

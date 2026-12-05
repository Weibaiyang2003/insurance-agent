import json
from fastapi.sse import ServerSentEvent
from langchain.messages import HumanMessage
from langchain_core.messages import AIMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from .schema import ChatRequest
import asyncio
from app.core.logging import get_logger
logger = get_logger(__name__)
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
        _input = {"messages": [HumanMessage(request.message)]}

        # 3.组织config，实现会话记忆
        config = {"configurable": {"thread_id": request.thread_id}}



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
                    if event.get('method')!='messages':
                        continue
                    raw_data = event.get("params", {}).get("data")
                    if not raw_data:
                        continue
                    data = raw_data[0]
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
            payload = json.dumps(
                {"code": "STREAM_ERROR", "message": "对话生成失败，请稍后重试"},
                ensure_ascii=False,
            )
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
# class ChatService:
#     def __init__(self,session:AsyncSession,agent:CompiledStateGraph):
#         self.agent = agent
#         self.repository = ChatThreadRepository(session)
    
#     async def chat_stream(self,user_id:int,request:ChatRequest):
#         """ 
#         实现agent流式会话的功能
#         """
#         # 1. 效验---判断当前thread_id是否属于当前用户
#         chat_thread = await self.repository.required_owner(user_id,request.thread_id)
#         if not chat_thread:
#             # 说明会话不属于当前用户----》抛出异常
#             raise ChatThreadNotFound()
#         # 2. 组织消息
#         input = {"messages":[HumanMessage(request.message)]}
#         # 3. 组织cofig----用来存储短期记忆
#         config = {"configurable":
#                   {"thread_id":request.thread_id}
#         }

        # 4. 调用agent
        # stream = await self.agent.astream_events(
        #     input,
        #     config=config,
        #     version="v3"
        # )

        # async for message in stream.messages:
        #     async for chunk in message.text:
        #         yield ServerSentEvent(data=chunk,event='message')
        # yield ServerSentEvent(data='END',event='done')
from sqlalchemy import select,update,func,case
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat_thread.models import ChatThread
from uuid import UUID

DEFAULT_THREAD_TITLES = ("保险咨询", "新会话")
class ChatThreadRepository:

    def __init__(self, session:AsyncSession):
        self.session = session
    

    async def touch(self, user_id: int, thread_id: UUID | str, auto_title: str | None = None) -> None:
            """更新活跃时间，标题仍为占位值时自动命名。"""
            stmt = (
                update(ChatThread)
                .where(ChatThread.id == thread_id, ChatThread.user_id == user_id)
                .values(updated_at=func.now())
            )
            if auto_title:
                stmt = stmt.values(
                    title=case(
                        (ChatThread.title.in_(DEFAULT_THREAD_TITLES), auto_title),
                        else_=ChatThread.title,
                    )
                )
            await self.session.execute(stmt)

    async def add(self, chat_thread: ChatThread):
        self.session.add(chat_thread)

    async def list_by_user_id(self, user_id: int):
        # 1.根据user_id查询会话
        threads = await self.session.scalars(
            # SELECT * FROM chat_threads WHERE user_id = 1 ORDER BY update_at DESC
            select(ChatThread)
            .where(ChatThread.user_id == user_id)
            .order_by(
                # 先按更新时间降序，再按创建时间降序
                ChatThread.updated_at.desc(),
                ChatThread.created_at.desc()
            )
        )
        # 2.返回列表
        return threads.all()

    async def delete(self, chat_thread: ChatThread):
        # 删除会话
        await self.session.delete(chat_thread)

    async def required_owner(self, user_id: int, id: str) -> ChatThread:
        """校验指定会话是否属于指定用户"""

        # 查不到返回None
        return await self.session.scalar(
            # SELECT * FROM chat_threads WHERE user_id = 1 AND id = '32'
            select(ChatThread)
            .where(ChatThread.id == id, ChatThread.user_id == user_id)
        )
    
    

# class ChatThreadRepository:
#     def __init__(self,session:AsyncSession):
#         self.session = session
#     async def add(self,user_id:int,title:str) -> ChatThread:
#         chat_thread = ChatThread(user_id=user_id,title=title)
#         # 新增orm对象
#         self.session.add(chat_thread)
#         await self.session.commit()
#         await self.session.refresh(chat_thread)
#         return chat_thread


    
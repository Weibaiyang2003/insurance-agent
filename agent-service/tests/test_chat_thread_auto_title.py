import os
import unittest
from contextlib import aclosing
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import engine
from app.modules.chat.schema import ChatRequest
from app.modules.chat.service import ChatService, build_auto_thread_title
from app.modules.chat_thread.models import ChatThread
from app.modules.chat_thread.repository import ChatThreadRepository


class AutoThreadTitleTests(unittest.TestCase):
    def test_empty_messages_and_social_greetings_are_skipped(self):
        for message in (None, "", " \n\t ", "你好！", "在吗", "谢谢", "再见"):
            with self.subTest(message=message):
                self.assertIsNone(build_auto_thread_title(message))

    def test_whitespace_is_collapsed_and_long_titles_are_truncated(self):
        self.assertEqual(build_auto_thread_title("  我想咨询\n\t医疗险  "), "我想咨询 医疗险")
        self.assertEqual(build_auto_thread_title("重疾险" * 8), "重疾险" * 6 + "重疾")
        self.assertEqual(build_auto_thread_title("你好，想咨询医疗险"), "你好，想咨询医疗险")


class ChatStreamAutoTitleTests(unittest.IsolatedAsyncioTestCase):
    async def test_touch_receives_title_only_for_business_messages(self):
        cases = [
            ({"message": "我想咨询医疗险"}, "我想咨询医疗险"),
            ({"message": "你好"}, None),
            ({"decision": {"action": "approve"}}, None),
        ]
        for fields, expected_title in cases:
            with self.subTest(fields=fields):
                stream = MagicMock()
                stream.__aiter__.return_value = []
                agent = SimpleNamespace(astream_events=AsyncMock(return_value=stream))
                session = AsyncMock()
                service = ChatService(session, agent)
                service.repository.touch = AsyncMock()
                request = ChatRequest(
                    thread_id="10000000-0000-4000-8000-000000000001",
                    **fields,
                )
                prepared = {"config": {}, "snapshot": SimpleNamespace(values={"messages": []})}

                async with aclosing(service.chat_stream(1, request, prepared)) as events:
                    self.assertEqual((await anext(events)).event, "done")
                    service.repository.touch.assert_awaited_once_with(
                        1, request.thread_id, auto_title=expected_title,
                    )
                    session.commit.assert_awaited_once_with()


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class ChatThreadAutoTitlePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def test_touch_only_names_placeholder_titles_once(self):
        self.addAsyncCleanup(engine.dispose)
        old_updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                async with AsyncSession(bind=conn, join_transaction_mode="create_savepoint") as session:
                    thread = ChatThread(user_id=1, title="保险咨询", updated_at=old_updated_at)
                    new_thread = ChatThread(user_id=1, title="新会话")
                    custom = ChatThread(user_id=1, title="我的医疗保障")
                    session.add_all([thread, new_thread, custom])
                    await session.flush()
                    thread_ids = [thread.id, new_thread.id, custom.id]
                    repository = ChatThreadRepository(session)

                    await repository.touch(1, thread.id)
                    await session.refresh(thread)
                    self.assertEqual(thread.title, "保险咨询")
                    self.assertGreater(thread.updated_at, old_updated_at)

                    await repository.touch(1, thread.id, auto_title="我想咨询医疗险")
                    await repository.touch(1, thread.id, auto_title="后续还有一个问题")
                    await session.refresh(thread)
                    self.assertEqual(thread.title, "我想咨询医疗险")

                    await repository.touch(1, new_thread.id, auto_title="如何申请理赔")
                    await repository.touch(1, custom.id, auto_title="系统生成标题")
                    await session.refresh(new_thread)
                    await session.refresh(custom)
                    self.assertEqual(new_thread.title, "如何申请理赔")
                    self.assertEqual(custom.title, "我的医疗保障")
                    await session.commit()
            finally:
                await outer.rollback()

            result = await conn.scalars(select(ChatThread.id).where(ChatThread.id.in_(thread_ids)))
            self.assertEqual(result.all(), [])

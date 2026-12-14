import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch, sentinel

from pydantic import SecretStr

from app.core.config import LangfuseSettings
from app.infra import tracing
from app.modules.chat.schema import ChatRequest
from app.modules.chat.service import ChatService


class TracingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tracing, "_client", None))
        self.addCleanup(tracing.close_tracing)
        self.client_factory = self.enterContext(patch("langfuse.Langfuse"))
        self.handler_factory = self.enterContext(patch("langfuse.langchain.CallbackHandler"))

    def test_disabled_or_missing_keys_skips_client(self):
        for config in (
            LangfuseSettings(_env_file=None, LANGFUSE_TRACING_ENABLED=False),
            LangfuseSettings(
                _env_file=None, LANGFUSE_TRACING_ENABLED=True,
                LANGFUSE_PUBLIC_KEY=None, LANGFUSE_SECRET_KEY=None,
            ),
        ):
            with self.subTest(enabled=config.enabled), patch.object(tracing.settings, "langfuse", config):
                self.assertIsNone(tracing.get_langfuse_handler())
                tracing.close_tracing()
        self.client_factory.assert_not_called()
        self.handler_factory.assert_not_called()

    def test_requests_share_client_but_get_separate_handlers(self):
        config = LangfuseSettings(
            _env_file=None, LANGFUSE_TRACING_ENABLED=True,
            LANGFUSE_PUBLIC_KEY="pk-lf-test", LANGFUSE_SECRET_KEY=SecretStr("sk-lf-test"),
        )
        self.handler_factory.side_effect = [sentinel.handler_a, sentinel.handler_b]
        with patch.object(tracing.settings, "langfuse", config):
            first = tracing.get_langfuse_handler()
            second = tracing.get_langfuse_handler()

        self.assertIs(first, sentinel.handler_a)
        self.assertIsNot(first, second)
        self.client_factory.assert_called_once()
        self.assertEqual(self.handler_factory.call_args_list, [call(public_key="pk-lf-test")] * 2)
        tracing.close_tracing()
        tracing.close_tracing()
        self.assertIsNone(tracing._client)
        self.assertEqual(self.client_factory.return_value.method_calls, [call.flush(), call.shutdown()])


class ChatStreamTracingTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_passes_session_and_user_metadata(self):
        stream = MagicMock()
        stream.__aiter__.return_value = []
        agent = SimpleNamespace(astream_events=AsyncMock(return_value=stream))
        service = ChatService(AsyncMock(), agent)
        service.repository.touch = AsyncMock()
        request = ChatRequest(thread_id="10000000-0000-4000-8000-000000000001", message="在吗")
        prepared = {"config": {"configurable": {"user_id": 42}}, "snapshot": None}
        with patch("app.modules.chat.service.get_langfuse_handler", return_value=sentinel.handler):
            events = [event.event async for event in service.chat_stream(42, request, prepared)]

        self.assertEqual(events, ["done"])
        config = agent.astream_events.await_args.args[1]
        self.assertEqual(config["callbacks"], [sentinel.handler])
        self.assertEqual(config["metadata"], {
            "langfuse_session_id": str(request.thread_id),
            "langfuse_user_id": "42",
        })

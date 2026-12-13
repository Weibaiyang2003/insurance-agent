"""用本机 PostgreSQL 和模拟模型验收理赔工具、v3 SSE 与历史恢复。"""

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agents.claim_tools import get_claim_guide, list_my_claims, list_my_policies
from app.agents.llm import EmptyNameSafeChatOpenAI
from app.agents.schemas import RouteResult
from app.infra.database import engine, get_session
from app.modules.auth.security import create_access_token


MEDICAL_POLICY = "10000000-0000-0000-0000-000000000001"
DOWNLOAD_URI = "/api/v1/claim-guides/application-form"


def mock_model_transport(replies):
    """按预设回复模拟 OpenAI 流，其中工具参数续片的名称为空。"""
    script = iter(enumerate(replies, start=1))

    def completion(request):
        payload = json.loads(request.content)
        if not payload.get("stream"):
            raise AssertionError("理赔模型请求应使用流式输出")
        index, reply = next(script)
        if isinstance(reply, str):
            deltas = [{"role": "assistant", "content": reply}]
            finish_reason = "stop"
        else:
            name, args = reply
            arguments = json.dumps(args)
            deltas = [
                {"role": "assistant", "tool_calls": [{
                    "index": 0, "id": f"call_{index}", "type": "function",
                    "function": {"name": name, "arguments": arguments[:1]},
                }]},
                {"tool_calls": [{
                    "index": 0, "function": {"name": "", "arguments": arguments[1:]},
                }]},
            ]
            finish_reason = "tool_calls"

        frames = [
            {
                "id": f"chatcmpl-{index}",
                "model": "mock-claim",
                "object": "chat.completion.chunk",
                "created": 1,
                "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
            }
            for delta, reason in [(delta, None) for delta in deltas] + [({}, finish_reason)]
        ]
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
            + "data: [DONE]\n\n",
        )

    return httpx.MockTransport(completion)


class ClaimToolContractTests(unittest.IsolatedAsyncioTestCase):
    def test_llm_parameters_exclude_config_and_user_id(self):
        for tool, expected in (
            (list_my_policies, {"status"}),
            (list_my_claims, {"policy_id", "status"}),
            (get_claim_guide, {"policy_id"}),
        ):
            with self.subTest(tool=tool.name):
                properties = tool.tool_call_schema.model_json_schema()["properties"]
                self.assertEqual(set(properties), expected)

    async def test_missing_user_and_invalid_policy_id_are_tool_messages(self):
        missing = await list_my_policies.ainvoke(
            {"type": "tool_call", "id": "missing-user", "name": "list_my_policies", "args": {}},
            config={"configurable": {}},
        )
        self.assertIn("缺少用户信息", missing.content)
        self.assertEqual(missing.artifact, {})

        for tool in (list_my_claims, get_claim_guide):
            with self.subTest(tool=tool.name):
                result = await tool.ainvoke(
                    {"policy_id": "POL-DEMO-2026-0001"},
                    config={"configurable": {"user_id": 1}},
                )
                self.assertIn("保单 ID 格式不正确", result)
                self.assertIn("list_my_policies", result)


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class ClaimAgentPostgresFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.addAsyncCleanup(engine.dispose)
        conn = await engine.connect()
        self.addAsyncCleanup(conn.close)
        outer = await conn.begin()

        async def rollback_and_check_thread():
            await outer.rollback()
            if self.thread_id is not None:
                self.assertIsNone(await conn.scalar(
                    text("select id from chat_threads where id = :id"), {"id": UUID(self.thread_id)}
                ))

        self.thread_id = None
        self.addAsyncCleanup(rollback_and_check_thread)
        self.session_factory = async_sessionmaker(
            conn, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        self.enterContext(patch("app.agents.claim_tools.AsyncSessionFactory", self.session_factory))

    async def test_claim_progress_and_guide_use_current_user(self):
        config = {"configurable": {"user_id": 1}}
        policy_result = await list_my_policies.ainvoke(
            {"type": "tool_call", "id": "policy-summary", "name": "list_my_policies", "args": {}},
            config=config,
        )
        policy_summary = next(
            row for row in json.loads(policy_result.content) if row["policy_id"] == MEDICAL_POLICY
        )
        self.assertNotIn("insured_phone", policy_summary)
        self.assertTrue(any(
            row["id"] == MEDICAL_POLICY and "insured_phone" in row
            for row in policy_result.artifact["policies"]
        ))
        claims = json.loads(await list_my_claims.ainvoke({}, config=config))
        demos = {claim["claim_number"]: claim for claim in claims}
        medical = demos["CLM-DEMO-2026-0001"]
        self.assertEqual(medical["status_message"], "保险公司正在审核材料，可能要求补充资料")
        self.assertIsNone(medical["amount"])
        self.assertEqual(demos["CLM-DEMO-2025-0002"]["status"], "paid")
        self.assertEqual(
            json.loads(await list_my_claims.ainvoke(
                {"policy_id": MEDICAL_POLICY, "status": "reviewing"}, config=config
            )),
            [medical],
        )

        guide = json.loads(await get_claim_guide.ainvoke({"policy_id": MEDICAL_POLICY}, config=config))
        self.assertEqual(guide["download_uri"], DOWNLOAD_URI)
        self.assertEqual(guide["policy_id"], MEDICAL_POLICY)
        self.assertIn("医保结算单", {item["name"] for item in guide["materials"]})

        other_user = {"configurable": {"user_id": 999999999}}
        denied = await get_claim_guide.ainvoke({"policy_id": MEDICAL_POLICY}, config=other_user)
        self.assertIn("没有找到您名下的这份保单", denied)
        self.assertIn("list_my_policies", denied)
        self.assertEqual(
            await list_my_claims.ainvoke({"policy_id": MEDICAL_POLICY}, config=other_user),
            "当前没有查询到符合条件的理赔记录。",
        )

    async def test_policy_cards_and_clause_sources_stream_and_restore(self):
        from app.agents import orchestrator
        from app.main import app

        clause = SimpleNamespace(
            id=UUID("5845469a-0000-0000-0000-000000000001"),
            product_id=6,
            clause_name="模拟医疗险条款.pdf",
            section_path=["保险责任"],
            content="本条款用于测试流式来源恢复。",
        )
        source_id = "C6-5845469a"
        replies = [
            ("list_my_policies", {}),
            ("list_my_policies", {}),
            "已查到您的保单。",
            ("list_my_policies", {}),
            ("retrieve_insurance_clause", {"query": "保险责任", "product_id": 6}),
            f"请参阅该保单的保险责任 [{source_id}]。",
        ]
        model_http = httpx.AsyncClient(transport=mock_model_transport(replies))
        self.addAsyncCleanup(model_http.aclose)

        def claim_model(**kwargs):
            return EmptyNameSafeChatOpenAI(**{
                **kwargs, "base_url": "https://mock-claim.test/v1", "api_key": "test-key",
                "http_async_client": model_http, "max_retries": 0,
            })

        with (
            patch("app.agents.insurance_claim.EmptyNameSafeChatOpenAI", side_effect=claim_model),
            patch("app.agents.chitchat.init_chat_model", return_value=FakeMessagesListChatModel(
                responses=[AIMessage(content="天气不错，祝您今天愉快。")]
            )),
        ):
            agent = await orchestrator.init_insurance_agent(InMemorySaver())

        self.enterContext(patch.object(
            orchestrator.router, "route", new_callable=AsyncMock, side_effect=[
                RouteResult(intent="claim", reason="查询本人的保单"),
                RouteResult(intent="claim", reason="查询本人保单的理赔责任"),
                RouteResult(intent="chitchat", reason="普通聊天"),
            ],
        ))
        retrieval = AsyncMock(return_value=[clause])
        self.enterContext(patch(
            "app.rag.get_retriever", return_value=SimpleNamespace(retrieve=retrieval)
        ))

        async def test_session():
            async with self.session_factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_session: test_session}))
        self.enterContext(patch.object(app.state, "agent", agent, create=True))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
            headers={"Authorization": f"Bearer {create_access_token(1, 'demo')}"},
        ) as client:
            thread = await client.post("/api/v1/chat-threads", json={"title": "理赔流式验收"})
            self.assertEqual(thread.status_code, 200, thread.text)
            self.thread_id = thread.json()["id"]

            async def stream_chat(message):
                response = await client.post("/api/v1/chat", json={
                    "thread_id": self.thread_id, "message": message,
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("text/event-stream", response.headers["content-type"])
                events = []
                for frame in response.text.replace("\r\n", "\n").split("\n\n"):
                    lines = frame.splitlines()
                    event = next((line[7:] for line in lines if line.startswith("event: ")), None)
                    data = "\n".join(line[6:] for line in lines if line.startswith("data: "))
                    if event:
                        events.append((event, data))
                self.assertNotIn("error", [event for event, _ in events], response.text)
                self.assertEqual(events[-1][0], "done")
                self.assertIn("message", [event for event, _ in events])
                return [json.loads(value) for event, value in events if event == "additional_info"]

            policy_packets = await stream_chat("我有哪些保单？")
            self.assertEqual(len(policy_packets), 1)
            policies = policy_packets[0]["policies"]
            self.assertEqual(len(policies), len({row["id"] for row in policies}))
            by_number = {row["policy_number"]: row for row in policies}
            medical = by_number["POL-DEMO-2026-0001"]
            self.assertTrue(medical["product"]["name"])
            self.assertEqual(medical["product"]["category"], "medical")
            self.assertIn("POL-DEMO-2024-0002", by_number)

            mixed_packets = await stream_chat("请查我的保单和对应的理赔责任。")
            self.assertEqual(len(mixed_packets), 2)
            mixed = {key: value for packet in mixed_packets for key, value in packet.items()}
            self.assertEqual(mixed["policies"], policies)
            self.assertEqual([row["source_id"] for row in mixed["clause_sources"]], [source_id])
            retrieval.assert_awaited_once_with("保险责任", 6, 5)

            self.assertEqual(await stream_chat("聊天气，今天阳光不错。"), [])
            history = await client.get(f"/api/v1/chat-threads/{self.thread_id}/messages")
            self.assertEqual(history.status_code, 200, history.text)
            answers = [row for row in history.json()["messages"] if row["role"] == "assistant"]
            self.assertEqual(len(answers), 3)
            self.assertEqual(answers[0]["additional_info"]["policies"], policies)
            self.assertEqual(answers[1]["additional_info"]["policies"], mixed["policies"])
            self.assertEqual(
                answers[1]["additional_info"]["clause_sources"], mixed["clause_sources"]
            )
            self.assertIn(f"[{source_id}]", answers[1]["content"])
            self.assertNotIn("policies", answers[2]["additional_info"])

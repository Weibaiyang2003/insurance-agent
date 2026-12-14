import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents.tools import get_current_insurance_plan
from app.modules.chat.service import collect_additional_info
from app.modules.chat_thread.service import ChatThreadService
from app.modules.insurance_plan.exceptions import InsurancePlanNotFound
from app.modules.insurance_plan.schemas import InsurancePlanResponse


PLAN_ID = "10000000-0000-4000-8000-000000000001"
ITEM_ID = "20000000-0000-4000-8000-000000000001"
TOOL_CALL = {
    "name": "get_current_insurance_plan",
    "args": {},
    "id": "call-1",
    "type": "tool_call",
}


def make_plan(name: str, status: str) -> InsurancePlanResponse:
    timestamps = {
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    return InsurancePlanResponse.model_validate({
        **timestamps,
        "id": PLAN_ID,
        "user_id": 1,
        "plan_name": name,
        "status": status,
        "insured_profile": {},
        "items": [{
            **timestamps,
            "id": ITEM_ID,
            "plan_id": PLAN_ID,
            "product_id": 6,
            "category": "medical",
            "product": {"id": 6, "name": "演示医疗险", "category": "medical"},
            "priority": 1,
            "status": status,
        }],
    })


class PlanToolArtifactTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("app.agents.tools.AsyncSessionFactory"))
        self.service = self.enterContext(
            patch("app.agents.tools.InsurancePlanService", autospec=True)
        ).return_value

    async def invoke_tool(self) -> ToolMessage:
        message = await get_current_insurance_plan.ainvoke(
            TOOL_CALL, config={"configurable": {"user_id": 1}}
        )
        self.assertIsInstance(message, ToolMessage)
        self.assertEqual(message.status, "success")
        self.service.get_current_plan.assert_awaited_once_with(1)
        return message

    async def test_pending_plan_has_cards_in_stream_and_history(self):
        self.service.get_current_plan.return_value = make_plan("医疗保障方案", "uninsured")
        message = await self.invoke_tool()

        self.service.list_plans.assert_not_awaited()
        items = message.artifact["plan_items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(
            {key: items[0][key] for key in ("id", "plan_id", "product_id", "status")},
            {"id": ITEM_ID, "plan_id": PLAN_ID, "product_id": 6, "status": "uninsured"},
        )
        self.assertEqual(items[0]["name"], "演示医疗险")

        # 同一条工具消息既供 SSE 发送，也供历史消息恢复。
        messages = [
            HumanMessage(id="user-1", content="我想去投保"),
            AIMessage(content="", tool_calls=[TOOL_CALL]),
            message,
            AIMessage(content="您可点击下方产品卡片中的‘去投保’。"),
        ]
        self.assertEqual(
            collect_additional_info(messages, "user-1", set()),
            [{"plan_items": items}],
        )
        history = ChatThreadService.build_history_messages(messages)
        self.assertEqual(history[-1].additional_info["plan_items"], items)

    async def test_insured_plan_has_status_but_no_cards(self):
        self.service.get_current_plan.side_effect = InsurancePlanNotFound()
        self.service.list_plans.return_value = [make_plan("已办理的方案", "insured")]
        message = await self.invoke_tool()

        self.service.list_plans.assert_awaited_once_with(1)
        self.assertIn("已办理的方案", message.content)
        self.assertIn("已完成投保", message.content)
        self.assertIn("演示医疗险：已投保", message.content)
        self.assertEqual(message.artifact, {})

        # 上一轮有待投保卡片，投保完成后的查询不会把它带入本轮。
        old_items = [{"id": ITEM_ID, "plan_id": PLAN_ID, "product_id": 6, "status": "uninsured"}]
        messages = [
            HumanMessage(id="user-1", content="我想去投保"),
            ToolMessage(content="方案待投保", tool_call_id="old-call", artifact={"plan_items": old_items}),
            AIMessage(content="请点击下方卡片。"),
            HumanMessage(id="user-2", content="我投保成功了吗？"),
            AIMessage(content="", tool_calls=[TOOL_CALL]),
            message,
            AIMessage(content="您的方案已完成投保。"),
        ]
        self.assertEqual(collect_additional_info(messages, "user-2", set()), [])
        history = ChatThreadService.build_history_messages(messages)
        self.assertEqual(history[1].additional_info["plan_items"], old_items)
        self.assertNotIn("plan_items", history[-1].additional_info)

    async def test_no_saved_plan_has_no_cards(self):
        self.service.get_current_plan.side_effect = InsurancePlanNotFound()
        self.service.list_plans.return_value = []
        message = await self.invoke_tool()

        self.service.list_plans.assert_awaited_once_with(1)
        self.assertIn("还没有已保存的保险方案", message.content)
        self.assertEqual(message.artifact, {})

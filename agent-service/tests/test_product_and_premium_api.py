"""产品查询和保费试算验收。"""

import json
import os
import unittest
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agents.pricing_tools import calculate_premium_quote, get_product_pricing_schema
from app.infra.database import engine, get_session
from app.modules.auth.security import create_access_token
from app.modules.premium.models import PremiumQuote
from app.modules.premium.service import MOCK_WARNINGS

PRODUCTS = "/api/v1/products"
CALCULATE = "/api/v1/premium/calculate"
EXAMPLES = {
    2: {
        "plan_code": "classic", "insured.age": 30, "insured.gender": "male",
        "coverage.coverage_amount": 500000, "coverage.payment_period": "20y",
        "coverage.coverage_period": "lifetime",
    },
    6: {
        "plan_code": "standard", "insured.age": 35, "insured.social_security": "no",
        "coverage.deductible": 0, "coverage.coverage_amount": 1000000,
    },
    10: {
        "plan_code": "premium", "insured.age": 50, "insured.occupation_class": "5-6",
        "coverage.coverage_amount": 1000000,
    },
}


def quote_request(product_id, **changes):
    return {"product_id": product_id, "answers": {**EXAMPLES[product_id], **changes}}


class PremiumAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_advisor_registers_pricing_tools(self):
        from app.agents.insurance_advisor import init_insurance_advisor

        # 只检查工具注册，测试无需请求模型。
        with patch("app.agents.insurance_advisor.EmptyNameSafeChatOpenAI"), patch(
            "app.agents.insurance_advisor.create_agent"
        ) as create_agent:
            await init_insurance_advisor()
        tools = create_agent.call_args.kwargs["tools"]
        self.assertIn(get_product_pricing_schema, tools)
        self.assertIn(calculate_premium_quote, tools)


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class ProductAndPremiumPostgresAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.main import app

        self.addAsyncCleanup(engine.dispose)
        connection = await self.enterAsyncContext(engine.connect())
        outer = await connection.begin()
        self.addAsyncCleanup(outer.rollback)
        # HTTP 和工具共用这条连接，Service 提交保存点，测试结束回滚外层事务。
        self.factory = async_sessionmaker(connection, join_transaction_mode="create_savepoint")

        async def test_session():
            async with self.factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_session: test_session}))
        self.enterContext(patch("app.agents.pricing_tools.AsyncSessionFactory", self.factory))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
        ))

    async def call(self, method, path, status=200, **kwargs):
        response = await self.client.request(method, path, **kwargs)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def stored_quote(self, result):
        async with self.factory() as session:
            return await session.get(PremiumQuote, UUID(result["quote_id"]))

    async def test_product_endpoints(self):
        candidates = await self.call("GET", f"{PRODUCTS}/candidates?categories=medical")
        self.assertTrue(candidates)
        self.assertTrue(all(product["category"] == "medical" for product in candidates))
        self.assertEqual((await self.call("GET", f"{PRODUCTS}/6"))["id"], 6)
        missing = await self.call("GET", f"{PRODUCTS}/9999", 404)
        self.assertEqual(missing["code"], "PRODUCT_NOT_FOUND")
        for product_id in (2, 6, 10):
            schema = await self.call("GET", f"{PRODUCTS}/{product_id}/pricing-schema")
            self.assertEqual(schema["product_id"], product_id)
            self.assertTrue(schema["schema"]["fields"])
        missing = await self.call("GET", f"{PRODUCTS}/1/pricing-schema", 404)
        self.assertEqual(missing["code"], "PRICING_SCHEMA_NOT_FOUND")

    async def test_amounts_and_quote_snapshots(self):
        headers = {"Authorization": f"Bearer {create_access_token(1, 'demo')}"}
        for product_id, amount in ((2, "770.00"), (6, "936.00"), (10, "1310.40")):
            with self.subTest(product_id=product_id):
                body = quote_request(product_id)
                result = await self.call("POST", CALCULATE, json=body, headers=headers)
                self.assertEqual(result["annual_premium"], amount)
                self.assertEqual(result["breakdown"][0]["premium"], amount)
                self.assertEqual(result["warnings"], MOCK_WARNINGS)
                quote = await self.stored_quote(result)
                self.assertEqual((quote.user_id, quote.product_id, quote.total_premium), (1, product_id, Decimal(amount)))
                self.assertEqual(quote.pricing_mode, "mock_adapter")
                self.assertEqual(quote.request_params["answers"], body["answers"])
                self.assertEqual(quote.result, result)
                self.assertTrue(quote.pricing_schema_id and quote.schema_version and quote.adapter_id)
                self.assertEqual(quote.external_request["params"]["age"], body["answers"]["insured.age"])
                self.assertEqual(quote.external_response["annual_premium"], amount)

    async def test_anonymous_default_and_compatible_plan(self):
        for product_id, plan, amount in ((2, "basic", "550.00"), (6, "standard", "936.00")):
            body = quote_request(product_id)
            del body["answers"]["plan_code"]
            result = await self.call("POST", CALCULATE, json=body)
            self.assertEqual((result["plan_code"], result["annual_premium"]), (plan, amount))
            self.assertIsNone((await self.stored_quote(result)).user_id)
        result = await self.call("POST", CALCULATE, json=quote_request(2, plan_code="standard"))
        self.assertEqual((result["plan_code"], result["annual_premium"]), ("basic", "550.00"))
        self.assertEqual(result["warnings"], MOCK_WARNINGS)
        quote = await self.stored_quote(result)
        self.assertEqual(quote.request_params["answers"]["plan_code"], "standard")
        self.assertEqual(quote.answers["plan_code"], "basic")

    async def test_pricing_errors(self):
        for body, status, code in (
            ({}, 400, "INVALID_PRICING_PARAMS"),
            ({"product_id": 2}, 400, "MISSING_PRICING_PARAMS"),
            (quote_request(2, **{"insured.age": 36}), 400, "INVALID_PRICING_PARAMS"),
            (quote_request(2, **{"insured.age": "三十"}), 400, "INVALID_PRICING_PARAMS"),
            (quote_request(2, **{"insured.age": 30.5}), 400, "INVALID_PRICING_PARAMS"),
            (quote_request(2, **{"insured.gender": "unknown"}), 400, "INVALID_PRICING_PARAMS"),
            ({"product_id": 1}, 404, "PRICING_BINDING_NOT_FOUND"),
        ):
            with self.subTest(body=body):
                self.assertEqual((await self.call("POST", CALCULATE, status, json=body))["code"], code)

    async def test_agent_pricing_tools(self):
        schema = json.loads(await get_product_pricing_schema.ainvoke({"product_id": 6}))
        self.assertTrue(schema["schema"]["fields"])
        self.assertIn("暂未配置", await get_product_pricing_schema.ainvoke({"product_id": 1}))
        # 工具可以传一层嵌套答案，已有的点号字段优先。
        body = {"product_id": 6, "answers": {
            "insured": {"age": 12, "social_security": "no"}, "insured.age": 35,
            "coverage": {"deductible": "10000.0", "coverage_amount": 1000000},
        }}
        result = json.loads(await calculate_premium_quote.ainvoke(body, config={"configurable": {"user_id": 1}}))
        self.assertEqual(result["annual_premium"], "624.00")
        self.assertEqual((await self.stored_quote(result)).user_id, 1)
        missing = await calculate_premium_quote.ainvoke({"product_id": 6, "answers": {}})
        self.assertIn("insured.age", missing)
        self.assertIn("追问", missing)
        unavailable = await calculate_premium_quote.ainvoke({"product_id": 1, "answers": {}})
        self.assertIn("暂未配置", unavailable)

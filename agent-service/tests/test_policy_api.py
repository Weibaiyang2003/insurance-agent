"""保单接口的真实 PostgreSQL 验收，全部测试写入在外层事务中回滚。"""

import os
import unittest
from datetime import datetime
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.infra.database import engine, get_session
from app.modules.auth.security import create_access_token


POLICY_API = "/api/v1/policies"
PLAN_API = "/api/v1/insurance-plans"
ACTIVE_DEMO = "POL-DEMO-2026-0001"
EXPIRED_DEMO = "POL-DEMO-2024-0002"
OTHER_USER = {"Authorization": f"Bearer {create_access_token(999999999, 'other')}"}


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class PolicyPostgresAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.main import app

        self.addAsyncCleanup(engine.dispose)
        self.conn = await engine.connect()
        self.addAsyncCleanup(self.conn.close)
        before = await self.snapshot()
        await self.conn.rollback()
        outer = await self.conn.begin()

        async def rollback_and_verify():
            await outer.rollback()
            self.assertEqual(await self.snapshot(), before, "表结构或原始记录发生变化")

        self.addAsyncCleanup(rollback_and_verify)

        # 请求内部的事务提交只释放保存点，外层事务统一回滚。
        factory = async_sessionmaker(
            self.conn, expire_on_commit=False, autoflush=False,
            join_transaction_mode="create_savepoint",
        )

        async def test_session():
            async with factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_session: test_session}))
        self.client = httpx.AsyncClient(
            # 走主应用的路由和异常处理，跳过会初始化其他服务的 lifespan。
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {create_access_token(1, 'demo')}"},
        )
        self.addAsyncCleanup(self.client.aclose)

    async def snapshot(self):
        columns = (await self.conn.execute(text("""
            select table_name, column_name, data_type, is_nullable,
                   character_maximum_length, numeric_precision, numeric_scale, column_default
            from information_schema.columns
            where table_schema = current_schema()
              and table_name in ('insurance_plans', 'insurance_plan_items', 'policies')
            order by table_name, ordinal_position
        """))).all()
        records = {}
        for table in ("insurance_plans", "insurance_plan_items", "policies"):
            records[table] = (await self.conn.execute(text(
                f"select to_jsonb(t)::text from {table} as t order by t.id"
            ))).scalars().all()
        return columns, records

    async def call(self, method, path, expected=200, **kwargs):
        response = await self.client.request(method, path, **kwargs)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def assert_product(self, policy):
        product = policy["product"]
        self.assertEqual(product["id"], policy["product_id"])
        self.assertTrue(product["name"])
        self.assertTrue(product["category"])
        self.assertIsInstance(product["highlights"], list)

    def assert_legacy_nulls(self, policy):
        for field in (
            "application_no", "holder_name", "insured_name", "beneficiary",
            "policy_snapshot", "coverage_snapshot",
        ):
            self.assertIsNone(policy[field], field)

    async def test_list_default_status_filters_ownership_and_order(self):
        active = (await self.call("GET", POLICY_API))["items"]
        active_by_number = {policy["policy_number"]: policy for policy in active}
        self.assertIn(ACTIVE_DEMO, active_by_number)
        self.assertNotIn(EXPIRED_DEMO, active_by_number)
        self.assert_legacy_nulls(active_by_number[ACTIVE_DEMO])
        for policy in active:
            self.assertEqual(policy["user_id"], 1)
            self.assertEqual(policy["status"], "active")
            self.assert_product(policy)

        expired = (await self.call("GET", POLICY_API, params={"status": "expired"}))["items"]
        self.assertIn(EXPIRED_DEMO, {policy["policy_number"] for policy in expired})
        self.assertTrue(all(policy["status"] == "expired" for policy in expired))

        policies = (await self.call("GET", POLICY_API, params={"status": "all"}))["items"]
        self.assertTrue({"active", "expired"} <= {policy["status"] for policy in policies})
        self.assertTrue({ACTIVE_DEMO, EXPIRED_DEMO} <= {policy["policy_number"] for policy in policies})
        self.assertTrue(all(policy["user_id"] == 1 for policy in policies))
        order = [
            (datetime.fromisoformat(policy["effective_at"]),
             datetime.fromisoformat(policy["created_at"]), UUID(policy["id"]))
            for policy in policies
        ]
        self.assertEqual(order, sorted(order, reverse=True))

        self.assertEqual(
            await self.call("GET", POLICY_API, params={"status": "all"}, headers=OTHER_USER),
            {"items": []},
        )
        self.assertEqual(
            await self.call("GET", POLICY_API, params={"status": "cancelled"}),
            {"items": []},
        )
        await self.call("GET", POLICY_API, 422, params={"status": "unknown"})

    async def test_detail_success_not_found_and_invalid_uuid(self):
        expired = (await self.call("GET", POLICY_API, params={"status": "expired"}))["items"]
        demo = next(policy for policy in expired if policy["policy_number"] == EXPIRED_DEMO)
        path = f"{POLICY_API}/{demo['id']}"
        detail = await self.call("GET", path)
        self.assertEqual(detail, demo)
        self.assert_legacy_nulls(detail)
        self.assert_product(detail)

        not_found = {"code": "POLICY_NOT_FOUND", "message": "保单不存在或不属于当前用户"}
        self.assertEqual(await self.call("GET", f"{POLICY_API}/{uuid4()}", 404), not_found)
        self.assertEqual(await self.call("GET", path, 404, headers=OTHER_USER), not_found)
        await self.call("GET", f"{POLICY_API}/not-a-uuid", 422)

    async def test_policy_can_be_read_after_insuring_plan_item(self):
        # 让 PUT 创建独立的测试方案，避免更新现有的当前方案内容。
        await self.conn.execute(text("""
            update insurance_plans set status = 'insured'
            where user_id = 1 and status in ('uninsured', 'applying')
        """))
        product_id = (await self.conn.execute(text(
            "select id from products where status = 'active' order by id limit 1"
        ))).scalar_one()
        plan = await self.call("PUT", f"{PLAN_API}/current", json={
            "plan_name": "保单联动验收方案",
            "insured_profile": {"name": "验收被保人", "phone": "13800000000"},
            "items": [{"product_id": product_id, "annual_premium_budget": "1200.50"}],
        })
        item = plan["items"][0]
        completed = await self.call("PATCH", f"{PLAN_API}/{plan['id']}/items/{item['id']}/insured")
        self.assertEqual(completed["status"], "insured")

        suffix = UUID(item["id"]).hex[:8].upper()
        number = f"POL-DEMO-{suffix}"
        listing = (await self.call("GET", POLICY_API))["items"]
        matches = [policy for policy in listing if policy["policy_number"] == number]
        self.assertEqual(len(matches), 1)
        policy = await self.call("GET", f"{POLICY_API}/{matches[0]['id']}")
        self.assertEqual(policy, matches[0])
        self.assertEqual(policy["user_id"], 1)
        self.assertEqual(policy["product_id"], product_id)
        self.assertEqual(policy["status"], "active")
        self.assertEqual(policy["application_no"], f"APP-DEMO-{suffix}")
        self.assertEqual(policy["holder_name"], "验收被保人")
        self.assertEqual(policy["insured_name"], "验收被保人")
        self.assertEqual(policy["insured_phone"], "13800000000")
        self.assertEqual(policy["premium_amount"], "1200.50")
        self.assertEqual(policy["beneficiary"], {"type": "法定受益人"})
        self.assertEqual(policy["product"], item["product"])
        self.assertEqual(policy["policy_snapshot"], {
            "plan_id": plan["id"],
            "plan_item_id": item["id"],
            "product_id": product_id,
            "product_name": item["product"]["name"],
            "category": item["product"]["category"],
            "insurer": item["product"]["insurer"],
        })
        self.assertEqual(policy["coverage_snapshot"], {
            "category": item["product"]["category"],
            "product_name": item["product"]["name"],
            "annual_premium_budget": "1200.50",
        })

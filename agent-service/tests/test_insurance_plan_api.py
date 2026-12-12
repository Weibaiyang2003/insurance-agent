"""Real PostgreSQL acceptance: RUN_POSTGRES_TESTS=1 python -m unittest discover -s tests -v.

Uses the production router/service/repository with ASGITransport. All database
changes stay inside an outer transaction, use no DDL, and are rolled back.
"""

import copy
import os
import unittest
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.exceptions import ApplicationError
from app.infra.database import engine, get_session
from app.modules.auth.security import create_access_token
from app.modules.insurance_plan.router import router
from app.modules.insurance_plan.schemas import InsurancePlanSaveRequest


class InsurancePlanSchemaTests(unittest.TestCase):
    def test_nullable_profile_optional_category_and_highlights(self):
        from app.modules.insurance_plan.schemas import InsurancePlanProductSummary

        request = InsurancePlanSaveRequest.model_validate({
            "plan_name": "  方案  ", "insured_profile": None,
            "items": [{"product_id": 1, "annual_premium_budget": 0}],
        })
        self.assertEqual(request.plan_name, "方案")
        self.assertIsNone(request.insured_profile)
        self.assertIsNone(request.items[0].category)
        self.assertEqual(request.items[0].annual_premium_budget, Decimal("0"))
        product = InsurancePlanProductSummary.model_validate({
            "id": 1, "name": "产品", "category": "medical", "highlights": None,
        })
        self.assertEqual(product.highlights, [])

    def test_invalid_and_overflowing_requests(self):
        item = {"product_id": 1, "category": "medical"}
        for items in (
            [], [item, {**item, "product_id": "1"}],
            [{**item, "product_id": 9223372036854775808}],
            [{**item, "priority": 2147483648}],
            [{**item, "annual_premium_budget": "-0.01"}],
            [{**item, "annual_premium_budget": "1.001"}],
            [{**item, "annual_premium_budget": "NaN"}],
            [{**item, "annual_premium_budget": "999999999999.99"},
             {**item, "product_id": 2, "annual_premium_budget": "0.01"}],
        ):
            with self.subTest(items=items), self.assertRaises(ValidationError):
                InsurancePlanSaveRequest.model_validate({"plan_name": "方案", "items": items})


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class InsurancePlanPostgresAcceptance(unittest.IsolatedAsyncioTestCase):
    async def test_full_api_contract(self):
        app = FastAPI()
        app.include_router(router)

        @app.exception_handler(ApplicationError)
        async def handle_error(request: Request, exc: ApplicationError):
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "message": exc.message},
            )

        checks = 0
        created_plans = set()
        policy_numbers = set()

        def full_plan(plan):
            self.assertEqual(plan["version"], 1)
            self.assertIn("budget_note", plan)
            for item in plan["items"]:
                self.assertEqual(item["product_id"], item["product"]["id"])
                self.assertEqual(item["category"], item["product"]["category"])
                self.assertTrue(item["product"]["name"])
                self.assertIsInstance(item["product"]["highlights"], list)

        async def schema_snapshot(conn):
            return (await conn.execute(text("""
                select table_name, column_name, data_type, is_nullable,
                       character_maximum_length, numeric_precision, numeric_scale,
                       column_default
                from information_schema.columns
                where table_schema = 'public'
                  and table_name in ('insurance_plans', 'insurance_plan_items', 'policies')
                order by table_name, ordinal_position
            """))).all()

        async def data_snapshot(conn):
            counts = tuple((await conn.execute(text(
                "select (select count(*) from insurance_plans), "
                "(select count(*) from insurance_plan_items), (select count(*) from policies)"
            ))).one())
            plans = (await conn.execute(text(
                "select id, status, updated_at from insurance_plans where user_id = 1 order by id"
            ))).all()
            return counts, plans

        try:
            async with engine.connect() as conn:
                before_schema = await schema_snapshot(conn)
                before_data = await data_snapshot(conn)
                products = (await conn.execute(text(
                    "select id, category, min_premium from products where status = 'active' order by id limit 3"
                ))).mappings().all()
                self.assertEqual(len(products), 3, "验收需要至少 3 个现有产品")
                fallback_name = (await conn.execute(text(
                    "select coalesce(nullif(display_name, ''), username) from users where id = 1 and status = 'active'"
                ))).scalar_one()
                await conn.rollback()

                outer = await conn.begin()
                factory = async_sessionmaker(
                    conn, expire_on_commit=False, autoflush=False,
                    join_transaction_mode="create_savepoint",
                )

                async def test_session():
                    async with factory() as session:
                        yield session

                app.dependency_overrides[get_session] = test_session
                try:
                    # Hide existing current plans only inside this rollback-only transaction.
                    await conn.execute(text(
                        "update insurance_plans set status = 'insured' "
                        "where user_id = 1 and status in ('uninsured', 'applying')"
                    ))
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app),
                        base_url="http://test",
                        headers={"Authorization": f"Bearer {create_access_token(1, 'demo')}"},
                    ) as client:
                        api = "/api/v1/insurance-plans"

                        async def call(method, path, expected=200, code=None, **kwargs):
                            nonlocal checks
                            response = await client.request(method, api + path, **kwargs)
                            self.assertEqual(response.status_code, expected, response.text)
                            body = response.json()
                            if code is not None:
                                self.assertEqual(body["code"], code)
                            checks += 1
                            print(f"PASS {checks}: {method} {path or '/'} -> {expected}")
                            return body

                        await call("GET", "/current", 404, "INSURANCE_PLAN_NOT_FOUND")
                        payload = {
                            "plan_name": "接口验收方案", "insured_profile": None,
                            "budget_note": "兼容接收，不应写入画像",
                            "items": [
                                {"product_id": products[0]["id"], "annual_premium_budget": 0},
                                {"product_id": products[1]["id"], "category": products[1]["category"],
                                 "annual_premium_budget": "1200.50", "priority": 2},
                            ],
                        }
                        plan = await call("PUT", "/current", json=payload)
                        created_plans.add(UUID(plan["id"]))
                        full_plan(plan)
                        self.assertEqual(plan["insured_profile"], {})
                        self.assertEqual(plan["annual_premium_budget"], "1200.50")
                        ids = {item["product_id"]: item["id"] for item in plan["items"]}
                        self.assertEqual(plan["items"][0]["annual_premium_budget"], "0.00")

                        zero = copy.deepcopy(payload)
                        for item in zero["items"]:
                            item["annual_premium_budget"] = 0
                        plan = await call("PUT", "/current", json=zero)
                        self.assertEqual(plan["annual_premium_budget"], "0.00")
                        self.assertIsNotNone(plan["budget_note"])
                        self.assertEqual({item["product_id"]: item["id"] for item in plan["items"]}, ids)

                        payload["plan_name"] = "更新后的验收方案"
                        payload["insured_profile"] = {"name": "验收被保人", "phone": "13800000000"}
                        plan = await call("PUT", "/current", json=payload)
                        self.assertEqual({item["product_id"]: item["id"] for item in plan["items"]}, ids)
                        self.assertNotIn("budget_note", plan["insured_profile"])

                        for path in ("/current", f"/{plan['id']}"):
                            self.assertEqual(await call("GET", path), plan)
                        listing = await call("GET", "")
                        saved = next(row for row in listing["items"] if row["id"] == plan["id"])
                        full_plan(saved)
                        self.assertEqual(saved, plan)
                        await call("GET", f"/{plan['id']}", 404, "INSURANCE_PLAN_NOT_FOUND",
                                   headers={"Authorization": f"Bearer {create_access_token(999999999, 'other')}"})

                        invalid = copy.deepcopy(payload)
                        invalid["items"][0]["category"] = (
                            "life" if products[0]["category"] != "life" else "medical"
                        )
                        await call("PUT", "/current", 400, "INSURANCE_PLAN_INVALID_REQUEST", json=invalid)
                        invalid = copy.deepcopy(payload)
                        invalid["items"][0]["product_id"] = 9223372036854775807
                        await call("PUT", "/current", 400, "INSURANCE_PLAN_INVALID_REQUEST", json=invalid)
                        invalid_bodies = [
                            {**payload, "items": []},
                            {**payload, "items": [payload["items"][0]] * 2},
                            {**payload, "items": [{"product_id": 9223372036854775808}]},
                            {**payload, "items": [{"product_id": products[0]["id"], "priority": 2147483648}]},
                            {**payload, "items": [
                                {"product_id": products[0]["id"], "annual_premium_budget": "999999999999.99"},
                                {"product_id": products[1]["id"], "annual_premium_budget": "0.01"},
                            ]},
                            {**payload, "plan_name": None},
                            {**payload, "items": [{"product_id": products[0]["id"], "annual_premium_budget": -1}]},
                        ]
                        for invalid in invalid_bodies:
                            await call("PUT", "/current", 422, json=invalid)
                        self.assertEqual(await call("GET", "/current"), plan)

                        await call("PATCH", f"/{plan['id']}/items/{uuid4()}/insured", 404, "PLAN_ITEM_NOT_FOUND")
                        item1_id = ids[products[0]["id"]]
                        insured_path = f"/{plan['id']}/items/{item1_id}/insured"
                        await call("PATCH", insured_path, 404, "INSURANCE_PLAN_NOT_FOUND",
                                   headers={"Authorization": f"Bearer {create_access_token(999999999, 'other')}"})
                        partial = await call("PATCH", insured_path)
                        full_plan(partial)
                        self.assertEqual(partial["status"], "applying")
                        self.assertEqual(next(row for row in partial["items"] if row["id"] == item1_id)["status"], "insured")
                        number1 = f"POL-DEMO-{UUID(item1_id).hex[:8].upper()}"
                        policy_numbers.add(number1)
                        policy = (await conn.execute(text(
                            "select * from policies where policy_number = :number"
                        ), {"number": number1})).mappings().one()
                        self.assertEqual(policy["status"], "active")
                        self.assertEqual(policy["premium_amount"], Decimal("0.00"))
                        self.assertEqual(policy["holder_name"], "验收被保人")
                        self.assertEqual(policy["insured_name"], "验收被保人")
                        self.assertEqual(policy["insured_phone"], "13800000000")
                        self.assertEqual(policy["beneficiary"], {"type": "法定受益人"})
                        self.assertEqual(policy["policy_snapshot"]["plan_item_id"], item1_id)
                        self.assertEqual(policy["coverage_snapshot"]["annual_premium_budget"], "0.00")
                        self.assertEqual((policy["expires_at"] - policy["effective_at"]).days, 365)
                        self.assertEqual(policy["paid_at"], policy["issued_at"])
                        print("PASS DB: policy content, JSONB, zero premium and dates")

                        self.assertEqual(await call("PATCH", insured_path), partial)
                        count = (await conn.execute(text(
                            "select count(*) from policies where policy_number = :number"
                        ), {"number": number1})).scalar_one()
                        self.assertEqual(count, 1)

                        # Historical insured items without a policy are repaired on retry.
                        await conn.execute(text("delete from policies where policy_number = :number"), {"number": number1})
                        self.assertEqual(await call("PATCH", insured_path), partial)
                        self.assertEqual((await conn.execute(text(
                            "select count(*) from policies where policy_number = :number"
                        ), {"number": number1})).scalar_one(), 1)

                        remove_insured = {**payload, "plan_name": "不应保存", "items": [payload["items"][1]]}
                        error = await call("PUT", "/current", 400, "INSURANCE_PLAN_INVALID_REQUEST", json=remove_insured)
                        self.assertEqual(error["message"], "已投保的方案项不能从当前方案中移除")
                        self.assertEqual(await call("GET", "/current"), partial)

                        # Retain the insured item, replace only an uninsured item.
                        replacement = {
                            "plan_name": "替换未投保产品", "insured_profile": {},
                            "items": [payload["items"][0], {"product_id": products[2]["id"], "priority": 2}],
                        }
                        replaced = await call("PUT", "/current", json=replacement)
                        self.assertEqual(replaced["status"], "applying")
                        replaced_ids = {row["product_id"]: row["id"] for row in replaced["items"]}
                        self.assertEqual(replaced_ids[products[0]["id"]], item1_id)
                        self.assertNotIn(products[1]["id"], replaced_ids)
                        item2_id = replaced_ids[products[2]["id"]]
                        completed = await call("PATCH", f"/{plan['id']}/items/{item2_id}/insured")
                        full_plan(completed)
                        self.assertEqual(completed["status"], "insured")
                        self.assertTrue(all(row["status"] == "insured" for row in completed["items"]))
                        number2 = f"POL-DEMO-{UUID(item2_id).hex[:8].upper()}"
                        policy_numbers.add(number2)
                        policy2 = (await conn.execute(text(
                            "select holder_name, premium_amount from policies where policy_number = :number"
                        ), {"number": number2})).one()
                        self.assertEqual(policy2.holder_name, fallback_name)
                        self.assertEqual(policy2.premium_amount, products[2]["min_premium"])
                        print("PASS DB: user-name and product-premium fallbacks")
                        await call("GET", "/current", 404, "INSURANCE_PLAN_NOT_FOUND")
                        self.assertEqual(await call("GET", f"/{plan['id']}"), completed)

                        # Fully insured history is retained when a new current plan is saved.
                        new_plan = await call("PUT", "/current", json={
                            "plan_name": "新一轮方案", "items": [{"product_id": products[0]["id"]}],
                        })
                        created_plans.add(UUID(new_plan["id"]))
                        self.assertNotEqual(new_plan["id"], plan["id"])
                        self.assertIsNone(new_plan["annual_premium_budget"])
                        self.assertIsNone(new_plan["budget_note"])
                        self.assertEqual(await call("GET", f"/{plan['id']}"), completed)
                finally:
                    # Delete only records created by this test, then restore all original data.
                    try:
                        if policy_numbers:
                            await conn.execute(text(
                                "delete from policies where policy_number = any(:numbers) "
                                "and policy_snapshot->>'plan_id' = any(:plan_ids)"
                            ), {"numbers": list(policy_numbers), "plan_ids": [str(pid) for pid in created_plans]})
                        if created_plans:
                            await conn.execute(text(
                                "delete from insurance_plans where id = any(cast(:ids as uuid[])) and user_id = 1"
                            ), {"ids": list(created_plans)})
                    finally:
                        await outer.rollback()
                        app.dependency_overrides.clear()

                self.assertEqual(await data_snapshot(conn), before_data)
                self.assertEqual(await schema_snapshot(conn), before_schema)
                print(f"PASS CLEANUP: {checks} HTTP checks; original data restored; schema unchanged")
        finally:
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()

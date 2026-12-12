"""理赔 PDF 下载和本机 PostgreSQL 接口验收。"""

import os
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.infra.database import engine, get_session
from app.modules.auth.security import create_access_token


CLAIMS = "/api/v1/claims"
GUIDES = "/api/v1/claim-guides"
APPLICATION_FORM = f"{GUIDES}/application-form"
MEDICAL_POLICY = "10000000-0000-0000-0000-000000000001"
ACCIDENT_POLICY = "10000000-0000-0000-0000-000000000002"
MEDICAL_CLAIM = "CLM-DEMO-2026-0001"
ACCIDENT_CLAIM = "CLM-DEMO-2025-0002"
OWNER = {"Authorization": f"Bearer {create_access_token(1, 'demo')}"}
OTHER_USER = {"Authorization": f"Bearer {create_access_token(999999999, 'other')}"}


class ClaimApplicationFormTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_download_and_missing_file(self):
        from app.main import app

        # 下载链接可以直接在浏览器打开，客户端没有默认用户请求头。
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(APPLICATION_FORM)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "application/pdf")
            self.assertEqual(
                response.headers["content-disposition"],
                'attachment; filename="claim-application-form.pdf"',
            )
            self.assertTrue(response.content.startswith(b"%PDF-1.4"))
            pdf = PdfReader(BytesIO(response.content), strict=True)
            self.assertEqual(len(pdf.pages), 1)
            page_text = pdf.pages[0].extract_text()
            for field in ("理赔申请表", "申请人姓名", "被保险人姓名", "保单号",
                          "出险时间", "理赔类型", "事故经过说明"):
                self.assertIn(field, page_text)

            with TemporaryDirectory() as temp:
                # 替换路径即可模拟缺失，无需移动或删除实际 PDF。
                with patch(
                    "app.modules.claim.service.APPLICATION_FORM_PATH", Path(temp) / "missing.pdf"
                ):
                    missing = await client.get(APPLICATION_FORM)
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json(), {
                "code": "APPLICATION_FORM_NOT_FOUND",
                "message": "理赔申请表文件不存在",
            })


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class ClaimPostgresAcceptance(unittest.IsolatedAsyncioTestCase):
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
            self.assertTrue(await self.snapshot() == before, "表结构或原始数据发生变化")

        self.addAsyncCleanup(rollback_and_verify)

        # 每个请求的提交只释放保存点，测试结束后回滚最外层事务。
        factory = async_sessionmaker(
            self.conn, expire_on_commit=False, autoflush=False,
            join_transaction_mode="create_savepoint",
        )

        async def test_session():
            async with factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_session: test_session}))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def snapshot(self):
        schema = {}
        records = {}
        for table in ("claims", "policies", "insurance_plans", "insurance_plan_items"):
            columns = (await self.conn.execute(text("""
                select a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                       pg_get_expr(d.adbin, d.adrelid)
                from pg_attribute a
                left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
                where a.attrelid = to_regclass(:table) and a.attnum > 0 and not a.attisdropped
                order by a.attnum
            """), {"table": table})).all()
            constraints_and_indexes = (await self.conn.execute(text("""
                select conname::text as name, pg_get_constraintdef(oid) as definition
                from pg_constraint where conrelid = to_regclass(:table)
                union all
                select indexrelid::regclass::text, pg_get_indexdef(indexrelid)
                from pg_index where indrelid = to_regclass(:table)
                order by name, definition
            """), {"table": table})).all()
            schema[table] = (columns, constraints_and_indexes)
            # 表名来自上方常量，保留整行以检查回滚后既有记录未变。
            records[table] = (await self.conn.execute(text(
                f"select to_jsonb(t)::text from {table} as t order by t.id"
            ))).scalars().all()
        return schema, records

    async def call(self, method, path, expected=200, *, headers=None, **kwargs):
        response = await self.client.request(
            method, path, headers=OWNER if headers is None else headers, **kwargs
        )
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    async def list_claims(self, **filters):
        return (await self.call("GET", CLAIMS, params=filters))["items"]

    async def test_claim_list_filters_and_order(self):
        claims = await self.list_claims()
        self.assertEqual([row["claim_number"] for row in claims], [MEDICAL_CLAIM, ACCIDENT_CLAIM])
        self.assertTrue(all(row["user_id"] == 1 for row in claims))
        order = [
            (datetime.fromisoformat(row["updated_at"]), datetime.fromisoformat(row["submitted_at"]),
             UUID(row["id"]))
            for row in claims
        ]
        self.assertEqual(order, sorted(order, reverse=True))
        medical, accident = claims
        self.assertIsNone(medical["amount"])
        self.assertEqual(medical["status_message"], "保险公司正在审核材料，可能要求补充资料")
        self.assertEqual(medical["policy"]["policy_number"], "POL-DEMO-2026-0001")
        self.assertEqual(accident["policy_id"], ACCIDENT_POLICY)

        self.assertEqual(await self.list_claims(status="reviewing"), [medical])
        self.assertEqual(await self.list_claims(policy_id=ACCIDENT_POLICY), [accident])
        self.assertEqual(await self.list_claims(policy_id=ACCIDENT_POLICY, status="paid"), [accident])
        self.assertEqual(await self.list_claims(policy_id=ACCIDENT_POLICY, status="reviewing"), [])
        self.assertEqual(await self.call("GET", CLAIMS, headers=OTHER_USER), {"items": []})
        await self.call("GET", CLAIMS, 422, params={"status": "unknown"})
        await self.call("GET", CLAIMS, 422, params={"policy_id": "invalid"})
        unauthenticated = await self.call("GET", CLAIMS, 401, headers={})
        self.assertEqual(unauthenticated["code"], "UNAUTHORIZED")

    async def test_claim_detail_and_ownership(self):
        claim, = await self.list_claims(status="reviewing")
        path = f"{CLAIMS}/{claim['id']}"
        self.assertEqual(await self.call("GET", path), claim)
        not_found = {
            "code": "CLAIM_NOT_FOUND",
            "message": "理赔记录不存在或不属于当前用户",
        }
        self.assertEqual(await self.call("GET", f"{CLAIMS}/{uuid4()}", 404), not_found)
        self.assertEqual(await self.call("GET", path, 404, headers=OTHER_USER), not_found)
        await self.call("GET", f"{CLAIMS}/not-a-uuid", 422)
        unauthenticated = await self.call("GET", path, 401, headers={})
        self.assertEqual(unauthenticated["code"], "UNAUTHORIZED")

    async def test_claim_without_policy_is_retained(self):
        claim_id = uuid4()
        await self.conn.execute(text("""
            insert into claims (id, user_id, claim_type)
            values (:id, 1, 'medical')
        """), {"id": claim_id})
        records = await self.list_claims(status="submitted")
        claim = await self.call("GET", f"{CLAIMS}/{claim_id}")
        self.assertIn(claim, records)
        for field in ("policy", "policy_id", "product_id", "claim_number", "amount", "description"):
            self.assertIsNone(claim[field], field)
        self.assertEqual(claim["status_message"], "理赔申请已提交，等待保险公司受理")

    async def test_guides_use_policy_category_insurer_and_status(self):
        expected_materials = {
            MEDICAL_POLICY: {"病历", "出院小结", "费用发票与清单", "医保结算单"},
            ACCIDENT_POLICY: {"意外事故证明", "门急诊或住院病历", "医疗费用票据"},
        }
        common = {"理赔申请书", "被保险人有效身份证件", "收款银行卡信息"}
        base_notes = [
            "本商城不直接受理、审核或支付理赔。",
            "具体材料、时效和结论以承保公司要求为准。",
        ]
        for policy_id, category in ((MEDICAL_POLICY, "medical"), (ACCIDENT_POLICY, "accident")):
            with self.subTest(category=category):
                policy = await self.call("GET", f"/api/v1/policies/{policy_id}")
                guide = await self.call("GET", f"{GUIDES}/{policy_id}")
                self.assertEqual(policy["product"]["category"], category)
                self.assertEqual(guide["product_name"], policy["product"]["name"])
                self.assertEqual(guide["product_id"], policy["product_id"])
                self.assertEqual(guide["policy_id"], policy_id)
                self.assertEqual(guide["download_uri"], APPLICATION_FORM)
                self.assertIn(policy["product"]["insurer"], guide["steps"][0]["description"])
                materials = {row["name"]: row for row in guide["materials"]}
                self.assertEqual(set(materials), common | expected_materials[policy_id])
                self.assertTrue(all(materials[name]["required"] for name in common))
                self.assertEqual(materials["理赔申请书"]["remark"], "可下载教学版申请表参考填写。")
                if category == "medical":
                    self.assertEqual(guide["notes"], base_notes)
                else:
                    self.assertEqual(guide["notes"][:2], base_notes)
                    self.assertTrue(any("保单状态与出险时间" in note for note in guide["notes"][2:]))

        not_found = {"code": "POLICY_NOT_FOUND", "message": "保单不存在或不属于当前用户"}
        self.assertEqual(await self.call("GET", f"{GUIDES}/{uuid4()}", 404), not_found)
        self.assertEqual(
            await self.call("GET", f"{GUIDES}/{MEDICAL_POLICY}", 404, headers=OTHER_USER),
            not_found,
        )
        unauthenticated = await self.call("GET", f"{GUIDES}/{MEDICAL_POLICY}", 401, headers={})
        self.assertEqual(unauthenticated["code"], "UNAUTHORIZED")

    async def test_guide_is_available_for_policy_generated_by_plan_purchase(self):
        # 让 PUT 生成测试方案，原有方案的临时状态变更一并回滚。
        await self.conn.execute(text("""
            update insurance_plans set status = 'insured'
            where user_id = 1 and status in ('uninsured', 'applying')
        """))
        product_id = (await self.conn.execute(text("""
            select id from products where status = 'active' and category = 'critical_illness'
            order by id limit 1
        """))).scalar_one()
        plan_api = "/api/v1/insurance-plans"
        plan = await self.call("PUT", f"{plan_api}/current", json={
            "plan_name": "理赔指引联动验收方案",
            "items": [{"product_id": product_id}],
        })
        item = plan["items"][0]
        completed = await self.call("PATCH", f"{plan_api}/{plan['id']}/items/{item['id']}/insured")
        self.assertEqual(completed["status"], "insured")

        policies = (await self.call("GET", "/api/v1/policies"))["items"]
        new_policy, = [
            row for row in policies
            if (row["policy_snapshot"] or {}).get("plan_item_id") == item["id"]
        ]
        self.assertEqual(new_policy["policy_number"], f"POL-DEMO-{UUID(item['id']).hex[:8].upper()}")
        guide = await self.call("GET", f"{GUIDES}/{new_policy['id']}")
        self.assertEqual(guide["policy_id"], new_policy["id"])
        self.assertEqual(guide["product_id"], product_id)
        self.assertEqual(guide["product_name"], item["product"]["name"])
        self.assertEqual(guide["download_uri"], APPLICATION_FORM)
        self.assertIn("专科重疾诊断证明", {row["name"] for row in guide["materials"]})

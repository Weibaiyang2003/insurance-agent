import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product

from .models import InsurancePlan, InsurancePlanItem


class InsurancePlanRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_owned_with_items(
        self, user_id: int
    ) -> list[tuple[InsurancePlan, list[tuple[InsurancePlanItem, Product]]]]:
        stmt = (
            select(InsurancePlan, InsurancePlanItem, Product)
            .select_from(InsurancePlan)
            .outerjoin(InsurancePlanItem, InsurancePlanItem.plan_id == InsurancePlan.id)
            .outerjoin(Product, Product.id == InsurancePlanItem.product_id)
            # 只查询当前用户保存的方案。
            .where(InsurancePlan.user_id == user_id)
            .order_by(
                InsurancePlan.updated_at.desc(),
                InsurancePlan.id.desc(),
                InsurancePlanItem.priority,
                InsurancePlanItem.id,
            )
        )
        # 一个方案计划有多个方案项--->按照方案id进行分组
        grouped = {}
        for plan, item, product in (await self.session.execute(stmt)).all():
            if plan.id not in grouped:
                grouped[plan.id] = (plan, [])
            if item is not None:
                grouped[plan.id][1].append((item, product))
        return list(grouped.values())

    async def get_current_owned_with_items(
        self, user_id: int
    ) -> tuple[InsurancePlan | None, list[tuple[InsurancePlanItem, Product]]]:
        # 先选择出最近的一份未全部投保的方案---按更新时间判断
        latest_plan = (
            select(InsurancePlan.id)
            .where(
                InsurancePlan.user_id == user_id,
                InsurancePlan.status.in_(["uninsured", "applying"]),
            )
            .order_by(InsurancePlan.updated_at.desc(), InsurancePlan.id.desc())
            .limit(1)
            .subquery()
        )
        # 根据 latest_plan 选出的方案 ID，查询完整方案及其所有方案项。
        stmt = (
            select(InsurancePlan, InsurancePlanItem, Product)
            .select_from(InsurancePlan)
            .join(latest_plan, InsurancePlan.id == latest_plan.c.id)
            .outerjoin(InsurancePlanItem, InsurancePlanItem.plan_id == InsurancePlan.id)
            .outerjoin(Product, Product.id == InsurancePlanItem.product_id)
            .order_by(InsurancePlanItem.priority, InsurancePlanItem.id)
        )
        rows = (await self.session.execute(stmt)).all()
        if not rows:
            return None, []
        # 不能用res.scalars().all()----取出来的是每行第一个对象
        # 原来的分组示例（现在每行还会附带第三列产品信息）：
        # rows = [
        #     (方案A, 方案项1),
        #     (方案A, 方案项2),
        #     (方案A, 方案项3),
        # ]
        return rows[0][0], [
            (item, product) for _, item, product in rows if item is not None
        ]

    async def get_owned_with_items(
        self, user_id: int, plan_id: UUID
    ) -> tuple[InsurancePlan | None, list[tuple[InsurancePlanItem, Product]]]:
        # 同一条sql查询某个用户的指定方案，同时返回这个方案里的所有方案项。
        # 在外连接没有方案项的时候，也能查到方案本身
        stmt = (
            select(InsurancePlan, InsurancePlanItem, Product)
            .select_from(InsurancePlan)
            # `outerjoin` 是左外连接，在方案没有任何方案项时，也能查到方案本身。
            .outerjoin(InsurancePlanItem, InsurancePlanItem.plan_id == InsurancePlan.id)
            .outerjoin(Product, Product.id == InsurancePlanItem.product_id)
            .where(InsurancePlan.id == plan_id, InsurancePlan.user_id == user_id)
            .order_by(InsurancePlanItem.priority, InsurancePlanItem.id)
        )
        rows = (await self.session.execute(stmt)).all()
        if not rows:
            return None, []
        # 不能用res.scalars().all()----取出来的是每行第一个对象
        # 原来的分组示例（现在每行还会附带第三列产品信息）：
        # rows = [
        #     (方案A, 方案项1),
        #     (方案A, 方案项2),
        #     (方案A, 方案项3),
        # ]
        # 方案计划名是一样的
        return rows[0][0], [
            (item, product) for _, item, product in rows if item is not None
        ]

    async def lock_user(self, user_id: int) -> bool:
        """锁定有效的用户行，串行执行同一用户的保存请求。"""
        result = await self.session.execute(
            text("select id from users where id = :user_id and status = 'active' for update"),
            {"user_id": user_id},
        )
        return result.scalar_one_or_none() is not None

    async def lock_current_owned_plan(self, user_id: int) -> InsurancePlan | None:
        """查询并锁定当前用户最近一份未完成投保的方案。"""
        stmt = (
            select(InsurancePlan)
            .where(
                InsurancePlan.user_id == user_id,
                InsurancePlan.status.in_(["uninsured", "applying"]),
            )
            .order_by(InsurancePlan.updated_at.desc(), InsurancePlan.id.desc())
            .limit(1)
            # 进行一个锁定
            .with_for_update()
        )
        return await self.session.scalar(stmt)

    async def lock_owned_plan(self, user_id: int, plan_id: UUID) -> InsurancePlan | None:
        # 更新前锁定方案行（加锁），同一方案的两次投保更新会顺序执行
        stmt = (
            select(InsurancePlan)
            .where(InsurancePlan.id == plan_id, InsurancePlan.user_id == user_id)
            .with_for_update()
        )
        return await self.session.scalar(stmt)

    async def get_products_by_ids(self, product_ids: list[int]) -> dict[int, Product]:
        """一次查询请求涉及的全部产品，并按产品 ID 建立映射。"""
        if not product_ids:
            return {}
        result = await self.session.scalars(
            select(Product).where(Product.id.in_(product_ids))
        )
        return {product.id: product for product in result.all()}

    async def list_items(self, plan_id: UUID) -> list[InsurancePlanItem]:
        # 列出当前方案计划下的所有的方案项
        result = await self.session.scalars(
            select(InsurancePlanItem)
            .where(InsurancePlanItem.plan_id == plan_id)
            .order_by(InsurancePlanItem.priority, InsurancePlanItem.id)
        )
        return list(result.all())

    async def list_items_with_products(
        self, plan_id: UUID
    ) -> list[tuple[InsurancePlanItem, Product]]:
        stmt = (
            select(InsurancePlanItem, Product)
            .outerjoin(Product, Product.id == InsurancePlanItem.product_id)
            .where(InsurancePlanItem.plan_id == plan_id)
            .order_by(InsurancePlanItem.priority, InsurancePlanItem.id)
            # 在 flush 后显式重读数据库值，覆盖 Session 中已有的对象属性。
            .execution_options(populate_existing=True)
        )
        return [tuple(row) for row in (await self.session.execute(stmt)).all()]

    def add_plan(self, plan: InsurancePlan) -> None:
        self.session.add(plan)

    def add_items(self, items: list[InsurancePlanItem]) -> None:
        self.session.add_all(items)

    async def delete_item(self, item: InsurancePlanItem) -> None:
        await self.session.delete(item)

    async def get_user_display_name(self, user_id: int) -> str | None:
        return await self.session.scalar(
            text("select coalesce(nullif(display_name, ''), username) from users where id = :user_id"),
            {"user_id": user_id},
        )

    async def create_demo_policy_if_absent(
        self,
        plan: InsurancePlan,
        item: InsurancePlanItem,
        product: Product,
        fallback_name: str | None,
    ) -> None:
        """在投保事务中写入教学保单；重复请求不覆盖已有保单。"""
        profile = plan.insured_profile or {}
        profile_name = profile.get("name")
        name = (
            profile_name.strip()
            if isinstance(profile_name, str) and profile_name.strip()
            else (fallback_name or "").strip() or "演示用户"
        )
        phone = profile.get("phone")
        phone = phone.strip() if isinstance(phone, str) and phone.strip() else None
        now_utc = datetime.now(timezone.utc)
        suffix = item.id.hex[:8].upper()
        policy_snapshot = {
            "plan_id": str(plan.id),
            "plan_item_id": str(item.id),
            "product_id": product.id,
            "product_name": product.name,
            "category": product.category,
            "insurer": product.insurer,
        }
        coverage_snapshot = {
            "category": product.category,
            "product_name": product.name,
            "annual_premium_budget": (
                str(item.annual_premium_budget)
                if item.annual_premium_budget is not None
                else None
            ),
        }
        await self.session.execute(
            text("""
                insert into policies (
                    id, user_id, product_id, policy_number, application_no, status,
                    effective_at, expires_at, paid_at, issued_at,
                    holder_name, insured_name, insured_phone, premium_amount,
                    payment_frequency, beneficiary, policy_snapshot, coverage_snapshot
                ) values (
                    :id, :user_id, :product_id, :policy_number, :application_no, 'active',
                    :effective_at, :expires_at, :paid_at, :issued_at,
                    :holder_name, :insured_name, :insured_phone, :premium_amount,
                    'annual', cast(:beneficiary as jsonb),
                    cast(:policy_snapshot as jsonb), cast(:coverage_snapshot as jsonb)
                )
                on conflict (policy_number) do nothing
            """),
            {
                "id": uuid4(),
                "user_id": plan.user_id,
                "product_id": product.id,
                "policy_number": f"POL-DEMO-{suffix}",
                "application_no": f"APP-DEMO-{suffix}",
                "effective_at": now_utc,
                "expires_at": now_utc + timedelta(days=365),
                "paid_at": now_utc,
                "issued_at": now_utc,
                "holder_name": name,
                "insured_name": name,
                "insured_phone": phone,
                "premium_amount": (
                    item.annual_premium_budget
                    if item.annual_premium_budget is not None
                    else product.min_premium
                ),
                "beneficiary": json.dumps({"type": "法定受益人"}, ensure_ascii=False),
                "policy_snapshot": json.dumps(policy_snapshot, ensure_ascii=False),
                "coverage_snapshot": json.dumps(coverage_snapshot, ensure_ascii=False),
            },
        )

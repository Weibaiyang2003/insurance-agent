from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product

from .exceptions import (
    InsurancePlanInvalidRequest,
    InsurancePlanItemNotFound,
    InsurancePlanNotFound,
    InsurancePlanUserUnavailable,
)
from .models import InsurancePlan, InsurancePlanItem
from .repository import InsurancePlanRepository
from .schemas import (
    InsurancePlanItemResponse,
    InsurancePlanProductSummary,
    InsurancePlanResponse,
    InsurancePlanSaveRequest,
)


class InsurancePlanService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = InsurancePlanRepository(session)

    @staticmethod
    def _build_plan_response(
        plan: InsurancePlan,
        pairs: list[tuple[InsurancePlanItem, Product]],
    ) -> InsurancePlanResponse:
        # 将ORM对象----pydantic对象
        response = InsurancePlanResponse.model_validate(plan)
        response.items = [
            InsurancePlanItemResponse(
                id=item.id,
                plan_id=item.plan_id,
                product_id=item.product_id,
                category=product.category,
                product=InsurancePlanProductSummary.model_validate(product),
                priority=item.priority,
                recommendation_reason=item.recommendation_reason,
                annual_premium_budget=item.annual_premium_budget,
                status=item.status,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item, product in pairs
        ]
        return response

    async def list_plans(self, user_id: int) -> list[InsurancePlanResponse]:
        """列出所有投保计划。"""
        async with self.session.begin():
            groups = await self.repository.list_owned_with_items(user_id)
            return [self._build_plan_response(plan, pairs) for plan, pairs in groups]

    async def get_current_plan(self, user_id: int) -> InsurancePlanResponse:
        # 最近的一份未全部投保的方案
        async with self.session.begin():
            plan, pairs = await self.repository.get_current_owned_with_items(user_id)
            # 没有待继续投保的方案时，按接口文档返回 404。
            if plan is None:
                raise InsurancePlanNotFound()
            return self._build_plan_response(plan, pairs)

    async def get_plan(self, user_id: int, plan_id: UUID) -> InsurancePlanResponse:
        # 根据用户id和方案计划id---得到对应用户的投保计划(方案名+方案项)
        async with self.session.begin():
            # 得到方案名和方案项
            plan, pairs = await self.repository.get_owned_with_items(user_id, plan_id)
            if plan is None:
                raise InsurancePlanNotFound()
            # 将ORM对象----pydantic对象，具体组装复用统一辅助方法。
            return self._build_plan_response(plan, pairs)

    async def save_current_plan(
        self, user_id: int, request: InsurancePlanSaveRequest
    ) -> InsurancePlanResponse:
        async with self.session.begin():
            # 1. 计算已填写的预算
            budgets = [
                item.annual_premium_budget
                for item in request.items
                if item.annual_premium_budget is not None
            ]
            total_budget = (
                sum(budgets, Decimal("0")).quantize(Decimal("0.01"))
                if budgets
                else None
            )
            # 2，同一用户的保存请求先排队
            if not await self.repository.lock_user(user_id):
                raise InsurancePlanUserUnavailable()
            plan = await self.repository.lock_current_owned_plan(user_id)
            # 3. 一次性查询全部产品，效验存在和险种
            products = await self.repository.get_products_by_ids(
                [item.product_id for item in request.items]
            )
            for item_request in request.items:
                product = products.get(item_request.product_id)
                if product is None:
                    raise InsurancePlanInvalidRequest(f"产品 {item_request.product_id} 不存在")
                if (
                    item_request.category is not None
                    and product.category != item_request.category
                ):
                    raise InsurancePlanInvalidRequest(
                        f"产品 {item_request.product_id} 的险种不匹配"
                    )

            # 4. 创建/更新方案
            if plan is None:
                plan = InsurancePlan(user_id=user_id, plan_name=request.plan_name)
                self.repository.add_plan(plan)
                old_items = []
            else:
                old_items = await self.repository.list_items(plan.id)

            # 按产品 ID 识别保留项和待移除项，先保护已投保项。
            old_by_product = {item.product_id: item for item in old_items}
            requested_ids = {item.product_id for item in request.items}
            if any(
                item.status == "insured" and product_id not in requested_ids
                for product_id, item in old_by_product.items()
            ):
                raise InsurancePlanInvalidRequest("已投保的方案项不能从当前方案中移除")

            plan.plan_name = request.plan_name
            plan.summary = request.summary
            plan.insured_profile = request.insured_profile or {}
            plan.annual_premium_budget = total_budget
            plan.updated_at = func.now()
            # 新方案从内存写入数据库，取得自动生成的 id。
            await self.session.flush()

            # 5. 按产品 ID 同步方案项。
            new_items = []
            current_items = []
            for item_request in request.items:
                item = old_by_product.pop(item_request.product_id, None)
                if item is None:
                    item = InsurancePlanItem(
                        plan_id=plan.id,
                        product_id=item_request.product_id,
                        status="uninsured",
                    )
                    new_items.append(item)
                item.priority = item_request.priority
                item.recommendation_reason = item_request.recommendation_reason
                budget = item_request.annual_premium_budget
                item.annual_premium_budget = (
                    budget.quantize(Decimal("0.01"))
                    if budget is not None  # 排除未填写的预算，保留零元预算（0.00）。
                    else None
                )
                current_items.append(item)

            # 字典中剩下的，是本次请求没有提交的旧方案项。
            for removed_item in old_by_product.values():
                await self.repository.delete_item(removed_item)
            self.repository.add_items(new_items)
            # 6. 根据保存后的方案项计算整体状态。
            plan.status = self._plan_status(current_items)

            # 7. 写入修改并读取完整响应。
            await self.session.flush()
            await self.session.refresh(plan)
            pairs = await self.repository.list_items_with_products(plan.id)
            response = self._build_plan_response(plan, pairs)
        # 正常退出事务后，会自动提交；异常则自动回滚
        return response

    @staticmethod
    def _plan_status(items: list[InsurancePlanItem]) -> str:
        insured_count = sum(item.status == "insured" for item in items)
        if insured_count == 0:
            return "uninsured"
        return "insured" if insured_count == len(items) else "applying"

    async def mark_item_insured(
        self, user_id: int, plan_id: UUID, item_id: UUID
    ) -> InsurancePlanResponse:
        async with self.session.begin():
            # 1. 效验归属，同时锁定方案行。
            plan = await self.repository.lock_owned_plan(user_id, plan_id)
            if plan is None:
                raise InsurancePlanNotFound()
            # 2. 只能从当前方案中寻找目标项
            pairs = await self.repository.list_items_with_products(plan_id)
            # 使用生成器----找到第一个就返回，没找到就为None
            target = next(
                ((item, product) for item, product in pairs if item.id == item_id),
                None,
            )
            if target is None:
                raise InsurancePlanItemNotFound()
            item, product = target
            # 3. 重复调用时，不再修改已投保的投保项
            if item.status != "insured":
                item.status = "insured"
                plan.updated_at = func.now()

            # 重复调用也补查保单，兼容已投保但缺少保单的历史记录。
            fallback_name = await self.repository.get_user_display_name(user_id)
            await self.repository.create_demo_policy_if_absent(
                plan, item, product, fallback_name
            )
            # 4. 更新方案整体状态
            plan.status = self._plan_status([row for row, _ in pairs])
            # 5. 更新数据库
            await self.session.flush()
            await self.session.refresh(plan)
            pairs = await self.repository.list_items_with_products(plan_id)
            response = self._build_plan_response(plan, pairs)
        # 正常退出事务后，会自动提交；异常则自动回滚
        return response
            
        
        

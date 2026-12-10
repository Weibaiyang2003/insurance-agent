from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product

from .models import Policy


class PolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_owned_with_products(
        self, user_id: int, status: str | None = "active"
    ) -> list[tuple[Policy, Product]]:
        stmt = (
            select(Policy, Product)
            .join(Product, Product.id == Policy.product_id)
            .where(Policy.user_id == user_id)
        )
        if status and status != "all":
            stmt = stmt.where(Policy.status == status)

        # 生效和创建时间相同时，用主键保证排序稳定。
        stmt = stmt.order_by(Policy.effective_at.desc(), Policy.created_at.desc(), Policy.id.desc())
        result = await self.session.execute(stmt)
        return [(policy, product) for policy, product in result.tuples()]

    async def get_owned_with_product(
        self, user_id: int, policy_id: UUID
    ) -> tuple[Policy, Product] | None:
        stmt = (
            select(Policy, Product)
            .join(Product, Product.id == Policy.product_id)
            .where(Policy.id == policy_id, Policy.user_id == user_id)
        )
        result = await self.session.execute(stmt)
        row = result.tuples().one_or_none()
        if row is None:
            return None
        policy, product = row
        return policy, product

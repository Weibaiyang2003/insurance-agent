from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import InsurerApiAdapter, PremiumQuote, ProductPricingBinding, ProductPricingSchema


class PremiumRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_active_schema(self, product_id: int, scenario: str = "premium_by_coverage") -> ProductPricingSchema | None:
        """ 查询某个保险产品当前启用的保费试算模板 """
        stmt = (select(ProductPricingSchema)
            .where(
                ProductPricingSchema.product_id == product_id,
                ProductPricingSchema.scenario == scenario,
                ProductPricingSchema.status == "active",
            )
            .order_by(ProductPricingSchema.activated_at.desc().nullslast()))
        res = await self.session.execute(stmt)
        return res.scalar()  # 返回None/ORM对象

    async def get_active_binding_bundle(self, product_id: int, scenario: str = "premium_by_coverage") -> tuple[ProductPricingBinding, ProductPricingSchema, InsurerApiAdapter] | None:
        """
        给保费试算找出指定产品、指定场景下最近更新的一套生效配置  
        """
        stmt = (
            select(ProductPricingBinding, ProductPricingSchema, InsurerApiAdapter)
            .join(ProductPricingSchema, ProductPricingSchema.id == ProductPricingBinding.pricing_schema_id)
            .join(InsurerApiAdapter, InsurerApiAdapter.id == ProductPricingBinding.adapter_id)
            .where(
                ProductPricingBinding.product_id == product_id,
                ProductPricingSchema.product_id == product_id,
                ProductPricingSchema.scenario == scenario,
                ProductPricingBinding.status == "active",
                ProductPricingSchema.status == "active",
                InsurerApiAdapter.status == "active",
            )
            .order_by(ProductPricingBinding.updated_at.desc())
        )
        # 有结果就只取第一行（binding，schema，adapter）
        res = await self.session.execute(stmt)
        row = res.first()
        return tuple(row) if row  else None

    async def add_quote(self, quote: PremiumQuote) -> None:
        """ 一条新建的试算记录登记到数据库会话里 """
        self.session.add(quote)

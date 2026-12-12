""" 整个产品功能的统一管理 """

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Product
from .repository import ProductRepository
from .exceptions import ProductNotFound
from decimal import Decimal


class ProductService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = ProductRepository(session)

    async def get_product(self, product_id: int) -> Product:
        product = await self.repository.get_by_id(product_id)
        if product is None:
            raise ProductNotFound()
        return product

    # 显示产品
    async def list_product(self,category: str | None = None,) -> list[Product]:
        return await self.repository.query_by_category(category)


 
    async def query_product_page(
            self,
            category:str,
            product_name:str,
            page:int,
            page_size:int
    )->tuple[list,int]:
        return await self.repository.find_page(category,product_name,page,page_size)
    
    
    async def list_candidates(
        self,
        categories: list[str],
        premium_min: Decimal | None,
        limit_per_category: int,
    ) -> list[Product]:
        return await self.repository.find_candidates(
            categories=categories,
            premium_min=premium_min,
            limit_per_category=limit_per_category,
        )

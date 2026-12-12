from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from decimal import Decimal
from app.common.schemas import PageResult
from app.infra.database import get_session
from app.modules.product.schemas import ProductResponse
from app.modules.product.service import ProductService
from app.modules.premium.schemas import PricingSchemaResponse
from app.modules.premium.service import PremiumService

# 加上统一前缀
router = APIRouter(prefix="/api/v1/products", tags=["产品相关接口"])

# 1.抽取公共函数，来生成service---避免每个接口要重复定义service = ProductService(session)
def get_product_service(session: AsyncSession = Depends(get_session)):
    return ProductService(session)
# 2.需要什么，就让FastAPI注入什么，把这个依赖的东西作为参数
# 3.在参数列表中，指定这个依赖的内容的来源，Depends(来源函数名)

@router.get("/list_total", response_model=PageResult[ProductResponse])
async def query_product_page(
        category:str|None=None,
        product_name:str|None=None,
        page:int=Query(default=1,ge=1),
        page_size:int=Query(default=20,ge=5,le=50),
        service:ProductService = Depends(get_product_service)
):
    # 2.查询，返回turple[list[Product],int]
    products,total = await service.query_product_page(category,product_name,page,page_size)

    return PageResult(items=products,page=page,page_size=page_size,total=total)


@router.get("", response_model=list[ProductResponse])
async def list_product(
    category: str | None = None,
    service:ProductService = Depends(get_product_service)
):
    # 调用Service，返回product列表
    return await service.list_product(category)

# 查询推荐产品----》agent
@router.get("/candidates", response_model=list[ProductResponse])
async def list_candidates(
    categories: list[str] = Query(min_length=1),
    premium_min: Decimal | None =Query(default=None, description="只推荐保费低于该值的产品"),
    limit_per_category: int =Query(default=5,description="每个险种返回的数量"),
    service:ProductService = Depends(get_product_service)
) -> list[ProductResponse]:
    # 2.查询结果
    return await service.list_candidates(
        categories=categories,
        premium_min=premium_min,
        limit_per_category=limit_per_category,
    )


@router.get("/{product_id}/pricing-schema", response_model=PricingSchemaResponse)
async def get_product_pricing_schema(
    product_id: int,
    scenario: str = Query(default="premium_by_coverage"),
    session: AsyncSession = Depends(get_session),
):
    return await PremiumService(session).get_pricing_schema(product_id, scenario)


@router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: int,
    service: ProductService = Depends(get_product_service),
):
    return await service.get_product(product_id)

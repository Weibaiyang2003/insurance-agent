from sqlalchemy import select, func, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product.models import Product
from decimal import Decimal

class ProductRepository:
    """ 产品数据库crud """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, product_id: int) -> Product | None:
        return await self.session.scalar(
            select(Product).where(Product.id == product_id, Product.status == "active")
        )


    # 按类别查询
    async def query_by_category(
        self,
        category: str | None = None,
    ) -> list[Product]:

        # 1.动态组装查询条件
        # 1.1.产品必须是上架产品，status是active
        conditions = [Product.status == 'active']
        # 1.1.分类条件
        if category:
            conditions.append(Product.category == category)

        # 2.执行查询 asc---升序
        stmt = select(Product).where(*conditions).order_by(Product.id.asc())
        res = await self.session.execute(stmt)

        # 3. 返回结果
        return res.scalars().all()
    
        """
        res.scalars()	获取 ScalarResult，提取每行中的 ORM 对象
        res.scalars().all()	获取所有 ORM 对象，返回列表
        res.scalars().first()	获取第一个对象，没有则返回 None
        res.scalar_one_or_none()	获取唯一对象，无结果返回 None，多条则报错
        """

    # 按类别，产品名 以及页码继续查找
    async def find_page(
            self,
            category:str|None,
            product_name:str|None,
            page:int,
            page_size:int,
            
    ) -> tuple[list[Product],int]:
        skip = (page-1) * page_size
        condition = [Product.status=='active']
        if category:
            condition.append(Product.category==category)
        if product_name:
            condition.append(Product.name==product_name)
        # 1. 查询符合条件的总数
        cnt_stmt = select(func.count()).select_from(Product).where(*condition)
        count_res = await self.session.execute(cnt_stmt)
        total = count_res.scalar_one()

        stmt = select(Product).where(*condition).offset(skip).limit(page_size).order_by(Product.id.asc())
        res = await self.session.execute(stmt)
        product_nums = res.scalars().all()
        return product_nums,total

    # 弊端就是进行大量的数据库操作
    # async def find_candidates(
    #     self,
    #     categories: list[str],
    #     premium_min: Decimal | None,
    #     limit_per_category: int,
    # ) -> list[Product]:
    #     # 每个险种查limit_per_category条，所以先定义list，收集结果
    #     candidate_products: list[Product] = []

    #     # 利用dict去重，并保留调用方传入的险种顺序，然后遍历逐个查询
    #     for category in dict.fromkeys(categories):
    #         conditions = [
    #             Product.status == "active",
    #             Product.category == category,
    #         ]
    #         if premium_min is not None:
    #             conditions.append(Product.min_premium <= premium_min)

    #         products = await self.session.scalars(
    #             select(Product)
    #             .where(*conditions)
    #             .order_by(
    #                 # 空值排最后面
    #                 Product.min_premium.asc().nullslast(),
    #                 Product.id.asc(),
    #             )
    #             .limit(limit_per_category)
    #         )
    #         candidate_products.extend(products.all())

    #     return candidate_products
    

   

    async def find_candidates(
        self,
        categories: list[str],
        premium_min: Decimal | None,
        limit_per_category: int,
    ) -> list[Product]:
        # 去重例如：
        # ["life", "medical", "life"] → ["life", "medical"]
        categories = list(dict.fromkeys(categories))

        conditions = [
            Product.status == "active",

            # IN：一次筛选所有指定险种
            Product.category.in_(categories),
        ]
        if premium_min is not None:
            conditions.append(Product.min_premium <= premium_min)

        ranked = (
            select(
                # 子查询只需要产品 ID 和编号。
                # 将 ID 命名为 product_id，方便外层关联。
                Product.id.label("product_id"),

                # row_number()：给记录依次编号---窗口函数
                func.row_number()
                .over(
                    # 1. 每个险种分别编号，编号均从 1 开始。
                    partition_by=Product.category,

                    # 2. 决定每个险种内部的排序
                    order_by=(
                        Product.min_premium.asc().nullslast(),
                        # 保费相同时按 ID 排序，保证顺序稳定。
                        Product.id.asc(),
                    ),
                )
                # 将编号列命名为 rn。
                .label("rn"),
            )
            # 条件筛选
            .where(*conditions)

            # 3. 生成子查询，供外层筛选 rn。
            # 窗口函数在where之后计算，因此不能在同一层
            # where中直接筛选它生成的编号。
            .subquery()
        )

        # 4. 按调用方给出的险种顺序返回结果。
        # 例如 ["life", "medical"]：
        # CASE category WHEN 'life' THEN 0 WHEN 'medical' THEN 1 END
        category_order = case(
            {category: index for index, category in enumerate(categories)},
            value=Product.category,
        )

        # 真正的sql语句查询
        stmt = (
            select(Product)

            # 5. 子查询只有 ID 和编号，
            # 通过产品 ID 关联回 products，取得完整产品信息。
            .join(ranked, Product.id == ranked.c.product_id)

            # 6. 每个险种只取前 N 条。
            # ranked.c 用来访问子查询输出的列，rn 就是前面命名的编号列。
            .where(ranked.c.rn <= limit_per_category)

            .order_by(category_order, ranked.c.rn)
        )

        result = await self.session.scalars(stmt)
        return result.all()

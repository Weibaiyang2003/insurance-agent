from decimal import Decimal
import json
from langchain.tools import tool
from fastapi.encoders import jsonable_encoder

from app.infra.database import AsyncSessionFactory
from app.modules.product.models import Product
from app.modules.product.service import ProductService
from app.rag.models import ParentChunk

# 工具的三要素：工具名，工具描述，工具参数
@tool(response_format='content_and_artifact')
async def query_candidate_products(
    categories: list[str],
    premium_min: Decimal | None = None,
    limit_per_category: int = 5
):
    """
    根据可推荐的险种和保费（可选）来查询可用于推荐的候选保险产品。当用户咨询保险产品或需要保险产品推荐时使用。

    Args:
        categories: 产品分类列表，可选值为 medical、critical_illness、life、accident。
        premium_min: 最低保费上限，可选参数，只返回最低保费小于该值的产品。
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认5。
    """

    async with AsyncSessionFactory() as session:
        # 1.初始化Service
        service = ProductService(session)
        # 2.调用Service，得到候选产品
        products: list[Product] = await service.list_candidates(
            categories,
            premium_min,
            limit_per_category
        )
        # 3.返回给AI，最好把Product处理成json返回，json就是字符串
        product_data = [
            jsonable_encoder(product) for product in products
        ]
    # 完成的数据留给产品卡片
    artifact = {"candidate_products":product_data}

    if not product_data:
        return "没有查询到符合条件的保险产品。", artifact
    # 给模型保留推荐所需字段，丢掉不必要的信息，节约token。
    model_data = [
        {
            "product_id": product["id"],
            "name": product["name"],
            "category": product["category"],
            "insurer": product.get("insurer"),
            "min_premium": product.get("min_premium"),
            "max_premium": product.get("max_premium"),
            "target_group": product.get("target_group"),
            "description": product.get("description"),
            "highlights": product.get("highlights") or [],
        }
        for product in product_data
    ]
    content = (
        "候选产品如下，请根据产品详情介绍产品：\n"
        + json.dumps(model_data, ensure_ascii=False,indent=2)
    )
    return content, artifact

@tool(response_format="content_and_artifact")
async def retrieve_insurance_clause(
    query: str,
    product_id: int,
    k:int=5
):
    """查询指定保险产品的条款内容，回答引用条款时保留结果中的方括号编号。

    Args:
        query: 需要从保险条款中查询的问题。
        k: 返回的文档的数量
        product_id: 保险产品ID。
    """

    # 1.导入Retriever---检索器
    from app.rag import retriever

    # 2.检索
    chunks: list[ParentChunk] = await retriever.retrieve(query, product_id, k)

    sources = [
        {
            "source_id": f"C{chunk.product_id}-{chunk.id.hex[:8]}",
            "parent_id": str(chunk.id),
            "product_id": chunk.product_id,
            "clause_name": chunk.clause_name,
            "section_path": chunk.section_path or [],
            "content": chunk.content,
        }
        for chunk in chunks
    ]
    artifact = {"clause_sources": sources}
    if not sources:
        return "没有查询到相关保险产品的条款内容", artifact

    # 3.把查询到的ParentChunk变成字符串
    content = (
        "以下是检索到的条款，回答时请保留对应的方括号引用编号：\n\n"
    )
    content += "\n\n".join(
        f"[{source['source_id']}] "
        f"{source['clause_name']} / "
        f"章节：{' > '.join(source['section_path'])}\n"
        f"{source['content']}"
        for source in sources
    )

    return content, artifact
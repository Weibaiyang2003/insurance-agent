from decimal import Decimal
import json
from langchain.tools import tool
from fastapi.encoders import jsonable_encoder
from langchain_core.runnables import RunnableConfig
from typing import Any

from .schemas import SavePlanItemInput
from app.modules.insurance_plan.repository import InsurancePlanRepository
from app.modules.insurance_plan.schemas import (
    InsurancePlanSaveRequest,
)
from app.modules.insurance_plan.exceptions import InsurancePlanNotFound,InsurancePlanInvalidRequest
from app.modules.insurance_plan.service import InsurancePlanService
from app.infra.database import AsyncSessionFactory
from app.modules.product.models import Product
from app.modules.product.service import ProductService
from app.rag.models import ParentChunk

from langgraph.types import interrupt
from pydantic import ValidationError
from app.core.exceptions import ApplicationError
    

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
    from app.rag import get_retriever

    # 2.检索
    chunks: list[ParentChunk] = await get_retriever().retrieve(query, product_id, k)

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
        "以下是检索到的条款，引用时请原样使用如下方括号编号（如 [C2-a1b2c3d4]，严格按照这种格式来）：\n\n"
    )
    content += "\n\n".join(
        f"[{source['source_id']}] "
        f"{source['clause_name']} / "
        f"章节：{' > '.join(source['section_path'])}\n"
        f"{source['content']}"
        for source in sources
    )

    return content, artifact



def _build_plan_items_artifact(data: dict[str, Any]) -> list[dict[str, Any]]:
    """把方案项转换成前端可展示和跳转投保的产品卡片。"""
    return [
        {
            **item["product"],
            "id": item["id"],
            "plan_id": item["plan_id"],
            "product_id": item["product_id"],
            "priority": item["priority"],
            "annual_premium_budget": item["annual_premium_budget"],
            "recommendation_reason": item["recommendation_reason"],
            "status": item["status"],
        }
        for item in data["items"]
    ]


@tool(response_format="content_and_artifact")
async def get_current_insurance_plan(config: RunnableConfig) -> tuple[str, dict[str, Any]]:
    """查询当前用户的最新方案状态。

    当用户查看或调整当前方案、询问投保入口、表示要去投保，
    或核实方案内的产品是否已投保时使用。
    有待投保方案时同步向前端输出推荐方案产品卡片。
    """
    # 1. 从运行配置中读取当前用户。
    user_id = (config.get("configurable") or {}).get("user_id")
    if user_id is None:
        return "查询方案失败：运行配置中缺少 user_id，无法确定当前用户。", {}

    # 2. 先查待投保方案，查不到再查同一用户的历史方案。
    async with AsyncSessionFactory() as session:
        service = InsurancePlanService(session)
        try:
            current_plan = await service.get_current_plan(user_id)
        except InsurancePlanNotFound:
            plans = await service.list_plans(user_id)
            if not plans:
                return (
                    "当前用户还没有已保存的保险方案，也没有可点击的投保卡片。"
                    "请先收集需求并保存方案后再引导投保。",
                    {},
                )

            latest = plans[0]
            if latest.status == "insured":
                products = "\n".join(
                    f"- {item.product.name}：{'已投保' if item.status == 'insured' else '未投保'}"
                    for item in latest.items
                )
                return (
                    f"当前没有待投保方案，最近方案《{latest.plan_name}》已完成投保。\n"
                    f"方案产品及状态：\n{products}\n"
                    "若用户想继续买保险，请先了解需求并规划新方案。",
                    {},
                )

            # 两次查询之间若刚保存了新方案，按重新查到的状态返回。
            current_plan = latest

    # 3. 给模型保留调整方案需要的信息，给前端返回本轮卡片。
    data = current_plan.model_dump(mode="json")
    model_data = {
        "plan_name": data["plan_name"],
        "summary": data["summary"],
        "status": data["status"],
        "annual_premium_budget": data["annual_premium_budget"],
        "insured_profile": data["insured_profile"],
        "items": [
            {
                "product_id": item["product_id"],
                "name": item["product"]["name"],
                "category": item["category"],
                "priority": item["priority"],
                "annual_premium_budget": item["annual_premium_budget"],
                "recommendation_reason": item["recommendation_reason"],
                "status": item["status"],
            }
            for item in data["items"]
        ],
    }
    return (
        "当前保险方案如下，调整时必须保留已投保的方案项。\n"
        + json.dumps(model_data, ensure_ascii=False, indent=2),
        {"plan_items": _build_plan_items_artifact(data)},
    )

async def _prepare_insurance_plan(user_id:int,save_request:InsurancePlanSaveRequest)->dict[str,Any]:
    """ 只读取效验方案并生成审批预览，不写入方案或方案项 """

    async with AsyncSessionFactory() as session:
        repository = InsurancePlanRepository(session)

        # 1. 批量查询真实产品，效验产品存在性以及险种
        products = await repository.get_products_by_ids([item.product_id for item in save_request.items])

        for item in save_request.items:
            product = products.get(item.product_id)

            if not product:
                raise InsurancePlanInvalidRequest(f"产品 {item.product_id}不存在，请重新查询候选产品")
            
            if item.category and item.category != product.category:
                raise InsurancePlanInvalidRequest(
                    f"产品 {item.product_id} 的险种不匹配，请使用产品的真实分类。"
                )
        # 2. 当前方案中已投保的产品必须保留。
        _, old_pairs = await repository.get_current_owned_with_items(user_id)
        requested_ids = {item.product_id for item in save_request.items}

        if any(
            old_item.status == "insured"
            and old_item.product_id not in requested_ids
            for old_item, _ in old_pairs
        ):
            raise InsurancePlanInvalidRequest(
                "当前方案中已有已投保的产品，请保留这些方案项后重新提交。"
            )

        # 3. 产品名和险种取自数据库，预算转换为字符串。
        preview_items = [
            {
                "product_id": item.product_id,
                "name": products[item.product_id].name,
                "category": products[item.product_id].category,
                "priority": item.priority,
                "annual_premium_budget": (
                    str(item.annual_premium_budget.quantize(Decimal("0.01")))
                    if item.annual_premium_budget is not None
                    else None
                ),
                "recommendation_reason": item.recommendation_reason,
            }
            for item in save_request.items
        ]

    # 4. 到这里数据库会话已关闭，后续可以安全等待人工确认。
    budgets = [
        item.annual_premium_budget
        for item in save_request.items
        if item.annual_premium_budget is not None
    ]

    total_budget = (
        str(sum(budgets, Decimal("0")).quantize(Decimal("0.01")))
        if budgets
        else None
    )

    return {
        "plan_name": save_request.plan_name,
        "summary": save_request.summary,
        "annual_premium_budget": total_budget,
        "items": preview_items,
    }


@tool(response_format='content_and_artifact')
async def save_insurance_plan(plan_name:str,items:list[SavePlanItemInput],config:RunnableConfig,
                              summary:str|None=None,insured_profile:dict[str,Any]|None=None)->tuple[str,dict[str,Any]]:
    """提交保险组合方案供用户确认，确认通过后保存。
    Args:
        plan_name: 方案名称。
        items: 方案产品列表，产品 ID 必须来自真实候选产品查询。
        summary: 方案摘要。
        insured_profile: 被保人画像 JSON 对象（字典）。
    """
    # 1. 效验参数，读取真实产品并生成预览
    user_id = (config.get('configurable') or {}).get('user_id')
    if not user_id:
        return "保存方案失败：无法确定用户信息",{}
    
    try:
        save_request = InsurancePlanSaveRequest(plan_name=plan_name,items= items,summary=summary,insured_profile=insured_profile)
    except ValidationError as exc:
        return f"方案参数不正确，请调整后重试：{exc}",{}
    
    try:
        preview_plan = await _prepare_insurance_plan(user_id,save_request)
    except ApplicationError as exc:
        return f"方案暂时不能提交确认：{exc.message}",{}
    
    # 2. 预览查询的数据库会话已经关闭，交给langgraph进行中断
    decision = interrupt({
        "plan":preview_plan,
        "confirm_info":"请确认是否保存以下保险方案",
        'action':["approve",'reject'],
    })

    # 3. 恢复后由用户决定处理
    if not isinstance(decision,dict) or decision.get('action') !='approve':
        reject_reason = (decision.get('reject_reason') if isinstance(decision,dict) else None) or "用户未填写拒绝理由"

        return f"用户取消了保存方案，拒绝原因是：{reject_reason}。\n 请结合用户意见继续调整方案，不要重复直接保存原方案。",{}
    
    try:
        async with AsyncSessionFactory() as session:
            service = InsurancePlanService(session)
            saved = await service.save_current_plan(user_id,save_request)
    
    except ApplicationError as exc:
        return f"保存方案失败：{exc.message}, 请调整后重试。", {}
    
    if saved.status == "insured":
        return (
            f"保险方案《{saved.plan_name}》已保存成功，所有产品均已投保，本轮没有待投保卡片。",
            {},
        )
    # 转为json数据
    data = saved.model_dump(mode='json')

    return (
        f"保险方案「{saved.plan_name}」已保存成功（共 {len(saved.items)} 款产品），"
        "用户可在下方未投保产品的卡片中点击“去投保”办理。",
        {"plan_items": _build_plan_items_artifact(data)},
    )
from typing import Any

from langchain.tools import tool
from langchain_core.runnables import RunnableConfig

from app.core.exceptions import ApplicationError
from app.infra.database import AsyncSessionFactory
from app.modules.premium.exceptions import (
    InvalidPricingParams,
    MissingPricingParams,
    PricingBindingNotFound,
    PricingSchemaNotFound,
)
from app.modules.premium.schemas import PremiumCalculateRequest
from app.modules.premium.service import PremiumService


@tool
async def get_product_pricing_schema(product_id: int, scenario: str = "premium_by_coverage") -> str:
    """查询真实产品的保费试算模板，包含必填字段、选项和计划编码；具体试算前先调用。"""
    try:
        async with AsyncSessionFactory() as session:
            result = await PremiumService(session).get_pricing_schema(product_id, scenario)
    except PricingSchemaNotFound:
        return "该产品暂未配置在线保费试算模板，请不要编造精确保费，可结合产品的参考保费区间向用户说明。"
    except ApplicationError as exc:
        return f"查询保费试算模板失败：{exc.message}"
    return result.model_dump_json(by_alias=True)


@tool
async def calculate_premium_quote(
    product_id: int,
    answers: dict[str, Any],
    config: RunnableConfig,
    scenario: str = "premium_by_coverage",
) -> str:
    """按产品模板执行模拟保费试算；answers 使用模板字段 key，缺必填参数时先向用户追问。"""
    user_id = (config.get("configurable") or {}).get("user_id")
    try:
        request = PremiumCalculateRequest(product_id=product_id, scenario=scenario, answers=answers)
        async with AsyncSessionFactory() as session:
            result = await PremiumService(session).calculate(request, user_id=user_id)
    except MissingPricingParams as exc:
        return f"{exc.message}。请先向用户追问并补充这些字段，再进行试算。"
    except InvalidPricingParams as exc:
        return f"保费试算参数不正确：{exc.message}。请按试算模板调整后重试。"
    except PricingBindingNotFound:
        return "该产品暂未配置可用的保费试算绑定，请仅说明参考保费区间，不要编造精确保费。"
    except ApplicationError as exc:
        return f"保费试算失败：{exc.message}"
    return result.model_dump_json()

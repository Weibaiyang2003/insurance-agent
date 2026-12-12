from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from .exceptions import InvalidPricingParams, MissingPricingParams, PricingBindingNotFound, PricingSchemaNotFound
from .models import PremiumQuote
from .repository import PremiumRepository
from .schemas import PremiumCalculateRequest, PremiumCalculateResponse, PricingSchemaResponse


MOCK_WARNINGS = [
    "本结果由教学 mock adapter 生成，不构成真实保险报价",
    "真实产品保费以保险公司试算接口和核保结果为准",
]


def _missing(value: Any) -> bool:
    # 效验字段的值，0可以是合法值
    if value is None:
        return True
    if isinstance(value,str):
        if not value.strip():
            return True
    return False


def _flatten_answers(answers: dict) -> dict:
    # 扁平字段优先，嵌套字段只补充尚不存在的 key。
    # {"insured": {"age": 30}, "insured.age": 35}
    nested = {
        f"{key}.{name}": answer
        for key, value in answers.items() if isinstance(value, dict)
        for name, answer in value.items()
    }
    # 扁平字段
    flat = {key: value for key, value in answers.items() if not isinstance(value, dict)}
    return nested | flat


def _validate_fields(fields: list[dict], answers: dict) -> None:
    # 一次列出所有缺项，方便 Agent 在同一轮追问。
    """
    field结构：
    {
    "key": "insured.age",
    "label": "被保人年龄",
    "type": "integer",
    "required": True,
    "min": 0,
    "max": 70,
    }
    """
    missing = [field["key"] for field in fields if field.get("required") and _missing(answers.get(field["key"]))]
    if missing:
        raise MissingPricingParams("缺少保费试算必填项：" + "、".join(missing))

    # 2. 检查已填写的值是否合法
    for field in fields:
        key = field["key"]
        value = answers.get(key)
        # 计划已按费率配置回退，其他字段仍按模板校验。
        if key == "plan_code" or _missing(value):
            continue
        kind = field.get("type")
        parse = Decimal if kind in {"integer", "number", "money"} else str
        try:
            value = parse(str(value))
            if kind == "integer" and value != value.to_integral_value():
                raise InvalidPricingParams(f"{key} 必须是整数")
            if "min" in field and value < parse(str(field["min"])):
                raise InvalidPricingParams(f"{key} 不能小于 {field['min']}")
            if "max" in field and value > parse(str(field["max"])):
                raise InvalidPricingParams(f"{key} 不能大于 {field['max']}")
        except InvalidOperation:
            raise InvalidPricingParams(f"{key} 必须是数字") from None

        options = [option["value"] if isinstance(option, dict) else option for option in field.get("options", [])]
        if options and value not in [parse(str(option)) for option in options]:
            raise InvalidPricingParams(f"{key} 必须是以下选项之一：{options}")


def _calculate_amount(config: dict, answers: dict, base_premium: Any) -> Decimal:
    # 基础保费依次乘以年龄、其他费率系数和保额比例，最后四舍五入到分。
    amount = Decimal(str(base_premium))
    age = answers.get("insured.age")
    for band in config.get("age_factor", []):
        if not _missing(age) and Decimal(str(band["min"])) <= Decimal(str(age)) <= Decimal(str(band["max"])):
            amount *= Decimal(str(band["factor"]))
            break

    for factor, key in (
        ("gender_factor", "insured.gender"),
        ("social_security_factor", "insured.social_security"),
        ("deductible_factor", "coverage.deductible"),
        ("occupation_factor", "insured.occupation_class"),
    ):
        value = answers.get(key)
        if factor not in config or _missing(value):
            continue
        # 费率表里的免赔额键是整数字符串，例如 "10000"。
        if factor == "deductible_factor":
            value = int(Decimal(str(value)))
        amount *= Decimal(str(config[factor].get(str(value), 1)))

    coverage = answers.get("coverage.coverage_amount")
    unit = Decimal(str(config.get("coverage_unit", 0)))
    if config.get("coverage_factor_enabled") and unit > 0 and not _missing(coverage):
        amount *= Decimal(str(coverage)) / unit
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PremiumService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = PremiumRepository(session)

    async def get_pricing_schema(self, product_id: int, scenario: str = "premium_by_coverage") -> PricingSchemaResponse:
        schemas = await self.repository.get_active_schema(product_id, scenario)
        if not schemas:
            raise PricingSchemaNotFound()
        return PricingSchemaResponse(product_id=schemas.product_id, scenario=schemas.scenario,schema_version=schemas.schema_version, schema=schemas.schema_json,)

    async def calculate(self, request: PremiumCalculateRequest, user_id: int | None = None) -> PremiumCalculateResponse:
        # 1. 检查产品 ID，保留原始请求用于落库。
        product_id = request.product_id
        if not product_id or product_id<=0 :
            raise InvalidPricingParams("产品 ID 不合法")
        # request_params = request.model_dump(mode="json")
        # 将{'insured':{'age':30}}  ---> "insured.age": 35
        answers = _flatten_answers(request.answers)

        async with self.session.begin():
            # 2. 读取生效的模板、费率和适配器配置。
            bundle = await self.repository.get_active_binding_bundle(product_id, request.scenario)
            if not bundle:
                raise PricingBindingNotFound()
            # 数据库返回的三个ORM对象
            binding, schema, adapter = bundle

            # 3. 无可用计划时依次回退到 basic、standard、费率表首项。
            config = binding.mock_config
            bases = config.get("base_premium_by_plan", {})
            plan_code = str(answers.get("plan_code", "")).strip()
            if plan_code not in bases:
                preferred = ("basic", "standard", *bases)
                plan_code = next((code for code in preferred if code in bases), "basic")
            answers["plan_code"] = plan_code

            # 对输入的模板答案进行各个字段效验
            _validate_fields(schema.schema_json.get("fields", []), answers)

            # 4. 计算年缴保费，生成 24 小时有效的试算结果。
            amount = _calculate_amount(config, answers, bases.get(plan_code, "100.00"))
            quote_id = uuid4()
            expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
            external_response = {
                "plan_code": plan_code, "annual_premium": str(amount), "payment_frequency": "annual",
                "breakdown": [{
                    "item": "main", "name": plan_code, "premium": str(amount),
                    "source": {"adapter": adapter.insurer_code, "mode": adapter.adapter_type},
                }],
            }
            response = PremiumCalculateResponse(
                quote_id=str(quote_id), product_id=product_id, warnings=MOCK_WARNINGS,
                expires_at=expires_at.isoformat(), **external_response,
            )

            # 5. 按字段映射保存适配器快照，事务正常退出时提交。
            quote = PremiumQuote(
                id=quote_id, user_id=user_id, product_id=product_id,
                request_params=request.model_dump(mode='json'), answers=answers,
                result=response.model_dump(mode="json"), total_premium=amount,
                pricing_mode=response.pricing_mode, expires_at=expires_at,
                pricing_schema_id=schema.id, schema_version=schema.schema_version,
                adapter_id=adapter.id,
                external_request={
                    "external_product_code": binding.external_product_code,
                    "api_code": binding.api_code,
                    # 把insured.age 映射为age
                    "params": {
                        external_key: answers[key]
                        for key, external_key in binding.field_mapping.items()
                        if not _missing(answers.get(key))
                    },
                },
                external_response=external_response,
            )
            await self.repository.add_quote(quote)
            await self.session.flush()
        return response

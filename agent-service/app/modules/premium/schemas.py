from pydantic import BaseModel, Field


class PricingSchemaResponse(BaseModel):
    product_id: int = Field(description="保险产品ID")
    scenario: str = Field(description="试算场景，例如 premium_by_coverage（按保额试算）")
    schema_version: str = Field(description="试算模板版本")
    # 避免遮盖 BaseModel.schema；HTTP 与工具 JSON 中仍使用 schema。
    schema_: dict = Field(alias="schema", description="试算表单模板")


class PremiumCalculateRequest(BaseModel):
    product_id: int = Field(default=None, description="保险产品ID")
    scenario: str = Field(default="premium_by_coverage", description="试算场景，默认按保额试算")
    answers: dict = Field(default_factory=dict, description="按试算模板填写的答案，支持点号字段和一层嵌套对象")


class PremiumBreakdownItem(BaseModel):
    item: str = Field(description="保费明细项编码，例如 main（主险）")
    name: str = Field(description="保费明细项名称")
    premium: str = Field(description="该明细项的保费金额")
    source: dict = Field(description="保费来源")


class PremiumCalculateResponse(BaseModel):
    quote_id: str = Field(description="本次试算记录ID")
    product_id: int = Field(description="保险产品ID")
    plan_code: str = Field(description="本次实际采用的保障计划编码")
    pricing_mode: str = Field(default="mock_adapter", description="试算方式")
    annual_premium: str = Field(description="年缴保费(两位小数)")
    payment_frequency: str = Field(default="annual", description="缴费频率(单位为年)")
    breakdown: list[PremiumBreakdownItem] = Field(description="保费明细列表")
    warnings: list[str] = Field(description="模拟试算的使用提示")
    expires_at: str = Field(description="试算结果过期时间")

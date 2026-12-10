from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, computed_field, field_validator

from app.common.schemas import BaseSchema


# 与数据库允许的状态值保持一致。
PlanStatus = Literal["uninsured", "applying", "insured"]
PlanItemStatus = Literal["uninsured", "insured"]
InsuranceCategory = Literal["medical", "critical_illness", "accident", "life"]


# 请求体模型

class InsurancePlanItemSaveRequest(BaseSchema):
    """保存方案时提交的单个产品项。"""

    product_id: int = Field(gt=0, le=9223372036854775807)
    category: InsuranceCategory | None = Field(
        default=None, description="险种（可选，若传入须与产品表一致）"
    )
    priority: int = Field(default=1, ge=1, le=2147483647)
    recommendation_reason: str | None = None
    annual_premium_budget: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )


class InsurancePlanSaveRequest(BaseSchema):
    """完整保存当前保险方案；预算提示兼容接收，不持久化。"""

    plan_name: str = Field(min_length=1, max_length=120)
    summary: str | None = None
    budget_note: str | None = None
    insured_profile: dict[str, Any] | None = None
    items: list[InsurancePlanItemSaveRequest] = Field(min_length=1)

    @field_validator("items")
    @classmethod
    def validate_items(
        cls, items: list[InsurancePlanItemSaveRequest]
    ) -> list[InsurancePlanItemSaveRequest]:
        product_ids = [item.product_id for item in items]
        if len(product_ids) != len(set(product_ids)):
            raise ValueError("同一个方案中不能重复添加相同产品")

        total = sum(
            (
                item.annual_premium_budget
                for item in items
                if item.annual_premium_budget is not None
            ),
            Decimal("0"),
        )
        if total > Decimal("999999999999.99"):
            raise ValueError("方案年缴预算合计超过允许范围")
        return items

    @field_validator("plan_name", mode="before")
    @classmethod
    def validate_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


# 响应模型

class InsurancePlanProductSummary(BaseSchema):
    """来自产品表的方案产品展示信息。"""

    id: int
    name: str
    category: str
    insurer: str | None = None
    image_url: str | None = None
    description: str | None = None
    min_premium: Decimal | None = None
    max_premium: Decimal | None = None
    target_group: str | None = None
    highlights: list[str] = Field(default_factory=list)

    @field_validator("highlights", mode="before")
    @classmethod
    def normalize_highlights(cls, value: list[str] | None) -> list[str]:
        return value or []


class InsurancePlanItemResponse(BaseSchema):
    """单个方案项及关联产品的响应结构。"""

    id: UUID
    plan_id: UUID = Field(description="所属保险方案")
    product_id: int = Field(description="推荐产品 ID")
    category: str = Field(description="险种")
    product: InsurancePlanProductSummary = Field(description="产品信息")
    priority: int = Field(description="方案内展示顺序")
    recommendation_reason: str | None = Field(default=None, description="推荐该产品的理由")
    annual_premium_budget: Decimal | None = Field(default=None, description="产品年缴预算参考")
    status: PlanItemStatus = Field(description="方案项投保状态")
    created_at: datetime = Field(description="创建时间")
    updated_at: datetime = Field(description="最后更新时间")


class InsurancePlanResponse(BaseSchema):
    """方案详情，包含方案本身和所属方案项。"""

    id: UUID
    user_id: int = Field(description="方案所属用户")
    plan_name: str = Field(description="方案名称")
    version: int = Field(default=1, description="版本号")
    summary: str | None = Field(default=None, description="方案整体说明")
    insured_profile: dict[str, Any] = Field(description="推荐时使用的被保险人画像")
    annual_premium_budget: Decimal | None = Field(default=None, description="组合年缴预算参考")
    status: PlanStatus = Field(description="方案投保状态")
    created_at: datetime = Field(description="创建时间")
    updated_at: datetime = Field(description="最后更新时间")
    # 每个响应使用独立列表；由 Service 查询方案项后填充。
    items: list[InsurancePlanItemResponse] = Field(
        default_factory=list, description="方案中的产品项"
    )

    # 固定合规提示
    @computed_field
    @property
    def budget_note(self) -> str | None:
        if self.annual_premium_budget is None:
            return None
        return f"预算{self.annual_premium_budget}仅作为年缴参考，不代表真实报价。"


class InsurancePlanListResponse(BaseSchema):
    """当前用户保存的保险方案列表。"""

    items: list[InsurancePlanResponse] = Field(
        default_factory=list, description="保险方案列表"
    )

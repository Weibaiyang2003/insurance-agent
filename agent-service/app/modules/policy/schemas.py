from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.common.schemas import BaseSchema


PolicyStatus = Literal["pending", "active", "expired", "terminated", "cancelled"]
PolicyStatusFilter = Literal["all", "pending", "active", "expired", "terminated", "cancelled"]


class PolicyProductSummary(BaseSchema):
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
    def normalize_highlights(cls, value: Any) -> Any:
        return [] if value is None else value


class PolicyResponse(BaseSchema):
    id: UUID
    user_id: int
    product_id: int
    policy_number: str
    application_no: str | None = None
    status: PolicyStatus
    effective_at: datetime
    expires_at: datetime | None = None
    holder_name: str | None = None
    insured_name: str | None = None
    insured_id_no_masked: str | None = None
    insured_phone: str | None = None
    coverage_amount: Decimal | None = None
    premium_amount: Decimal | None = None
    payment_frequency: str | None = None
    beneficiary: dict[str, Any] | None = None
    policy_snapshot: dict[str, Any] | None = None
    coverage_snapshot: dict[str, Any] | None = None
    paid_at: datetime | None = None
    issued_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    product: PolicyProductSummary


class PolicyListResponse(BaseSchema):
    items: list[PolicyResponse] = Field(default_factory=list)

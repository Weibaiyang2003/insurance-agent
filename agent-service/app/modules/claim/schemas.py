from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.common.schemas import BaseSchema


ClaimType = Literal["medical", "accident", "critical_illness", "life"]
ClaimStatus = Literal["submitted", "reviewing", "approved", "rejected", "paid"]


class ClaimPolicySummary(BaseSchema):
    id: UUID
    policy_number: str
    status: str | None = None
    product_id: int | None = None


class ClaimResponse(BaseSchema):
    id: UUID
    user_id: int
    policy_id: UUID | None = None
    product_id: int | None = None
    claim_number: str | None = None
    claim_type: ClaimType
    amount: Decimal | None = None
    description: str | None = None
    status: ClaimStatus
    status_message: str
    policy: ClaimPolicySummary | None = None
    submitted_at: datetime
    updated_at: datetime


class ClaimListResponse(BaseSchema):
    items: list[ClaimResponse] = Field(default_factory=list)


class ClaimGuideStep(BaseSchema):
    title: str
    description: str


class ClaimGuideMaterial(BaseSchema):
    name: str
    required: bool
    remark: str


class ClaimGuideResponse(BaseSchema):
    policy_id: UUID
    product_id: int
    product_name: str
    download_uri: str = "/api/v1/claim-guides/application-form"
    steps: list[ClaimGuideStep]
    materials: list[ClaimGuideMaterial]
    notes: list[str]

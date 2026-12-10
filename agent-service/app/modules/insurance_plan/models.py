from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin, UpdateAtMixin

class InsurancePlan(Base, CreateAtMixin, UpdateAtMixin):
    """用户保存的保险产品组合方案。"""

    __tablename__ = "insurance_plans"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        comment="方案主键",
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="方案所属用户",
    )
    plan_name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        comment="方案名称",
    )
    summary: Mapped[str|None] = mapped_column(
        Text,
        comment="方案整体说明",
    )
    # 每条记录使用独立字典，避免共用同一个可变对象。
    insured_profile: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
        comment="推荐时使用的被保险人画像",
    )
    annual_premium_budget: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2),
        comment="组合年缴预算参考",
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="uninsured",
        server_default="uninsured",
        comment="方案投保状态：uninsured、applying、insured",
    )



class InsurancePlanItem(Base, CreateAtMixin, UpdateAtMixin):
    """方案项：保险组合方案中的某一款产品。"""

    __tablename__ = "insurance_plan_items"

    # 同一个方案中，同一款产品只能出现一次。
    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "product_id",
            name="uk_insurance_plan_items_plan_product",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        comment="方案项主键",
    )

    # 一个方案对应多个方案项。
    # 删除方案时，由数据库级联删除所属方案项。
    plan_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("insurance_plans.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属保险方案",
    )

    product_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="推荐产品",
    )

    # 方案内的展示顺序。
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
        comment="方案内展示顺序",
    )

    recommendation_reason: Mapped[str | None] = mapped_column(Text,comment="推荐该产品的理由",)

    annual_premium_budget: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2),comment="产品年缴预算参考",
    )

    # 方案项状态只有：uninsured、insured。
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="uninsured",
        server_default="uninsured",
        comment="方案项投保状态：uninsured、insured",
    )

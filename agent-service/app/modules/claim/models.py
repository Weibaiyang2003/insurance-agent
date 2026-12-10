from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, UpdateAtMixin


class Claim(Base, UpdateAtMixin):
    """理赔表用 submitted_at 记录提交时间。"""

    __tablename__ = "claims"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="理赔主键"
    )
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    product_id: Mapped[int | None] = mapped_column(BigInteger, comment="关联产品")
    policy_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), comment="关联保单")
    claim_number: Mapped[str | None] = mapped_column(String(60), comment="理赔编号")
    claim_type: Mapped[str] = mapped_column(String(50), comment="理赔类型")
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), comment="理赔金额")
    description: Mapped[str | None] = mapped_column(Text, comment="理赔说明")
    status: Mapped[str] = mapped_column(String(30), default="submitted", server_default="submitted", comment="理赔状态")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), comment="申请提交时间")

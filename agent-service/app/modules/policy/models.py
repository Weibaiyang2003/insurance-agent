from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin, UpdateAtMixin


class Policy(Base, CreateAtMixin, UpdateAtMixin):
    """映射现有的保单表。"""

    __tablename__ = "policies"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="保单主键"
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="所属用户")
    product_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="保险产品")
    policy_number: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, comment="保单号")
    application_no: Mapped[str | None] = mapped_column(String(60), comment="投保单号")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active", comment="保单状态")
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), comment="生效时间")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, comment="到期时间")
    holder_name: Mapped[str | None] = mapped_column(String(80), comment="投保人姓名")
    insured_name: Mapped[str | None] = mapped_column(String(80), comment="被保险人姓名")
    insured_id_no_masked: Mapped[str | None] = mapped_column(String(40), comment="脱敏证件号")
    insured_phone: Mapped[str | None] = mapped_column(String(40), comment="被保险人手机号")
    coverage_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), comment="保额")
    premium_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), comment="保费")
    payment_frequency: Mapped[str | None] = mapped_column(String(30), comment="缴费频率")
    beneficiary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="受益人信息")
    policy_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="保单快照")
    coverage_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="保障快照")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="支付时间")
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="出单时间")

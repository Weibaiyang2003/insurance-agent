from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Numeric, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base,CreateAtMixin,UpdateAtMixin


class ProductPricingSchema(Base, CreateAtMixin):
    """产品保费试算模板"""

    __tablename__ = "product_pricing_schemas"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="试算模板 ID")
    product_id: Mapped[int] = mapped_column(BigInteger, comment="使用这个模板的产品 ID")
    scenario: Mapped[str] = mapped_column(String(80), default="premium_by_coverage", server_default="premium_by_coverage", comment="试算类型，例如按保额试算")
    schema_version: Mapped[str] = mapped_column(String(80), comment="试算模板的版本号")
    schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB, comment="试算需要填写的字段和规则")
    schema_hash: Mapped[str | None] = mapped_column(String(64), comment="用于比对模板内容的校验值")
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft", comment="模板状态，如草稿、启用或停用")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="模板开始使用的时间")


class InsurerApiAdapter(Base,CreateAtMixin,UpdateAtMixin):
    """教学试算适配器配置，并未调用保险公司真实接口。"""

    __tablename__ = "insurer_api_adapters"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="适配器 ID")
    insurer_code: Mapped[str] = mapped_column(String(80), comment="适配器对应的保险公司编码")
    adapter_type: Mapped[str] = mapped_column(String(40), comment="试算方式，模拟计算或调用 HTTP 接口")
    adapter_name: Mapped[str] = mapped_column(String(120), comment="试算适配器的名称")
    base_url: Mapped[str | None] = mapped_column(String(500), comment="保险公司试算接口的基础网址")
    auth_type: Mapped[str] = mapped_column(String(40), default="none", server_default="none", comment="调用保险公司接口时的认证方式")
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"), comment="适配器设置，不含密钥等敏感信息")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", comment="适配器是否启用")
 


class ProductPricingBinding(Base,CreateAtMixin,UpdateAtMixin):
    """产品、模板和适配器之间的生效绑定。"""

    __tablename__ = "product_pricing_bindings"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="试算绑定 ID")
    product_id: Mapped[int] = mapped_column(BigInteger, comment="使用这套试算配置的产品 ID")
    pricing_schema_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), comment="这套配置使用的试算模板 ID")
    adapter_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), comment="这套配置使用的适配器 ID")
    external_product_code: Mapped[str] = mapped_column(String(120), comment="该产品在保险公司的编号")
    api_code: Mapped[str] = mapped_column(String(120), comment="使用的试算接口编号")
    field_mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"), comment="本系统的试算字段对应哪些适配器字段")
    response_mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), comment="适配器返回的字段对应哪些系统字段"
    )
    mock_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), comment="模拟试算用的基础保费和计算系数"
    )
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", comment="这套试算配置是否启用")


class PremiumQuote(Base, CreateAtMixin):
    """记录每次保费试算的输入、所用配置和计算结果。"""

    __tablename__ = "premium_quotes"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, comment="试算记录 ID")
    user_id: Mapped[int | None] = mapped_column(BigInteger, comment="提交试算的用户 ID，匿名时为空")
    product_id: Mapped[int] = mapped_column(BigInteger, comment="本次试算的产品 ID")
    request_params: Mapped[dict[str, Any]] = mapped_column(JSONB, comment="用户提交的试算参数")
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, comment="接口返回的完整试算结果")
    total_premium: Mapped[Decimal] = mapped_column(Numeric(14, 2), comment="本次算出的年缴保费")
    pricing_mode: Mapped[str] = mapped_column(String(30), comment="本次保费的计算方式")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), comment="本次试算结果何时失效")
    pricing_schema_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), comment="本次试算用的模板 ID")
    schema_version: Mapped[str | None] = mapped_column(String(80), comment="本次试算用的模板版本")
    adapter_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), comment="本次试算用的适配器 ID")
    answers: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="整理后用于计算的答案")
    external_request: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="按适配器要求整理的试算参数")
    external_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="适配器给出的试算结果")

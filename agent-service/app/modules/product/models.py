from decimal import Decimal

from sqlalchemy import ARRAY, BigInteger, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin, UpdateAtMixin


# 继承common中定义好的通用类
class Product(Base, CreateAtMixin, UpdateAtMixin):
    """保险产品ORM模型"""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True,comment="产品ID")
    name: Mapped[str] = mapped_column(String(200),comment="产品名称")
    clause_name: Mapped[str] = mapped_column(String(300),comment="主条款文件名")
    category: Mapped[str] = mapped_column(String(50),comment="产品分类")
    insurer: Mapped[str] = mapped_column(String(120),comment="保险公司")
    image_url: Mapped[str | None] = mapped_column(Text,comment="产品图片地址")
    description: Mapped[str | None] = mapped_column(Text,comment="产品介绍")
    min_premium: Mapped[Decimal | None] = mapped_column(Numeric(14, 2),comment="最低年缴保费参考")
    max_premium: Mapped[Decimal | None] = mapped_column(Numeric(14, 2),comment="最高年缴保费参考")
    target_group: Mapped[str | None] = mapped_column(String(300),comment="适用人群")
    highlights: Mapped[list[str] | None] = mapped_column(ARRAY(Text),comment="产品亮点")
    status: Mapped[str] = mapped_column(
        String(30),
        default="active",
        server_default="active",
        comment="产品状态"
    )
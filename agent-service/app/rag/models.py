from uuid import UUID

from sqlalchemy import ARRAY, BigInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin


class ParentChunk(Base, CreateAtMixin):
    """父知识块"""

    __tablename__ = "parent_chunks"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        comment="父块id"
    )
    product_id: Mapped[int] = mapped_column(BigInteger,comment="产品id")
    clause_name: Mapped[str] = mapped_column(String(300),comment="产品条款名")
    section_path: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        default=list,
        comment="章节路径，用户前端的追溯"
    )
    content: Mapped[str] = mapped_column(Text,comment="父块的知识内容")
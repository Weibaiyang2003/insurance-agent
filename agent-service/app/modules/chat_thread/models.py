from uuid import UUID, uuid4

from sqlalchemy import BigInteger, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import Base, CreateAtMixin, UpdateAtMixin


class ChatThread(Base, CreateAtMixin, UpdateAtMixin):
    """客服会话ORM模型"""

    __tablename__ = "chat_threads"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,  # 返回的是一个UUID对象
        nullable=False,
        comment="会话的唯一的id"
    )
    user_id: Mapped[int] = mapped_column(BigInteger,nullable=False,comment="用户id")
    title: Mapped[str] = mapped_column(
        String(200),
        default="新会话",
        server_default="新会话",
        comment="会话列表展示标题"
    )
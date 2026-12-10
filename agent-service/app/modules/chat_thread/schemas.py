from datetime import datetime
from uuid import UUID

from pydantic import Field, field_validator, BaseModel
from typing import Any

class ChatThreadCreate(BaseModel):
    """创建会话请求"""

    title: str = Field(default="新会话", min_length=1, max_length=200)

    # 在默认效验前先进行某个字段的处理
    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        return value.strip()

class ChatThreadResponse(BaseModel):
    """会话响应"""

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime

from typing import Literal


class ChatMessageResponse(BaseModel):
    """历史消息"""

    role: Literal["user", "assistant"]
    content: str
    # 保存条款来源(标题---内容)和候选产品(产品id and name)。
    # 每条消息都会获得自己的空字典。
    additional_info: dict[str, list[dict]] = Field(default_factory=dict)


class ChatHistoryResponse(BaseModel):
    """会话历史响应"""

    thread_id: UUID
    messages: list[ChatMessageResponse]
    # 当前会话的待审批方案
    interrupt: dict[str,Any]|None = None
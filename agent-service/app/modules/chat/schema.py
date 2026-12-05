from uuid import UUID

from pydantic import Field, BaseModel

class ChatRequest(BaseModel):
    """基础对话请求模型"""

    thread_id: UUID=Field(description="业务会话id")
    message: str = Field(min_length=1)
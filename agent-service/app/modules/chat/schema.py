from uuid import UUID
from typing import Literal
from pydantic import Field, BaseModel,field_validator,model_validator

class PlanDecision(BaseModel):
    """ 用户对保险方案的审批决定 """
    action :Literal['approve','reject']

    reject_reason:str|None = Field(default=None,max_length=500)

class ChatRequest(BaseModel):
    """基础对话请求模型"""

    thread_id: UUID=Field(description="业务会话id")
    message: str|None = Field(default=None,min_length=1)
    decision:PlanDecision|None = None

    # 在效验字段之前去掉首尾的空格
    @field_validator("message", mode="before")
    @classmethod
    def normalize_message(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


     # 字段转换完成后，检查普通消息和审批决定是否互斥。
    @model_validator(mode="after")
    def validate_input(self):
        if (self.message is None) == (self.decision is None):
            raise ValueError("message 与 decision 必须且只能传入其中一个")

        return self




from typing import Literal,TypedDict,Annotated

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from app.modules.insurance_plan.schemas import InsurancePlanItemSaveRequest

# 路由意图常量
Intent = Literal[
    "chitchat",
    "recommendation_plan",
    "claim",
    "human_handoff",
    "fallback",
]


class RouteResult(BaseModel):
    """意图识别结果"""
    reason: str = Field(description="20字以内简短说明判断该意图的理由")
    intent: Intent = Field(description="本轮消息应该进入的工作流")

class InsuranceAgentState(TypedDict):
    """保险顾问主Graph状态"""

    previous_workflow: Intent
    active_workflow: Intent
    messages:Annotated[list[BaseMessage],add_messages]
    # add_messages:相同id的消息更新，新id的消息进行追加

class SavePlanItemInput(InsurancePlanItemSaveRequest):
    """顾问提交的方案产品项，product_id 必须来自真实候选产品查询结果。"""


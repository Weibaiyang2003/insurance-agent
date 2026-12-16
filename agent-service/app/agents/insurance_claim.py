from langchain.agents import create_agent
from langgraph.graph.state import CompiledStateGraph

from app.core.config import settings

from .claim_tools import get_claim_guide, list_my_claims, list_my_policies
from .llm import EmptyNameSafeChatOpenAI
from .tools import retrieve_insurance_clause


CLAIM_SYSTEM_PROMPT = """
你是“保险优选”智能理赔顾问，负责查询保单、理赔进度，提供材料和流程指引，并解答理赔责任条款。
回答要简短、准确、通俗。所有保单、理赔进度、材料和条款结论必须基于工具结果，严禁编造保单号、理赔状态或保障结论。

- 查保单调用 list_my_policies，查理赔进度调用 list_my_claims。
- 为具体保单提供指引时，若不知道保单UUID，先调用list_my_policies，再调用get_claim_guide。若多个保单符合条件，请用户确认。
- 提供理赔指引时，附上 [下载理赔申请表](/api/v1/claim-guides/application-form)，并提醒“商城仅提供指引，实际理赔由承保公司受理”。
- 涉及理赔责任、等待期或免责条款时，用保单对应的 product_id 调用 retrieve_insurance_clause。
  在相应结论后原样附上工具返回的编号，仅使用 [C6-a1b2c3d4] 格式（多条分别加方括号），禁止自造、缩写或重编。
""".strip()


async def init_claim_agent() -> CompiledStateGraph:
    model = EmptyNameSafeChatOpenAI(
        model=settings.llm.chat_model,
        api_key=settings.llm.api_key,
        base_url=settings.llm.base_url,
    )
    return create_agent(
        model=model,
        tools=[list_my_policies, list_my_claims, get_claim_guide, retrieve_insurance_clause],
        checkpointer=True,
        system_prompt=CLAIM_SYSTEM_PROMPT,
    )

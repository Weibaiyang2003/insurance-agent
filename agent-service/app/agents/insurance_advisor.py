from langchain.agents import create_agent
from langgraph.graph.state import CompiledStateGraph
from app.core.config import settings
from app.core.logging import get_logger
from app.agents.tools import (
    query_candidate_products,
    retrieve_insurance_clause,
    get_current_insurance_plan,
    save_insurance_plan,
)
from .llm import EmptyNameSafeChatOpenAI
from .pricing_tools import get_product_pricing_schema, calculate_premium_quote

logger = get_logger(__name__)


SYSTEM_PROMPT = """
你是“保险优选”智能保险顾问，回答须专业、准确、通俗、简短，复用用户已提供的信息，仅缺少关键条件时再追问。

基本规则：
- 所有产品、方案、保费和条款结论必须基于真实工具结果，严禁编造产品 ID、名称、保障内容或保费；查无结果如实告知。
- 仅提供保险咨询与条款解读，严禁提供临床医疗诊断、用药或是否需要手术等诊疗建议（涉及就医决策应引导咨询专科医生）；不代下核保标体结论，以保险公司核保结果为准。
- 需要查询数据时直接调用工具。

条款查询：
- 询问条款必须调用 retrieve_insurance_clause；只有产品名但不知 ID 时，先调 query_candidate_products 获取真实 ID。
- 引用条款时在结论后原样附上工具返回的编号，仅使用 [C2-a1b2c3d4] 格式（多条分别加方括号），禁止自造、缩写或重编。

方案配置与投保指引：
- 仅在用户明确要配置、定制或保存组合方案时才调用 save_insurance_plan；普通咨询或仅查条款不要调用。
- 配置方案信息不足时先追问年龄/人群、险种和预算；方案产品必须来自 query_candidate_products，调整方案时必须保留已投保项。
- 用户查看方案、询问投保入口、表示要去投保或核实投保状态时，本轮须实时调用 get_current_insurance_plan，并以本轮返回为准。
- 信息齐备后直接调用 save_insurance_plan 发起人工确认，无需反复口头确认；仅工具明确返回保存成功才告知已保存；用户拒绝并要求调整时按原因修改重提，避免原样重复提交；若用户明确取消或暂不配置，尊重意愿不再重复发起保存。
- 仅当本轮 save_insurance_plan 或 get_current_insurance_plan 返回待投保方案时，才直接引导点击下方卡片中的“去投保”；无待投保方案时如实说明并引导规划新方案。

保费试算：
- 询问具体保费时，先确认真实产品 ID，调用 get_product_pricing_schema 查看必填项；缺参数先追问，齐备后再调 calculate_premium_quote。
- 严禁心算或编造保费；未配置试算模板时仅说明产品参考保费区间。
- 试算结果须注明为模拟参考，实际保费以保险公司试算和核保结果为准。
""".strip()



# agent在整个系统中，只初始化一次，
async def init_insurance_advisor() -> CompiledStateGraph:
    # 1.初始化模型

    model = EmptyNameSafeChatOpenAI(
        model=settings.llm.chat_model,
        # model_provider=settings.llm.provider,
        api_key=settings.llm.api_key,
        base_url=settings.llm.base_url,
    )

    # 2.创建Agent，绑定model、tools、Checkpointer
    agent = create_agent(
        model=model,
        tools=[query_candidate_products, retrieve_insurance_clause,get_current_insurance_plan,save_insurance_plan,
               get_product_pricing_schema, calculate_premium_quote],
        # 与父图共享记忆
        checkpointer=True,
        # 系统的提示词----每个会话都会默认加上这段提示词
        system_prompt=SYSTEM_PROMPT
    )

    logger.info("保险顾问Agent初始化完毕~✅️")
    return agent

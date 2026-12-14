from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph

from app.core.config import settings
from app.core.logging import get_logger
from .schemas import InsuranceAgentState

logger = get_logger(__name__)

SYSTEM_MESSAGE = """
你是《保险优选》商城的智能客服，负责处理与保险业务无关的普通聊天。

要求：
1. 回复友好、自然、有亲和力。
2. 不假装有个人经历、情感、实时信息或外部能力。
3. 不回答医疗、法律、投资、政治等高风险专业建议。
4. 每次回复都自然引导用户回到保险产品、投保或理赔业务。
5. 超出能力范围时，如实说明无法提供。
""".strip()


# 1.定义闲聊子图的State---须继承父图
class ChitchatState(InsuranceAgentState):
    chitchat_count: int=0     # 统计闲聊次数

# 2.定义Workflow

MAX_COUNT = 3   # 最大闲聊轮次

class ChitChatWorkflow:

    def __init__(self):
        self.model = init_chat_model(
            settings.llm.chat_model,
            model_provider=settings.llm.provider,
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
            extra_body={"enable_thinking": False}
        )


    async def chitchat(self, state: ChitchatState):

        # 取出State中的闲聊次数
        count = state.get("chitchat_count", 0) + 1

        # 取出上一轮次的工作流，如果上一轮次不是闲聊，则重置count
        if state.get("previous_workflow") != 'chitchat':
            count = 1    #因为当前即将进入闲聊---所以重置为1

        # 判断count是否超出了闲聊的最大轮次
        if count > MAX_COUNT:
            logger.info("闲聊次数超过最大值，直接返回固定结果。")
            return {"messages": [AIMessage("我主要协助处理保险产品、投保和理赔咨询，请告诉我想办理或了解的事项。")]}

        logger.info(f"当前闲聊次：{count}")
        # 没超过闲聊最大轮次，可以正常对话
        response = await self.model.ainvoke([SystemMessage(SYSTEM_MESSAGE)] + state['messages'])

        # 返回结果，更新Message、更新count
        return {
            "messages": [response],
            "chitchat_count": count 
        }

    def build_chitchat_graph(self):

        # 创建Builder
        builder = StateGraph(ChitchatState)

        # 添加节点
        builder.add_node("chitchat", self.chitchat)

        # 添加边
        builder.add_edge(START,'chitchat')
        builder.add_edge('chitchat',END)

        # 编译
        # 父子不想共享记忆就可以自定义子记忆
        return builder.compile(checkpointer=True)

def init_chitchat_agent():
    chitchat = ChitChatWorkflow()
    return chitchat.build_chitchat_graph()

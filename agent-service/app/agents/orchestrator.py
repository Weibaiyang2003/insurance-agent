# from langchain_core.messages import AIMessage, BaseMessage
# from langgraph.constants import START, END
# from langgraph.graph import StateGraph
# from langgraph.types import Command

# from .schemas import InsuranceAgentState, Intent
# from .intent_router import router
# from .chitchat import init_chitchat_agent
# from .insurance_advisor import init_insurance_advisor

# # 1.定义节点

# # 1.1.意图识别节点
# def route_node(state: InsuranceAgentState) -> Command[Intent]:
#     # 获取上一轮的路由结果
#     previous_workflow = state.get("active_workflow", "")
#     # 获取用户本轮的提问问题
#     messages = state['messages']
#     # 准备上下文
#     previous_ai_message = find_previous_ai_message(messages)
#     context = f"上一轮工作流：{previous_workflow} \n 上一轮AI回复的信息：{previous_ai_message}"

#     # 调用路由工具，完成意图识别
#     result = router.route(messages[-1].text, context)

#     if isinstance(result, str):
#         # 当前识别出的是寒暄，直接返回固定回复结果
#         return Command(
#             update={
#                 "active_workflow": "chitchat",
#                 "previous_workflow": previous_workflow,
#                 "messages": [AIMessage(content=result)]
#             },
#             goto=END
#         )

#     return Command(
#         update={
#             "active_workflow": result.intent,
#             "previous_workflow": previous_workflow
#         },
#         goto=result.intent
#     )

# def find_previous_ai_message(messages: list[BaseMessage]) -> str:
#     """查找本轮用户消息之前最近一条可展示的AI回复"""

#     for message in reversed(messages[:-1]):
#         # 跳过非AIMessage
#         if not isinstance(message, AIMessage):
#             continue
#         # 跳过工具消息
#         if message.tool_calls:
#             continue
#         # 如果是正常AIMessage，直接返回
#         if message.text:
#             return message.text
#     # 如果是空消息
#     return ""

# # 1.2.保险方案推荐咨询节点
# # def recommendation_node(state: InsuranceAgentState):
# #     return {"messages": [AIMessage("保险方案推荐功能尚未完成~")]}

# # 1.3.理赔咨询节点
# def claim_node(state: InsuranceAgentState):
#     return {"messages": [AIMessage("理赔咨询功能尚未完成~")]}

# # 1.4.闲聊节点
# # def chitchat_node(state: InsuranceAgentState):
# #     return {"messages": [AIMessage("哈哈，欢迎你来到安心保商城，今天聊点啥~")]}

# # 1.5.人工
# def human_handoff_node(state: InsuranceAgentState):
#     return {"messages": [AIMessage("你的请求已转人工，请耐心等待~~")]}

# # 1.6.fallback
# def fallback_node(state: InsuranceAgentState):
#     return {"messages": [AIMessage("无法识别您的意图，请再说一遍~~")]}

# # 2.创建Graph，用Edge连接Node
# async def init_insurance_agent(checkpointer):
#     # 建造器
#     builder = StateGraph(InsuranceAgentState)

#     # 添加节点
#     builder.add_node("route", route_node)
#     builder.add_node("recommendation_plan",await init_insurance_advisor())
#     builder.add_node("chitchat", init_chitchat_agent())
#     builder.add_node("claim", claim_node)
#     builder.add_node("human_handoff", human_handoff_node)
#     builder.add_node("fallback", fallback_node)

#     # 添加Edge，连Node
#     builder.add_edge(START, "route")
#     builder.add_edge("recommendation_plan", END)
#     builder.add_edge("claim", END)
#     builder.add_edge("human_handoff", END)
#     builder.add_edge("fallback", END)
#     builder.add_edge("chitchat", END)

#     # 编译Graph
#     return builder.compile(checkpointer=checkpointer)

from .schemas import InsuranceAgentState
from langchain_core.messages import AIMessage,HumanMessage
from langgraph.graph import StateGraph,START,END
from langgraph.types import Command
from .intent_router import router
from langchain_core.messages import BaseMessage
from .chitchat import init_chitchat_agent
from .insurance_advisor import init_insurance_advisor
from app.core.logging import get_logger
from app.agents.tools import query_candidate_products, retrieve_insurance_clause

logger = get_logger(__name__)

def find_lastest_message(messages:list[BaseMessage])->list[dict]|str:
    lastest_messages = []
    cnt = 0
    for message in reversed(messages[:-1]):
        if isinstance(message,HumanMessage):
            lastest_messages.append({
                'role':'user',
                'message':message.text
            })
            cnt+=1
        if hasattr(message,'tool_calls') and message.tool_calls:
            continue
        if isinstance(message,AIMessage):
            lastest_messages.append({
                'role':'assistant',
                'message':message.text
            })
            cnt+=1
        if cnt>=2:
            return lastest_messages[::-1]
    return ""

def extract_recent_message(
        messages:list[BaseMessage],
        limit:int=2,
        max_chars:int=300
)->list[dict[str,str]]:
    """ 提取本轮用户消息之前，最近的limit条有效对话（时间：old->new） """
    if limit<=0 or len(messages)<=1:
        return []
    recent_messages = []
    for message in reversed(messages[:-1]):
        # 列表中最后一条消息是本轮用户刚刚发出的消息
        if isinstance(message,HumanMessage):
            role = 'user'
        elif isinstance(message,AIMessage):
            if hasattr(message,'tool_calls') and message.tool_calls:
                continue
            role = 'assistant'
        else:
            continue
        text = (message.text or "").strip()
        if not text:
            continue
        # 进行一个文本的阶段--节省token
        if len(text)>max_chars:
            text = text[:max_chars]+"..."
        recent_messages.append({'role':role,"content":text})
        if len(recent_messages)>=limit:
            break
    # 消息按照时间顺序来
    recent_messages.reverse()
    return recent_messages

# 1. 定义节点

# 1.1 意图识别节点
def route_node(state:InsuranceAgentState):
    # 获取上一轮的路由结果
    previous_workflow = state.get('active_workflow') or "无"

    # 计算生成本轮的路由结果
    messages = state['messages']
    # 1.准备query
    query = messages[-1].text
    # 2. 准备context
    # 找到最近对话的消息---默认一轮
    recent_messages = extract_recent_message(messages)
    if not recent_messages:
        recent_messages = '无'
    context = f"上一轮的工作流（工作意图）：{previous_workflow}\n 最近历史对话的消息：{recent_messages}"
    
    # 路由结果
    result  = router.route(query,context)
    if isinstance(result,str):
        # 这表示出现的是寒暄意图
        return Command(
            update={
                "previous_workflow":previous_workflow,
                "active_workflow":'chitchat',
                "messages":[AIMessage(content=result)]
            },
            goto=END
        )

    return Command(
        update={
            "previous_workflow":previous_workflow,
            "active_workflow":result.intent
        }, 
        goto=result.intent
    )
            

# # 1.2 保险方案推荐的节点
# def recommendation_node(state:InsuranceAgentState):
#     return {'messages':[AIMessage("保险方案推荐功能尚未完成")]}

# 1.3 理赔咨询节点
def claim_node(state:InsuranceAgentState):
    return {'messages':[AIMessage("理赔在线办理功能正在升级中....,请稍候再试")]}


# # 1.4 闲聊节点
# def chitchat_node(state:InsuranceAgentState):
#     return {'messages':[AIMessage("哈哈哈哈，欢迎来到安心保智能商城，很高兴为您服务")]}

# 1.5 人工节点
def human_handoff_node(state:InsuranceAgentState):
    return {'messages':[AIMessage("人工服务忙碌中.......")]}
# 1.6 fallback
def fallback_node(state:InsuranceAgentState):
    return {'messages':[AIMessage("抱歉，我暂时没有完全理解您的需求。您可以告诉我您想要咨询的保险产品、保险条款、理赔流程，或直接说‘转人工’ 联系人工客服。")]}

# 2. 创建Graph,用边来连接节点
# 在整个应用启动时创建
async def init_insurance_agent(checkpointer):
    # 构造器
    builder = StateGraph(InsuranceAgentState)
    # 添加节点
    builder.add_node('router',route_node)
    builder.add_node('chitchat',init_chitchat_agent())
    builder.add_node('recommendation_plan',await init_insurance_advisor())
    builder.add_node('claim',claim_node)
    builder.add_node('human_handoff',human_handoff_node)
    builder.add_node('fallback',fallback_node)
    # 添加边
    builder.add_edge(START,'router')
    builder.add_edge('chitchat',END)
    builder.add_edge('recommendation_plan',END)
    builder.add_edge('claim',END)
    builder.add_edge('human_handoff',END)
    builder.add_edge('fallback',END)
    # 编译graph
    return builder.compile(checkpointer=checkpointer)







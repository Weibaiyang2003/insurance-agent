from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.graph.state import CompiledStateGraph
from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessageChunk
from app.core.config import settings
from app.core.logging import get_logger
from app.agents.tools import query_candidate_products, retrieve_insurance_clause

logger = get_logger(__name__)

SYSTEM_PROMPT = """
你是“安心保”的智能保险顾问。
你需要使用专业、准确、容易理解的语言回答用户的保险问题。
当信息不足时，应先向用户追问，不要编造保险产品或保障内容。
当用户询问保险条款问题时，必须调用工具查询条款，然后根据条款回答，不能自己编造，如果没有相关条款内容，须如实告诉用户。
回答要简短、精确，不要长篇大论。
根据条款回答时，在对应结论后原样保留工具提供的 [来源编号]。
例如：工具返回 [C2-a1b2c3d4]，引用时原样使用 [C2-a1b2c3d4]。
示例仅说明格式，只能引用工具实际返回的编号，不得自行生成、缩写或重新编号。
"""

class EmptyNameSafeChatOpenAI(ChatOpenAI):
        async def _astream(self, *args, **kwargs):
            async for chunk in super()._astream(*args, **kwargs):

                if isinstance(chunk.message, AIMessageChunk):
                    for call in chunk.message.tool_call_chunks:
                        # 空字符串表示这一片没有提供新的工具名称。
                        # 转为 None，避免覆盖前面收到的正确名称。
                        if call.get("name") == "":
                            call["name"] = None

                yield chunk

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
        tools=[query_candidate_products, retrieve_insurance_clause],
        # 与父图共享记忆
        checkpointer=True,
        # 系统的提示词----每个会话都会默认加上这段提示词
        system_prompt=SYSTEM_PROMPT
    )

    logger.info("保险顾问Agent初始化完毕~✅️")
    return agent

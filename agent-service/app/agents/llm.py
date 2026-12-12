from langchain_core.messages import AIMessageChunk
from langchain_openai import ChatOpenAI


class EmptyNameSafeChatOpenAI(ChatOpenAI):
    """兼容工具参数片段用空字符串表示没有工具名的模型接口。"""

    async def _astream(self, *args, **kwargs):
        async for chunk in super()._astream(*args, **kwargs):
            if isinstance(chunk.message, AIMessageChunk):
                for call in chunk.message.tool_call_chunks:
                    # 保留前序片段的工具名，空字符串不提供新的名称。
                    if call.get("name") == "":
                        call["name"] = None
            yield chunk

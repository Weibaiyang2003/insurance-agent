import re

from langchain_core.messages import BaseMessage, ToolMessage


def add_clause_sources_to_index(
    messages: list[BaseMessage],
    source_index: dict[str, dict],
) -> None:
    """把成功工具结果中的条款来源加入索引。"""

    for message in messages:
        if not isinstance(message, ToolMessage):
            continue

        if message.status != "success" or not isinstance(message.artifact, dict):
            continue

        for source in message.artifact.get("clause_sources") or []:
            if not isinstance(source, dict):
                continue

            source_id = source.get("source_id")
            if source_id:
                source_index[str(source_id)] = source


def find_referenced_clause_sources(
    answer_text: str,
    source_index: dict[str, dict],
) -> list[dict]:
    """只返回回答实际引用、且存在于工具结果中的来源。"""

    # 提取方括号中的完整编号，并按首次出现顺序去重。
    cited_ids = dict.fromkeys(
        re.findall(r"\[([^\[\]\s]+)\]", answer_text)
    )

    return [
        source_index[source_id]
        for source_id in cited_ids
        if source_id in source_index
    ]
from typing import Any


def _read_field(value: Any, name: str, default: Any = None) -> Any:
    """兼容字典和对象属性两种读取方式。"""

    if isinstance(value, dict):
        return value.get(name, default)

    return getattr(value, name, default)


def extract_pending_interrupt(state_snapshot: Any,) -> dict[str, Any] | None:
    """从主图或子图状态中提取第一个待处理的中断数据。"""

    visited = set()

    def find(node: Any) -> dict[str, Any] | None:
        if not node or id(node) in visited:
            return None

        # 同一个状态对象可能被多处引用，避免重复遍历。
        visited.add(id(node))

        # StateSnapshot 和 PregelTask 都可能直接携带 interrupts。
        for pending in _read_field(node, "interrupts", ()) or ():
            value = _read_field(pending, "value", pending)

            if isinstance(value, dict):
                return value

        # 检查主图或子图中的任务。
        for task in _read_field(node, "tasks", ()) or ():
            value = find(task)

            if value:
                return value

        # 子图的状态保存在 task.state 中，继续向下查找。
        return find(_read_field(node, "state"))

    return find(state_snapshot)

def iter_state_message_lists(state_snapshot:Any):
    """ 遍历主图以及子图状态中的消息列表 """

    stack = [state_snapshot]
    # 避免重复
    visited = set()

    while stack:
        node = stack.pop()
        if not node or id(node) in visited:
            continue
        visited.add(id(node))

        values = _read_field(node,'values',{})
        if isinstance(values,dict):
            message = values.get('messages')
            if isinstance(message,list):
                yield message
        
        # 子图状态可能嵌套在任务的state中，任务依次加入到栈中
        stack.extend(_read_field(node,'tasks',()) or ())

        child_state = _read_field(node,'state')
        if child_state:
            stack.append(child_state)
"""
审批暂停时，候选产品的工具消息可能还只保存在顾问子图里。 
只检查 snapshot.values["messages"]，会漏掉这些已经展示过的卡片。
这个函数每次 yield 一份消息列表，交给现有收集函数处理。
"""
# 保险 Agent 开发问题复盘

- 日期：2026-12-04
- 最近补充：2026-12-07（工具调用与 v3 流式兼容）。
- 范围：意图路由、父子图消息状态、上下文提取、SSE 输出、流式工具调用。
- 状态说明：本文中的“已修改”表示整理时源码已经包含修改；真实模型和 HTTP 接口的完整多轮回归仍需验证。

## 一、问题复盘

### 1. SSE 报错：HumanMessage 没有 get 方法

**问题现象**

聊天过程中出现 ASGI 异常：

```text
AttributeError: 'HumanMessage' object has no attribute 'get'
```

错误发生在 `service.py` 对事件数据调用 `data.get("delta")` 的位置。

**产生原因**

事件中的 `data` 并不固定是字典，可能是完整的 `AIMessage`、`HumanMessage`，也可能是字典形式的文本增量。原代码只判断了 `AIMessage`，随后把其他类型全部当作字典处理。

**解决办法**

先判断类型，处理完整 AI 回复和字典增量，跳过其他消息：

```python
if isinstance(data, AIMessage):
    if data.text:
        yield ServerSentEvent(data=data.text, event="message")

elif isinstance(data, dict):
    delta = data.get("delta")
    if isinstance(delta, dict) and delta.get("text"):
        yield ServerSentEvent(data=delta["text"], event="message")
```

**当前状态**

- 类型判断已修改。
- 已用本地输入和假模型复现原异常，并验证类型分支。
- 真实接口仍需验证正常完成、异常和中断等场景。

相关文件：[service.py](../agent-service/app/modules/chat/service.py)。

### 2. 上下文只有用户消息，没有 AI 回复

**问题现象**

页面出现过 AI 回复，但下一轮路由读取的主图历史中只有 `HumanMessage`。

**产生原因**

本次排查发现，子图状态和主图的待合并写入中已经有 AI 消息，但 SSE 解析异常中断了执行，主图尚未完成对应的状态合并和保存。

```text
chitchat 生成回复
    ↓
子图状态和待合并写入中出现 AIMessage
    ↓
service.py 解析事件时报错
    ↓
本次事件消费和图执行中断
    ↓
下一轮读取到的主图历史仍不完整
```

**为什么会回到 service.py**

`service.py` 从请求开始就在外层调用图，并通过 `async for event in stream` 消费图产生的事件。图生成消息事件后，外层循环接收它，再包装成 SSE 发给前端。

```text
前端请求
    → HTTP router.py
    → ChatService.chat_stream()
    → LangGraph 事件流
    → 意图路由和业务子图

图产生事件
    → service.py 处理事件
    → HTTP router.py 转交 FastAPI
    → 前端接收 SSE
```

**解决办法**

修复事件解析，让事件流正常消费到结束；验证时同时检查前端输出和主图最终状态。

需要区分三个时刻：模型生成回复、前端收到文字、主图完成保存。前端已经显示文字，不能单独证明主图状态已经完整保存。

**当前状态**

已通过会话状态检查和本地假模型复现确认本次中断机制；依赖 SSE 修复后的真实多轮回归验证闭环。

### 3. 父子图消息重复累加

**问题现象**

同一条用户消息、同一段问答在历史中出现多次。

**产生原因**

原来的 reducer 直接拼接列表：

```python
def add(old, new):
    return old + new
```

子图返回包含历史的消息列表时，父图会把这些历史再次追加。

```text
父图已有：[u1, a1, u2]
子图返回：[u1, a1, u2, a2]

直接拼接：[u1, a1, u2, u1, a1, u2, a2]
按 ID 合并：[u1, a1, u2, a2]
```

**解决办法**

使用 `add_messages` 合并消息：

```python
from typing import Annotated, TypedDict
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class InsuranceAgentState(TypedDict):
    previous_workflow: Intent
    active_workflow: Intent
    messages: Annotated[list[BaseMessage], add_messages]
```

其中 `Intent` 沿用项目已有定义。同一 ID 的消息更新，新 ID 的消息追加；同一条历史消息在父子图间传递时应保留原 ID。

`TypedDict + add_messages` 与继承 `MessagesState` 的消息合并行为一致，继续保留现有状态结构即可。

**业务影响**

重复历史会增加输入 token、占用上下文空间，通常也会增加费用和延迟。修改同一条 AI 回复时，直接拼接还会让旧版本和新版本同时进入上下文。

`add_messages` 按 ID 合并，不按文字内容去重，也不负责阻止工具重复执行。

**当前状态**

已改为 `add_messages`，本地合并示例已验证。实际父子图连续多轮运行仍需回归。

相关文件：[schemas.py](../agent-service/app/agents/schemas.py)。


### 4. 理由判断为闲聊，标签却返回 fallback

**问题现象**

模型的 `reason` 明确表示用户在进行情感倾诉、属于普通聊天，但 `intent` 却返回 `fallback`。

**产生原因**

模型生成了语义上矛盾的分类结果。结构化输出检查字段和类型是否合法，不会自动检查 `intent` 与 `reason` 的业务含义是否一致。

图最终执行：

```python
goto=result.intent
```

因此仍然进入 `fallback` 节点。

早期路由上下文只提供上一条 AI 回复，缺少上一条用户提问，也增加了“怎么办”等省略追问的判断难度。

**解决办法**

传入按时间排序的用户和 AI 历史，并明确分类边界：

- 可以理解的普通聊天、心情表达和日常情感倾诉属于 `chitchat`。
- 没有保险诉求，不能单独作为选择 `fallback` 的理由。
- 对省略式追问，结合历史还原含义后再分类。
- 结合上下文仍无法理解、无法归入其他类别时，才选择 `fallback`。
- 输出的 `intent` 必须与 `reason` 一致。

需要区分模型主动选择的 fallback 和技术异常兜底。当前代码进入异常分支时，理由固定为“意图识别出现异常”；本次长篇情感分析理由来自模型输出。

**当前状态**

提示词已增加“标签与理由一致”和“结合上下文仍无法理解时才 fallback”两条基本约束；情感倾诉、连续追问和话题切换的示例及真实模型回归仍需补充。

相关文件：[intent_router.py](../agent-service/app/agents/intent_router.py)。

### 5. 工具调用与 v3 流式兼容：工具名称被空字符串覆盖

**问题现象**

模型直接调用和直接使用 `astream()` 合并片段时，工具名称正常；进入 Agent 的 `astream_events(version="v3")` 后，工具名称变成空字符串，连续出现：

```text
Error:  is not a valid tool, try one of [retrieve_insurance_clause].
GraphRecursionError: Recursion limit of 6 reached without hitting a stop condition.
```

**产生原因**

流式工具调用的第一片携带正确名称，后续片段只补充参数，名称字段为 `""`：

```python
# 第一片
{"name": "retrieve_insurance_clause", "args": ""}

# 后续参数片段示意
{"name": "", "args": '{"product_id": 2, "query": "等待期条款"}'}
```

排查时的环境为 `langchain 1.3.14`、`langchain-core 1.5.3`、`langchain-openai 1.4.2`、`langgraph 1.2.10`。直接 `astream()` 使用消息片段相加保留名称；Agent 的 v3 路径经过 `langchain-core` 的 `_compat_bridge.py`，其中工具片段合并使用：

```python
if delta.get("name") is not None:
    state["name"] = delta["name"]
```

空字符串满足 `is not None`，会覆盖第一片的正确名称。随后形成“空工具名 → 工具校验失败 → 模型重试 → 再次失败”的循环，最终耗尽图执行步数。`GraphRecursionError` 是重复失败的结果，提高递归上限会延长重试。

根因位于当前流式片段与 v3 消息转换、合并路径之间的兼容环节。模型 API 返回 OpenAI 兼容片段，LangChain/LangGraph 在框架内部处理 v3 事件。

**解决办法**

保留 v3 和模型流式输出，在 `EmptyNameSafeChatOpenAI._astream()` 中、`yield chunk` 之前，将空名称转换为 `None`，让合并逻辑保留已有名称：

```python
if isinstance(chunk.message, AIMessageChunk):
    for call in chunk.message.tool_call_chunks:
        if call.get("name") == "":
            call["name"] = None
```

该处理保留工具的实际名称、参数、ID 和索引，只规范化本片未提供名称的情况。模型初始化使用兼容类后，需要重新创建 Agent。适配范围是当前 `ChatOpenAI` 异步流式链路，依赖升级后应重新验证。

**当前状态**

- `insurance_advisor.py` 已包含兼容类并用于模型初始化。
- 通过非流式、直接流式和 Agent v3 的对照定位问题；离线回放复现了空名称覆盖和递归异常。
- 离线验证兼容处理后工具名称保留、工具执行完成，v3 可以产生多个独立文本增量。
- 真实模型、真实工具和前端 SSE 的完整链路仍待回归验收。

相关文件：[insurance_advisor.py](../agent-service/app/agents/insurance_advisor.py)、[工具调用诊断 Notebook](../pytest/04.test_function.ipynb)。

## 二、后续迭代计划

| 优先级 | 具体工作 | 验收标准 |
| --- | --- | --- |
| P0 | 统一上下文提取函数的返回类型、空值和顺序 | 首轮返回 `[]`；一条历史不会丢；正常问答按用户→AI排列 |
| P0 | 补充异常日志 | 模型选择 fallback 与调用异常可以区分；异常保留堆栈、会话 ID 和执行阶段 |
| P1 | 建立 v3 流式工具调用回归用例 | 覆盖第一片有名称、后续片段名称为空的情况；工具调用完成后继续返回流式文本 |
| P1 | 建立多轮路由回归用例 | 覆盖天气→情绪→“怎么办”、聊天→保险咨询、理赔咨询、明确要求人工 |
| P1 | 验证前端输出与主图存储一致 | 正常结束后页面回复与主图历史一致；下一轮能读取上一轮回复，历史不重复 |
| P2 | 明确中断与恢复策略 | 区分执行成功、失败和用户取消；确定断开连接后是否继续执行以及如何恢复 |
| P2 | 调整上下文选择策略 | 按用户消息边界提取最近完整一轮；需要更多上下文时明确窗口和长度预算 |
| P2 | 评估闲聊产品策略 | 确认是否保留三轮限制、是否每轮引导保险，避免路由正确但回复生硬 |

`chitchat.py` 当前的 `MAX_COUNT = 3` 和每轮引导保险属于产品策略。它们不会把路由结果改成 `fallback`，但会影响连续聊天的实际体验。

## 三、回归验收清单

- [ ] 新会话首轮没有历史时，能正常进行意图识别。
- [ ] 上一轮只有一条可用历史时，提取函数不会直接丢弃该消息。
- [ ] 普通问答完成后，下一轮上下文包含上一轮用户提问和 AI 回复，且顺序正确。
- [ ] 父子图连续执行后，同一历史消息不会因回传而重复追加。
- [ ] 事件中出现 `HumanMessage`、`AIMessage` 和字典增量时，SSE 解析均能正常处理。
- [ ] 正常执行结束后，前端回复与主图最终状态一致。
- [ ] “我不开心”“我的感情很失败”等普通倾诉进入 `chitchat`。
- [ ] 在倾诉语境下追问“怎么办”，能够延续对应话题。
- [ ] 用户明确切换到保险、理赔或人工服务时，路由能随新意图切换。
- [ ] 分类调用异常时，可以从日志定位具体异常，并与模型主动选择 fallback 区分。
- [ ] 工具调用第一片携带名称、后续片段携带空名称时，v3 合并后的工具名保持正确，参数完整。
- [ ] Agent 完成一次真实工具调用后可以正常结束，并通过 SSE 分段输出最终回答。
- [ ] 升级 LangChain/LangGraph 后，重新验证空名称片段及多工具调用，确认兼容处理是否仍需保留。
- [ ] 本地假模型验证和真实模型、HTTP 回归结果分别记录。

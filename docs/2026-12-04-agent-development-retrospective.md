# 保险 Agent 开发问题复盘

- 日期：2026-12-04
- 范围：意图路由、父子图消息状态、上下文提取、SSE 输出。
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

## 二、后续迭代计划

| 优先级 | 具体工作 | 验收标准 |
| --- | --- | --- |
| P0 | 统一上下文提取函数的返回类型、空值和顺序 | 首轮返回 `[]`；一条历史不会丢；正常问答按用户→AI排列 |
| P0 | 补充异常日志 | 模型选择 fallback 与调用异常可以区分；异常保留堆栈、会话 ID 和执行阶段 |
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
- [ ] 本地假模型验证和真实模型、HTTP 回归结果分别记录。

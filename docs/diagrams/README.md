# 架构图与流程图

按 2026-11-24 的当前源码重绘。推荐打开 SVG 查看；PNG 可直接插入其他文档，draw.io 可编辑节点与连线，Mermaid 保存流程关系。

| 图示 | 直接预览 | 图片 | 可编辑文件 | 流程源码 |
| --- | --- | --- | --- | --- |
| 系统架构 | [SVG](architecture.svg) | [PNG](architecture.png) | [draw.io](architecture.drawio) | [Mermaid](architecture.mmd) |
| 在线聊天 | [SVG](chat-flow.svg) | [PNG](chat-flow.png) | [draw.io](chat-flow.drawio) | [Mermaid](chat-flow.mmd) |
| 知识库入库 | [SVG](ingest-flow.svg) | [PNG](ingest-flow.png) | [draw.io](ingest-flow.drawio) | [Mermaid](ingest-flow.mmd) |
| 启动与关闭 | [SVG](startup-flow.svg) | [PNG](startup-flow.png) | [draw.io](startup-flow.drawio) | [Mermaid](startup-flow.mmd) |

## 图示约定

- 架构图的区域表示部署和进程边界；后端模块都位于同一 FastAPI 进程。独立 CLI 承担离线入库。
- 产品、会话、父知识块和 Checkpointer 表共享 PostgreSQL 的 insurance 数据库。
- 实线表示正常调用、数据访问或流程先后；虚线结合标签表示外部模型调用、伴随的状态保存或风险说明。
- 橙色表示尚待实现的分支或需要补齐的一致性保护。理赔、转人工当前仍为固定回复。
- ChatService 当前显式输出 message 与 done 事件；结构化引用、方案确认和错误协议仍列入完善计划。
- 入库先删除旧子块，再在 add_documents 内向量化并写入子块，最后提交父块事务；跨存储发布保护尚需完善。
- 启动图展示正常主路径；模块导入副作用和初始化失败恢复需结合 main.py 及完善任务 M10 阅读。

SVG、PNG 与 draw.io 为同一布局的导出文件；Mermaid 表达相同的节点和调用关系，渲染器可采用不同布局。修改图示后，应同步各格式。

返回 [项目架构与运行说明](../PROJECT_GUIDE.md)。

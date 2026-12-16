# 保险优选（Insurance Mall & Multi-Agent System）

保险优选是面向保险学习与业务演示的项目，串联产品浏览、保费试算、多智能体咨询、方案审批、演示投保和理赔指引。

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)
![Milvus 3.0](https://img.shields.io/badge/Milvus-3.0-00A1EA)
![React 18](https://img.shields.io/badge/React-18-61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6)
![Ant Design 5](https://img.shields.io/badge/Ant%20Design-5-1677FF)
![Langfuse](https://img.shields.io/badge/Langfuse-Tracing-FF622E)

## 1. 项目简介

商城负责展示产品及试算入口，智能顾问负责按需求查询条款、配置方案和跟进已有保障。业务数据与会话状态持久化到 PostgreSQL，条款向量与关键词索引由 Milvus 管理。网页端通过 SSE 接收顾问回答、引用、卡片和审批请求。

产品、保费、保单与理赔记录用于演示。保费由 mock 适配器计算，投保页模拟支付完成后的业务状态更新。

## 2. 核心功能全景

| 模块 | 已完成的操作 |
| --- | --- |
| 注册登录与多用户隔离 | 支持注册、用户名或邮箱登录、JWT 访问令牌、刷新和退出。会话、保险方案、保单与理赔记录按当前用户查询。 |
| 保险商城与动态保费试算 | 浏览、筛选和查看产品。按产品读取动态试算模板，填写字段后获得模拟年缴保费，并保存试算记录。 |
| 多智能体意图路由 | 寒暄走规则匹配，其他问题结合会话上下文路由到保险顾问、理赔顾问、闲聊、转人工提示或兜底。 |
| 保险方案与人工审批 | 顾问先查询候选产品并生成方案。用户审批后保存，未投保的方案项提供演示投保入口。 |
| 条款 RAG 与原文溯源 | Milvus 检索子块，服务端回查 PostgreSQL 父块并给出来源编号。聊天里的角标可打开对应条款，历史消息会恢复引用。 |
| 保单与理赔指引 | 完成模拟投保后查询保单，查看已有理赔记录、理赔流程和所需材料，下载示例申请表。 |

### 一条演示路径

1. 登录演示账号，从商城打开一款产品，按页面模板完成试算。
2. 进入智能顾问，说明险种需求和预算，核对推荐产品与条款来源。
3. 在审批卡片确认保存方案，从待投保产品卡片进入演示投保。
4. 完成模拟投保后回到顾问，查询最新方案状态、保单及对应理赔指引。

## 3. 系统架构与工程亮点

```mermaid
flowchart LR
    UI["React 前端"] -->|"REST 与 SSE"| API["FastAPI（认证与业务接口）"]
    API -->|"聊天"| GRAPH["LangGraph（意图路由）"]
    GRAPH --> ADVISOR["保险顾问"]
    GRAPH --> CLAIM["理赔顾问"]
    GRAPH --> CHAT["闲聊与兜底"]
    ADVISOR --> TOOLS["业务工具（产品、试算、方案、保单与理赔）"]
    CLAIM --> TOOLS
    ADVISOR --> RAG["在线条款检索"]
    CLAIM --> RAG
    API --> DB["PostgreSQL（业务、父块与检查点）"]
    GRAPH --> DB
    TOOLS --> DB
    RAG --> VDB["Milvus（向量与关键词子块）"]
    RAG --> DB
    RAG --> MODEL["Ollama 向量模型与精排服务"]
    GRAPH --> LLM["对话模型服务"]
    OFFLINE["离线入库（PDF 解析与切块）"] --> VDB
    OFFLINE --> DB
    GRAPH -.->|"可选追踪"| OBS["Langfuse"]
```

### 五项工程设计

1. **文本和 UI 数据双通道。** 工具把面向模型的文本与前端所需的 `artifact` 一起返回。SSE 即时发送条款来源和正文，产品、方案项和保单卡片在正文结束后发送；遇到人工中断时，已暂存的卡片先于审批事件发送。
2. **RAG 在线与离线解耦。** 在线检索复用 Milvus 和精排 HTTP 连接。FastAPI 在 `lifespan` 预热检索组件，预热失败时仍能启动，下一次条款检索时重试。MinerU 只在离线 PDF 入库时初始化，精排失败时可回退到原召回顺序。
3. **投保状态以数据库为准。** 模拟支付通过接口更新方案项并生成保单。顾问在查询方案或核实投保状态时读取最新状态；聊天页面也会刷新关联方案项的状态，已投保卡片的操作随之更新。
4. **方案写入与审批分开。** 方案变更通过事务和行锁保持一致。审批预览先完成只读查询并退出数据库会话，再触发 LangGraph `interrupt()`，用户批准后重新开启写入事务。
5. **Langfuse 追踪按请求隔离。** 每轮聊天创建自己的 `CallbackHandler`，复用进程中的追踪客户端，附带用户 ID 和会话 ID。服务关闭时刷新队列并关闭客户端。

## 4. 技术栈与目录结构

| 层次 | 技术与职责 |
| --- | --- |
| 前端 | React 18、TypeScript、Vite、Ant Design 5，负责商城、聊天、审批卡片及演示投保。 |
| Web 与业务层 | Python 3.12、FastAPI、Pydantic、SQLAlchemy Async，组织路由、参数模型和业务事务。 |
| Agent | LangChain 与 LangGraph，负责意图路由、工具调用、检查点和人工审批恢复。 |
| 数据层 | PostgreSQL 16 保存业务、条款父块和检查点。Milvus 3.0 保存条款子块检索索引，依赖 etcd 与 MinIO。 |
| 检索与入库 | Ollama 生成向量，在线调用兼容精排 API；MinerU 负责离线 PDF 解析。 |
| 运行与观测 | Docker Compose 管理数据服务。Langfuse 可选，用于调试模型、路由和工具调用。 |

```text
.
├── agent-service/
│   ├── app/
│   │   ├── agents/          # 路由、顾问与工具
│   │   ├── core/            # 配置、日志与异常
│   │   ├── infra/           # 数据库、检查点和追踪
│   │   ├── modules/         # 八个业务模块
│   │   └── rag/             # 在线检索与离线入库组件
│   ├── data/raw/            # 条款 PDF 与费率表
│   ├── eval/                # 评测集、校验与消融脚本及报告
│   └── scripts/             # 离线入库入口
├── frontend/
│   └── src/                # 商城、顾问、投保及公共组件
└── deploy/
    ├── .env.example        # Compose 配置模板
    ├── docker-compose.yml  # 本地数据服务
    ├── milvus/             # 可选配置模板
    └── postgres/init/      # 初始结构与演示数据
```

## 5. 快速启动

以下命令以 PowerShell 为例，从仓库根目录开始执行。后端、前端和 Ollama 在宿主机运行，Compose 启动数据服务。

### 5.1 安装依赖

- Python 3.12 和 `uv`，用于后端。
- Node.js 22 和 npm，用于运行 Vite 前端。
- Docker Desktop 或 Docker Engine（Linux 容器）以及 Docker Compose v2。
- Ollama，以及可调用的对话模型与精排服务。

### 5.2 复制配置模板

```powershell
if (-not (Test-Path ./deploy/.env)) {
    Copy-Item ./deploy/.env.example ./deploy/.env
}
if (-not (Test-Path ./agent-service/.env)) {
    Copy-Item ./agent-service/.env.example ./agent-service/.env
}
if (-not (Test-Path ./frontend/.env)) {
    Copy-Item ./frontend/.env.example ./frontend/.env
}
```

在本地配置中替换示例凭据。将后端 `DB_NAME`、`DB_USER`、`DB_PASSWORD` 和 `DB_PORT` 分别与 Compose 的 `POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD` 和 `POSTGRES_PORT` 对齐。后端还需要填入对话模型、精排和 JWT 配置，详见[核心环境变量](#6-核心环境变量)。

仓库提供 `.env.example` 和 [Milvus 配置示例](deploy/milvus/user.yaml.example)。各目录下的 `.env` 和 `deploy/milvus/user.yaml` 由 Git 忽略，可在本机填写实际配置。

### 5.3 启动 Docker 数据服务

Compose 将本地 `deploy/milvus/user.yaml` 挂载为 Milvus 的可选覆盖配置。首次运行且该文件缺失时，生成空配置以采用镜像默认设置。在线精排由后端调用。 [Milvus 配置说明](https://milvus.io/docs/configure-docker.md)

```powershell
if (-not (Test-Path ./deploy/milvus/user.yaml)) {
    New-Item -ItemType Directory -Path ./deploy/milvus -Force | Out-Null
    '{}' | Set-Content ./deploy/milvus/user.yaml -Encoding ascii
}
```

进入 `deploy/` 后启动。Compose 会自动读取该目录的 `docker-compose.yml` 和 `.env`。进入项目根目录`insurance`.

```powershell
cd deploy
docker compose up -d --wait
```

`--wait` 会等 PostgreSQL、etcd、MinIO 和 Milvus 就绪再返回。首次创建 PostgreSQL 数据卷时，镜像执行初始化 SQL 并加载演示数据。已有数据卷会继续使用原有数据库内容。

### 5.4 启动 Ollama 并拉取向量模型

这里以配置`qwen3-embedding:0.6b`为例，如果 Ollama 已以桌面应用或服务运行，直接在另一个终端拉取模型。否则先在独立终端启动服务。

```powershell
ollama serve
```

```powershell
ollama pull qwen3-embedding:0.6b
ollama list
```

默认的 `EMBEDDING_DIMENSIONS` 为 1024。在线检索与入库应使用同一模型和维度。

### 5.5 启动后端

在从仓库根目录`insurance`打开的终端执行：

```powershell
cd agent-service
uv sync --frozen --python 3.12
uv run --frozen python -X utf8 -m app.main
```

后端启动时检查 PostgreSQL，初始化 LangGraph Checkpointer，并尝试预热在线检索。访问 [健康接口](http://127.0.0.1:8008/health) 可确认进程已启动。

**可选：首次构建条款知识库。** 需要调试条款问答时，先在后端本地配置中填写 `MINERU_TOKEN`，然后在 `agent-service/` 目录执行：

```powershell
uv run --frozen python -X utf8 -m scripts.ingest_rag
```

脚本根据数据库中的产品记录读取 `agent-service/data/raw/kb/` 下对应的条款 PDF。解析和切块后的子块写入 Milvus，父块写入 PostgreSQL。

### 5.6 启动前端

在另一个从仓库根目录`insurance`打开的终端执行：

```powershell
cd frontend
npm run dev
```

在 [商城首页](http://127.0.0.1:5175) 使用演示账号 **`demo / 123456`** 登录本地演示环境。

### 5.7 访问地址

| 服务 | 默认地址 | 说明 |
| --- | --- | --- |
| 保险优选 | <http://127.0.0.1:5175> | Vite 开发服务器，`/api` 代理到后端 |
| FastAPI | <http://127.0.0.1:8008> | 业务 API |
| Swagger | <http://127.0.0.1:8008/docs> | 接口文档 |
| 后端健康检查 | <http://127.0.0.1:8008/health> | 进程状态 |
| PostgreSQL | `127.0.0.1:5433` | 默认数据库 `insurance` |
| Milvus | `127.0.0.1:19531` | SDK 连接端口 |
| Milvus 健康检查 | <http://127.0.0.1:19091/healthz> | HTTP 健康接口 |
| MinIO | `127.0.0.1:19000` / <http://127.0.0.1:19001> | 对象存储 API / 控制台 |
| Ollama | <http://127.0.0.1:11434> | 本机向量服务 |
| Attu | <http://127.0.0.1:13000> | 通过 `tools` profile 按需启动 |

## 6. 核心环境变量

完整清单见 [后端模板](agent-service/.env.example)、[Compose 模板](deploy/.env.example) 和 [前端模板](frontend/.env.example)。

### 启动与接入模型

| 配置组 | 需要填写的值 |
| --- | --- |
| 应用 | `APP_NAME` 来自后端模板。修改前端地址时，同步调整 JSON 数组格式的 `APP_CORS_ORIGINS`。 |
| 数据库 | `DB_*` 与 Compose 的 PostgreSQL 用户、数据库和宿主机端口对齐。首次运行前设置 `POSTGRES_PASSWORD` 和 `MINIO_ROOT_PASSWORD`。 |
| 对话模型 | `LLM_API_KEY` 和 `CHAT_MODEL` 为必填。根据供应商配置 `LLM_PROVIDER` 和 `LLM_BASE_URL`；可选配置独立路由模型 `INTENT_MODEL` 与评测裁判模型 `JUDGE_MODEL`（缺省均回退到 `CHAT_MODEL`）。 |
| 精排 | 填写 `RERANKER_BASE_URL`、`RERANKER_MODEL` 和 `RERANKER_API_KEY`。后端在基础地址追加 `/rerank`。 |
| JWT | `JWT_SECRET` 为必填，使用独立的随机密钥。本机 HTTP 使用 `AUTH_COOKIE_SECURE=false`。 |

### 按功能启用

- **条款检索。** 使用 `MILVUS_*`、`OLLAMA_*` 和 `EMBEDDING_DIMENSIONS` 配置检索环境。后端模板提供本机默认地址。
- **离线入库。** `MINERU_TOKEN` 仅运行 `scripts/ingest_rag.py` 时需要。在线 API 可以在没有该项的情况下启动。
- **Langfuse。** `LANGFUSE_TRACING_ENABLED` 默认关闭。启用时填写同一项目的公钥与密钥及所在区域的 `LANGFUSE_BASE_URL`；环境标签和超时由 `LANGFUSE_TRACING_ENVIRONMENT` 与 `LANGFUSE_TIMEOUT` 配置。
- **前端。** `VITE_DEV_*` 指定监听地址与端口，`VITE_BACKEND_*` 指定开发代理目标。修改后重启 Vite。

## 7. API 模块

接口字段、认证要求和响应结构见 [Swagger](http://127.0.0.1:8008/docs)。聊天流由 `POST /api/v1/chat` 返回 SSE，普通提问和方案审批结果从同一入口提交。

| 业务模块 | 路由入口 | 作用 |
| --- | --- | --- |
| 认证 | `/api/v1/auth` | 注册、登录、刷新令牌和登出 |
| 产品 | `/api/v1/products` | 产品列表、筛选候选产品、详情和试算模板 |
| 保费试算 | `/api/v1/premium/calculate` | 提交试算参数并获取模拟报价 |
| 会话管理 | `/api/v1/chat-threads` | 会话创建、列表、重命名、删除与历史消息 |
| 聊天 | `/api/v1/chat` | 发起对话或恢复审批，流式推送结构化事件 |
| 保险方案 | `/api/v1/insurance-plans` | 查询、保存方案与标记方案项已投保 |
| 保单 | `/api/v1/policies` | 查询当前用户的保单列表与详情 |
| 理赔 | `/api/v1/claims`、`/api/v1/claim-guides` | 理赔记录、材料指引及示例申请表下载 |



## 8. 量化评测与消融实验

项目在 `agent-service/eval/` 构建了一套与本地 PostgreSQL 产品及条款父块逐字锚定的 **Golden 评测体系（共 72 条用例）**，覆盖意图路由、条款 RAG 消融与防幻觉、以及多轮工作流 HITL 端到端链路。

### 8.1 评测集构成

| 维度 | 数据集 | 规模 | 覆盖重点与校验方式 |
| --- | --- | --- | --- |
| 意图路由 | [intent_routing.json](agent-service/eval/datasets/intent_routing.json)（v1.1） | 22 条 | 查本人保单 vs 投保前咨询、查待投保方案 vs 已购保单、隐式投诉转人工、多轮省略追问、情绪倾诉、寒暄规则防截胡与兜底 |
| 条款 RAG 与防幻觉 | [rag_qa.json](agent-service/eval/datasets/rag_qa.json)（v2.0） | 40 条 | 30 条贴近真实口语/生活场景的条款问答（覆盖全部 12 款在售产品）+ 10 条库外/无试算模板/越界拒答；由 `verify_datasets.py` 回库逐字核验原文与前提 |
| 多轮工作流编排 | [workflow_e2e.json](agent-service/eval/datasets/workflow_e2e.json)（v1.2） | 10 条（20 轮） | 方案追问、HITL 批准/拒绝降预算重算/拒绝取消、已投保项保护、两步保费试算、单/多保单理赔澄清与跨子图切换；每条用例使用独立临时用户并在结束后自动清理 |

### 8.2 最新实测结论

评测环境：主对话模型 `XingChenAGI/Xing4.1-Preview`、路由模型 `Qwen/Qwen3.5-9B`、独立裁判模型 `Qwen/Qwen3.5-27B`、向量模型 `qwen3-embedding:0.6b`、精排模型 `Qwen/Qwen3-Reranker-4B`。

**1. 意图路由（[完整报告](agent-service/eval/reports/routing_eval_latest.md)）**

- 意图准确率 **100.0%（22/22）**，寒暄规则判定 **100.0%**，Macro-F1 **1.0000**。
- LLM 路由平均耗时 **1356.6 ms** / P95 **1726.5 ms**（相较主模型基线 94.4% / 2280.3 ms 提速约 41%）。

**2. 条款 RAG 三路检索消融（30 条真实口语场景题，Top-5，[完整报告](agent-service/eval/reports/rag_eval_latest.md)）**

| 检索模式 | Hit@1 | Hit@3 | Hit@5 | MRR@5 | 平均耗时 | P95 耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `dense`（纯向量） | 46.7% | 76.7% | 86.7% | 0.6344 | 391.7 ms | 514.0 ms |
| `hybrid_rrf`（双路 RRF） | 43.3% | 70.0% | 83.3% | 0.5800 | 451.0 ms | 558.3 ms |
| `hybrid_rrf_rerank`（线上完整） | **90.0%** | **93.3%** | **93.3%** | **0.9167** | 965.6 ms | 2702.8 ms |

- **精排核心收益**：在去术语化的真实口语场景下，单路小参数向量和无精排 RRF 的 Hit@1 均低于 50%；引入 `Qwen3-Reranker-4B` 精排后，**Hit@1 从 43.3% 跃升至 90.0%（+46.7pp）**，**MRR@5 从 0.5800 提升至 0.9167**。
- **Agentic RAG 隐式改写收益**：2 条原话未出现“等待期”三字的纯口语题（`rag-wp-001`、`rag-wp-004`）在离线裸检索中未进 Top-5，但在端到端对话中 100% 通过——顾问模型在生成 `retrieve_insurance_clause` 工具参数时自动将“刚满 4 个月”“等满三个月”隐式改写为精准条款检索词。
- **端到端生成与防幻觉（40 条，独立 27B 裁判）**：工具调用率 **100.0%**、引用标注率 **100.0%**、引用合法率 **100.0%（87/87）**、原子事实覆盖率 **98.9%**、忠实度 **96.7%**、防幻觉拒答率 **80.0%（8/10）**、综合通过率 **92.5%（37/40）**。

**3. 端到端多轮工作流与工具编排（[完整报告](agent-service/eval/reports/workflow_eval_latest.md)）**

- 剧本通过率 **100.0%（10/10）**，单轮断言通过率 **100.0%（20/20）**，单轮平均耗时 **11.7 s** / P95 **21.9 s**（修复 `save_insurance_plan` 的 `insured_profile` 参数示例后，方案保存二次校验重试归零），数据库零残留。

### 8.3 复现评测命令

确保 Docker 数据服务（PostgreSQL、Milvus）与本地 Ollama 已启动，在 `agent-service/` 目录下执行：

```powershell
# 1. 回库校验三份 Golden 数据集一致性
uv run --frozen python -X utf8 -m eval.verify_datasets

# 2. 运行意图路由评测
uv run --frozen python -X utf8 -m eval.run_routing_eval

# 3. 运行条款 RAG 三路消融与端到端引用忠实度评测（加 --retrieval-only 可仅跑检索消融）
uv run --frozen python -X utf8 -m eval.run_rag_eval

# 4. 运行端到端多轮工作流评测（加 --case-id <id> 可单条调试）
uv run --frozen python -X utf8 -m eval.run_workflow_eval
```

## 9. 本地运维与后续规划

### 数据服务管理

以下命令在 `deploy/` 目录执行，管理 `insurance-local` 的数据服务。

```powershell
docker compose ps
docker compose logs --tail 100 milvus
docker compose --profile tools up -d attu
```

需要单独检查配置时，执行 `docker compose config --quiet`。停止服务时，执行 `docker compose stop`。如果条款检索无法使用，先访问 `http://127.0.0.1:19091/healthz` 检查 Milvus，再用 `ollama list` 确认向量模型已安装。Notebook 修改本机环境变量后，重启所用内核以重新加载配置。

### 后续规划

1. 拆分前端顾问页消息流、引用抽屉与审批卡片组件，并将离线单测及数据集校验接入 CI。

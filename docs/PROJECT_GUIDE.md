# 安心保：项目架构、启动配置与完善计划

核对日期：2026-11-24。项目目录：`D:\insurance`。

本项目采用 React 前端、FastAPI 分层后端、LangGraph 智能顾问和父子块 RAG。前后端在 Windows 本机运行；PostgreSQL、Milvus、etcd、MinIO 通过独立的 Docker Compose 项目运行；Ollama 在本机提供向量模型，对话生成、PDF 解析和语义重排调用云端服务。

本文按当前源码和本机只读检查编写。功能状态以这里的接口清单为准，数据库中预建的业务表与前端已有的页面会单独说明。

## 1. 当前运行状态与功能边界

| 核对项 | 本次结果 | 对使用的影响 |
| --- | --- | --- |
| 后端入口 | `main.py` 已启用 lifespan、CORS 和产品、会话、聊天路由 | 当前健康接口为 `/health` |
| 前端 | `http://127.0.0.1:5175` 返回 200 | 可打开产品首页和演示登录 |
| 后端 | `http://127.0.0.1:8008/health` 返回 200 | 进程可访问；模型与知识库需分别验证 |
| Docker | PostgreSQL、Milvus、etcd、MinIO 均 healthy | 本项目数据服务已运行 |
| 产品查询 | 列表返回 12 条；分页第二页、每页 5 条时返回 5 条，`total=12` | 之前分页总数及限条数问题已修正 |
| 本机 Ollama | `11434/api/tags` 当前无法连接 | 条款向量化与检索前需要启动服务 |
| 条款知识库 | Milvus 集合列表为空，`parent_chunks=0` | 需要先执行知识库入库 |
| 对话持久化 | `chat_threads`、`checkpoints`、`checkpoint_blobs` 等已有记录 | 已存在本机练习产生的会话及状态数据 |
| PDF 文件 | 产品表 12 条产品引用的文件均能找到，目录中共有 10 个 PDF | 部分产品共用条款文件，文件数与产品数无需相同 |

### 功能完成情况

| 功能 | 当前实现 | 尚需补齐 |
| --- | --- | --- |
| 产品首页 | 按分类读取上架产品，展示产品卡片 | 前端尚未使用分页接口 |
| 产品分页 | 独立的 `/products/list_total` 接口，支持分类、名称、分页及总数 | 上架筛选与列表接口统一；名称当前为精确匹配 |
| 候选产品 | 按险种、最低参考保费上限和数量查询，供 API 与 Agent 共用 | 参数约束、预算边界语义统一 |
| 会话管理 | 创建、列表、改名、删除、查询历史；操作前检查会话归属 | 真实用户身份、最近聊天时间更新、删除失败一致性 |
| 智能对话 | 意图路由、规则寒暄、闲聊、保险顾问、文本 SSE | 结构化产品与引用信息、错误事件、确认后恢复流程 |
| 条款 RAG | PDF 解析、父子块切分、向量入库、混合检索、重排及父块回查代码 | 首次数据构建、检索验收、跨存储一致性 |
| 登录 | 前端固定演示用户 ID 1，信息写入 localStorage | 服务端认证与授权 |
| 方案管理、投保 | 前端有方案展示、确认和投保演示页面；数据库有相关表 | 当前后端缺少对应业务模块和路由 |
| 理赔 | Graph 已有分支，数据库有演示理赔记录 | 当前节点只回复“尚未完成”，未查询业务数据 |
| 转人工 | Graph 已有分支 | 当前仅返回固定文字，未创建工单或通知客服 |

## 2. 技术栈与目录职责

以下版本为本次在本机环境核对的版本。Python 依赖通过 `uv.lock` 固定，前端依赖通过 `package-lock.json` 固定；依赖声明中的 `>=`、`^` 表示允许范围。

| 层级 | 技术及当前版本 | 在项目中的用途 |
| --- | --- | --- |
| 后端运行时 | Python 3.12.14、uv、Uvicorn | 依赖管理和 ASGI 服务 |
| HTTP API | FastAPI 0.141.1、Pydantic 2.13.4、pydantic-settings | 路由、依赖注入、参数与响应校验、配置加载 |
| 数据访问 | SQLAlchemy 2.0.51、asyncpg | ORM 模型、异步业务查询和事务 |
| Agent | LangChain 1.3.14、LangGraph 1.2.10 | 模型调用、工具调用、工作流与对话状态 |
| 状态持久化 | langgraph-checkpoint-postgres、psycopg 3.3.4、psycopg-pool | 保存 Graph 状态和多轮消息 |
| RAG | langchain-milvus 0.4.0、PyMilvus 3.0.1、langchain-ollama、文本切分器 | 混合检索、向量化、父子块组织 |
| 模型服务 | ARK、Ollama、MinerU、DashScope | 分别负责对话、Embedding、PDF 解析、语义重排 |
| 数据服务 | PostgreSQL 16、Milvus 3.0.0、etcd 3.5.18、MinIO | 关系数据、向量与关键词检索、Milvus 元数据和对象存储 |
| 前端 | React 18.3.1、TypeScript 5.6.3、Ant Design 5.29.3 | 产品、会话、聊天和投保演示界面 |
| 开发构建 | Vite 6.4.3、npm | 开发服务、API 代理和前端构建 |
| 日志及练习 | structlog、Jupyter/ipykernel 7.3.0 | 结构化日志与 Notebook 实验 |

```text
D:\insurance
├─ agent-service/
│  ├─ app/
│  │  ├─ main.py                  # 应用、生命周期、路由注册、异常处理
│  │  ├─ core/                    # 配置、日志、业务异常基类
│  │  ├─ common/                  # ORM 基类、时间戳、通用分页模型
│  │  ├─ infra/                   # SQLAlchemy 连接池、Postgres Checkpointer
│  │  ├─ modules/
│  │  │  ├─ product/              # 产品 Router / Service / Repository / Schema / Model
│  │  │  ├─ chat_thread/          # 会话元数据和历史读取
│  │  │  └─ chat/                 # 对话请求、会话校验、SSE 输出
│  │  ├─ agents/                  # 主图、意图路由、顾问子图、工具
│  │  └─ rag/                     # 入库流水线、父块模型、检索器
│  ├─ scripts/ingest_rag.py        # 手动构建条款知识库
│  ├─ data/raw/kb/                # 条款 PDF
│  ├─ notebooks/                 # 分日练习与功能验证
│  ├─ .env                       # 本机后端配置及云端凭据
│  ├─ .python-version            # 默认 Python 3.12
│  ├─ pyproject.toml
│  └─ uv.lock
├─ frontend/
│  ├─ src/App.tsx                # 基于浏览器 history 的页面切换
│  ├─ src/HomePage.tsx            # 产品首页
│  ├─ src/AdvisorPage.tsx         # 会话、流式聊天、引用与方案展示
│  ├─ src/ApplicationPage.tsx     # 投保步骤演示
│  ├─ src/api.ts                 # HTTP 与 SSE 访问封装
│  ├─ src/auth.ts                # 本机演示会话
│  ├─ .env
│  └─ vite.config.ts             # 端口及 /api 代理
├─ deploy/
│  ├─ .env                       # Compose 参数与数据库凭据
│  ├─ docker-compose.yml
│  ├─ postgres/init/             # 首次初始化业务表、会话表和父块表
│  └─ milvus/user.yaml           # Milvus 服务端重排凭据及地址
└─ docs/                        # 本文及流程图源文件
```

依赖中还包含 JWT、密码散列、MCP 等相关库；当前业务代码尚未用这些依赖形成登录或 MCP 功能，不能据此认定功能已经完成。

## 3. 本机配置

### 3.1 地址、端口与账号

| 服务 | 本机访问地址 | 说明 |
| --- | --- | --- |
| 前端 | `http://127.0.0.1:5175` | 端口被占用时直接报错，避免自动切换 |
| 后端 | `http://127.0.0.1:8008` | API 文档 `/docs`，健康接口 `/health` |
| PostgreSQL | `127.0.0.1:5433` | 数据库 `insurance`，用户名 `admin`，本机密码 `admin123` |
| Milvus | `127.0.0.1:19531` | 容器内为 `19530` |
| Milvus 健康检查 | `http://127.0.0.1:19091/healthz` | 容器内为 `9091` |
| MinIO API / 控制台 | `19000` / `19001` | 账号和密码读取 `deploy/.env` |
| Ollama | `http://127.0.0.1:11434` | 程序 `D:\Ollama`，模型 `D:\OllamaModels` |
| Attu | `http://127.0.0.1:13000` | 可选的 Milvus 管理界面 |

### 3.2 后端 `.env`

配置文件为 [agent-service/.env](../agent-service/.env)。`core/config.py` 使用后端根目录的绝对路径定位它，因此 Notebook 的工作目录不会改变 `.env` 的位置。

```dotenv
APP_NAME=安心保
APP_HOST=127.0.0.1
APP_PORT=8008
APP_DEBUG=true
APP_CORS_ORIGINS=["http://127.0.0.1:5175","http://localhost:5175"]

DB_HOST=127.0.0.1
DB_PORT=5433
DB_NAME=insurance
DB_USER=admin
DB_PASSWORD=admin123
DB_ECHO=false

LLM_PROVIDER=openai
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
MODEL=deepseek-v4-1-flash-260910
API_KEY=<填写自己的 ARK Key>

MILVUS_HOST=127.0.0.1
MILVUS_PORT=19531
MILVUS_COLLECTION=insurance_collection
OLLAMA_BASE_URL=http://127.0.0.1:11434
EMBEDDING_MODEL=qwen3-embedding:0.6b
EMBEDDING_DIMENSIONS=1024

DASHSCOPE_API_KEY=<填写自己的重排服务 Key>
DASHSCOPE_BASE_URL=<保留自己的 DashScope 工作空间地址>
MINERU_TOKEN=<填写自己的 MinerU Token>
LOGGING_LEVEL=INFO
```

上面是配置模板，尖括号内容需要使用本机 `.env` 的真实值。本文未复制云端 Key 和 Token。

- 对话模型：优先读取 `CHAT_MODEL`，其次读取 `MODEL`。
- 对话 Key：优先级为 `LLM_API_KEY` → `API_KEY` → `ARK_API_KEY` → `DEEPSEEK_API_KEY`，使用其中一项即可。
- `LLM_PROVIDER=openai` 表示通过 OpenAI 兼容协议连接配置的 ARK 地址。
- Ollama 当前只承担 Embedding；主对话模型仍调用 ARK。仅启动 Ollama 不能替代对话模型的配置。
- `DASHSCOPE_API_KEY` 在后端配置中保留；服务端重排实际读取 Milvus 挂载的 `deploy/milvus/user.yaml`。更换 Key 或工作空间时，两处需要同步。
- Python 中 `settings`、引擎和连接池会缓存已加载的配置。修改 `.env` 后，重启后端及每个已打开 Notebook 的内核。

### 3.3 前端 `.env`

```dotenv
VITE_DEV_HOST=127.0.0.1
VITE_DEV_PORT=5175
VITE_BACKEND_HOST=127.0.0.1
VITE_BACKEND_PORT=8008
```

浏览器调用 `/api/v1/...`，Vite 将 `/api` 请求转发到 `http://127.0.0.1:8008`。前端变量中只放公开配置；`VITE_` 变量会暴露给前端，API Key 应保留在后端。

### 3.4 Docker 复用与隔离

Compose 项目名为 `insurance-local`。容器、网络和数据卷使用该项目前缀；端口只绑定 `127.0.0.1`。兼容且已存在的镜像通过 `pull_policy: missing` 复用，各项目的数据卷分别保存。

`deploy/.env` 中的 `POSTGRES_USER=admin`、`POSTGRES_PASSWORD=admin123`、`POSTGRES_DB=insurance` 与后端对应配置一致。Compose 命令显式传入此文件进行变量替换，见 [Docker 环境变量说明](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation)。

数据库已经存在时，修改 `.env` 不会自动更新数据库中的角色密码；已有数据卷也不会重新执行初始化 SQL。后续表结构变更需要数据库迁移。

## 4. 启动与停止

### 4.1 环境准备

本机已安装 Python 3.12、uv、Node.js/npm、Docker Desktop 和 Ollama。新建后端环境与前端依赖时分别执行：

```powershell
Set-Location D:\insurance\agent-service
uv sync --frozen --python 3.12
```

```powershell
Set-Location D:\insurance\frontend
npm.cmd ci
```

### 4.2 启动 Docker 数据服务

```powershell
Set-Location D:\insurance
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml up -d
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml ps
```

四个基础服务应均为 healthy。需要 Attu 时单独执行：

```powershell
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml --profile tools up -d attu
```

### 4.3 启动本机 Ollama

在独立 PowerShell 窗口运行，并保持窗口中的服务进程运行：

```powershell
$env:OLLAMA_MODELS = 'D:\OllamaModels'
& 'D:\Ollama\ollama.exe' serve
```

另一个窗口检查模型：

```powershell
& 'D:\Ollama\ollama.exe' list
curl.exe --noproxy '*' http://127.0.0.1:11434/api/tags
```

模型列表应包含 `qwen3-embedding:0.6b`。模型文件此前已经下载；仅在模型不存在时执行 `ollama pull qwen3-embedding:0.6b`。发生指向 `127.0.0.1:7897` 的代理连接错误时，需要先核对当前代理进程与端口；本机服务检查使用直连。

### 4.4 启动后端

```powershell
Set-Location D:\insurance\agent-service
uv run --frozen python -X utf8 -m app.main
```

启动逻辑为：加载配置与路由 → 初始化日志 → 检查业务数据库 → 初始化 Postgres Checkpointer 及其表 → 编译 Agent → 保存到 `app.state.agent` → 接收请求。

当前 `main.py` 的 lifespan 还会导入 RAG 包，因此产品接口与聊天接口共用同一个带 RAG 初始化依赖的应用。`-X utf8` 适配 Windows 日志中的 Unicode 字符；入口已为 Windows 配置 Selector 事件循环。

检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8008/health
Start-Process http://127.0.0.1:8008/docs
```

`/health` 当前只返回进程层面的 `status: ok`，尚未汇总 Ollama、知识库数据和云端模型服务的可用性。

### 4.5 构建条款知识库

本次核对时数据库和 Milvus 均缺少知识块，因此第一次使用条款问答前需要完成入库。确认 Ollama、Milvus、数据库和云端凭据准备好后，手动执行：

```powershell
Set-Location D:\insurance\agent-service
uv run --frozen python -X utf8 -m scripts.ingest_rag
```

该脚本会调用 MinerU、ARK 和 Embedding，并替换各产品已有的知识块。重复执行会重建对应产品的知识数据。本文编写期间只做了只读检查，没有运行入库脚本。

完成标准：Milvus 出现配置的集合；PostgreSQL 的 `parent_chunks` 有数据；选取已入库产品，可以检索到对应章节并回答条款问题。

### 4.6 启动前端

```powershell
Set-Location D:\insurance\frontend
npm.cmd run dev
```

访问 `http://127.0.0.1:5175`。当前登录窗口提交后直接使用演示用户 ID 1，与 PostgreSQL 的 `admin` 管理账号是两个不同层面的身份。

### 4.7 Notebook 与停止服务

Notebook 选择 **Insurance Agent (Python 3.12)** 或 `D:\insurance\agent-service\.venv\Scripts\python.exe`。项目 `.venv\Lib\site-packages\insurance_local.pth` 已加入后端导入路径；已启动内核需要重启后才能读取该文件。

每个 Notebook 有自己的内核，重启一个文件不会刷新其他文件。删除并重建 `.venv` 后需要恢复该路径配置，或者选择注册时已配置 `PYTHONPATH` 的专用内核。

前后端和 Ollama 在各自窗口按 `Ctrl+C` 停止。停止本项目 Docker 服务并保留数据：

```powershell
Set-Location D:\insurance
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml stop
```

日常停止使用上述命令；`down -v` 会删除本项目命名数据卷，不属于常规停止步骤。

## 5. 当前接口清单

下表与本次运行中的 `/openapi.json` 一致。会话和聊天接口通过请求头 `x-user-id` 接收演示业务用户 ID。

| 方法 | 路径 | 功能及返回 |
| --- | --- | --- |
| GET | `/health` | 进程健康结果 |
| GET | `/api/v1/products` | 上架产品列表，支持 `category`，返回数组 |
| GET | `/api/v1/products/list_total` | 分页产品，返回 `items/page/page_size/total` |
| GET | `/api/v1/products/candidates` | 按 `categories`、`premium_min`、`limit_per_category` 查候选产品 |
| POST | `/api/v1/chat-threads` | 创建会话，JSON 为 `{"title":"保险咨询"}` |
| GET | `/api/v1/chat-threads` | 当前用户的会话列表 |
| PATCH | `/api/v1/chat-threads/{thread_id}` | 修改标题 |
| DELETE | `/api/v1/chat-threads/{thread_id}` | 删除会话和 Checkpointer 历史，成功返回 204 |
| GET | `/api/v1/chat-threads/{thread_id}/messages` | 返回 `thread_id` 与用户、助手历史文本 |
| POST | `/api/v1/chat` | JSON 包含 `thread_id`、`message`；返回 SSE |

分页接口当前约束：`page >= 1`，`5 <= page_size <= 50`。`product_name` 为精确名称匹配；前端首页仍调用数组形式的旧列表接口，现有首页不会因为新增分页接口而发生返回格式冲突。

前端还请求以下业务接口，但当前后端没有注册：

```text
GET   /api/v1/insurance-plans/{plan_id}
PATCH /api/v1/insurance-plans/{plan_id}/items/{item_id}/insured
```

前端的 `streamChat` 还支持发送 `decision`，而后端 `ChatRequest` 要求 `message`，目前没有方案确认后的恢复分支。该路径需完善后才能使用。

## 6. 分层与调用关系

### 6.1 Router → Service → Repository → Model / Schema

| 层 | 职责 | 本项目示例 |
| --- | --- | --- |
| Router | HTTP 参数、依赖注入、用户身份来源、响应声明 | `product/router.py` 校验分页参数并包装 `PageResult` |
| Service | 组织业务步骤、权限检查、事务边界 | `chat_thread/service.py` 校验归属后改名或删除 |
| Repository | 组装 SQL、访问持久化数据 | `product/repository.py` 用同一筛选条件查询总数和当前页 |
| Model | ORM 表与字段映射 | `Product`、`ChatThread`、`ParentChunk` |
| Schema | 外部请求与响应的数据约定 | `ProductResponse`、`ChatThreadCreate`、`ChatHistoryResponse` |
| Infra | 可复用的连接、会话和状态保存设施 | `AsyncSessionFactory`、`AsyncPostgresSaver` |

每个 HTTP 请求通过 `get_session()` 获得独立 `AsyncSession`，请求结束后关闭。普通查询不需要显式提交；会话写操作在 Service 的 `session.begin()` 中提交或回滚。Repository 负责数据操作，不需要在每个方法中自行提交事务。

### 6.2 产品查询

分页链路：`query_product_page` → `ProductService.query_product_page` → `ProductRepository.find_page`。

Repository 根据分类和名称构建 `condition`，先用 `COUNT(*)` 得到所有匹配记录的 `total`，再按 `id` 排序、计算 `(page-1)*page_size` 并执行 `offset + limit`。Router 将结果包装成分页对象。分页最后一页可以只有 2 条数据，但 `total` 仍应为 12。

普通列表和候选产品查询包含 `status=active` 条件。当前分页查询尚未包含该条件，必须统一业务口径。`premium_min` 实际表示“最低参考保费的上限”，目前 SQL 使用严格小于 `<`。

### 6.3 会话元数据与消息历史

`chat_threads` 保存用户 ID、标题和时间戳。Graph 的消息及执行状态保存在 Checkpointer 的表中，两者使用同一个 `thread_id` 关联。

- 创建：Service 在事务中创建 `ChatThread`，Repository 加入 Session，随后 flush、refresh 获取数据库生成值，退出事务时提交。
- 列表：按 `user_id` 查询，按更新时间和创建时间倒序返回。
- 改名：先查询 `thread_id + user_id`，确认归属后修改、flush、refresh，再提交。
- 删除：先校验归属，再调用 Checkpointer 删除线程状态，最后删除会话行。
- 历史：先校验归属，通过 `agent.aget_state(config)` 读取状态，仅将 HumanMessage 和有文本的 AIMessage 转成前端历史消息。

Checkpointer 保存的是线程级状态；同一 `thread_id` 能关联后续轮次。当前代码没有实现跨会话的用户长期画像。参见 [LangGraph 持久化说明](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/compile)。

### 6.4 对话与工具

`ChatService` 先校验会话归属，将问题包装为 `HumanMessage`，再通过带 `thread_id` 的配置调用主 Graph。

主 Graph 的 `route` 节点先进行规则寒暄匹配，再使用结构化输出识别业务意图。意图分为 `recommendation_plan`、`claim`、`human_handoff`、`chitchat` 和 `fallback`。

保险顾问由 `create_agent()` 构建，绑定两个工具：

1. `query_candidate_products`：复用 `ProductService` 与 Repository，从 PostgreSQL 查询候选产品。
2. `retrieve_insurance_clause`：调用 RAG 检索器，按产品检索条款，再把父块章节与正文交给模型回答。

普通闲聊进入子图，当前设置最多连续 2 轮模型闲聊，随后引导回保险话题。规则寒暄直接产生固定回复；理赔、人工及兜底节点当前也返回固定消息。

后端使用 `fastapi.sse.EventSourceResponse` 和 `ServerSentEvent`，目前显式输出 `message` 文本事件及 `done` 结束事件。前端通过 `fetch` 读取 POST 响应流并逐步更新助手消息。SSE 的事件格式见 [FastAPI 官方说明](https://fastapi.tiangolo.com/tutorial/server-sent-events/)。

### 6.5 RAG 入库与检索

入库顺序为：产品的 `clause_name` → 本地 PDF → MinerU 解析 → ARK 整理 Markdown → 按标题切父块 → 继续切子块 → Ollama 向量化 → Milvus 子块 → PostgreSQL 父块。

父块保留完整章节与产品、文件、标题路径信息；子块使用 500 字符长度、50 字符重叠，通过元数据 `product_id`、`parent_id` 关联所属产品和父块。Milvus 配置 dense 向量与 BM25 sparse 检索；Milvus 数据由 MinIO 支持存储，元数据依赖 etcd。

在线检索顺序为：用户问题 → Ollama 查询向量 → Milvus 按 `product_id` 过滤并混合召回子块 → 调用 DashScope `gte-rerank-v2` 重排 → 提取并去重 `parent_id` → PostgreSQL 回查父块 → 按召回顺序组织章节 → 工具结果交给模型生成答案。

## 7. 数据之间的关系

| 数据 | 保存位置 | 关联方式 |
| --- | --- | --- |
| 用户与产品 | PostgreSQL `users`、`products` | 用户 ID、产品 ID |
| 会话列表 | PostgreSQL `chat_threads` | `user_id` 表示归属；`id` 作为 Graph 的 `thread_id` |
| 对话与 Graph 状态 | PostgreSQL Checkpointer 表 | 按 `thread_id` 和检查点标识组织 |
| 父知识块 | PostgreSQL `parent_chunks` | `product_id` 指向产品；UUID 作为父块 ID |
| 子知识块 | Milvus `insurance_collection` | 元数据保存 `product_id` 和 `parent_id` |
| 方案、方案项、保单、订单、理赔、费率与试算 | PostgreSQL 预建业务表 | 为后续业务闭环准备，当前应用未实现相应完整服务 |

这里的“关联”包含应用层关联。当前 `chat_threads.user_id`、`parent_chunks.product_id` 的建表 SQL 没有声明外键，不能把它们描述成已经由数据库外键保障的一致性。

## 8. 架构图与流程图

四张图按当前源码重新绘制，提供可直接预览的 SVG / PNG、可编辑的 draw.io，以及 Mermaid 源文件。完整文件索引见 [图示目录](diagrams/README.md)。

### 8.1 系统架构

![安心保系统架构](diagrams/architecture.svg)

[SVG](diagrams/architecture.svg) · [PNG](diagrams/architecture.png) · [draw.io](diagrams/architecture.drawio) · [Mermaid](diagrams/architecture.mmd)

图中明确了本机前端、同一个 FastAPI 后端进程、独立 Docker 数据服务和模型服务的边界。产品、会话、父块和 Checkpointer 表共用一个 PostgreSQL 实例；候选产品工具复用 ProductService。离线脚本作为独立入口，执行细节见入库流程。

### 8.2 在线聊天流程

![安心保在线聊天流程](diagrams/chat-flow.svg)

[SVG](diagrams/chat-flow.svg) · [PNG](diagrams/chat-flow.png) · [draw.io](diagrams/chat-flow.drawio) · [Mermaid](diagrams/chat-flow.mmd)

实际顺序为：请求和会话归属校验 → 恢复线程状态 → 规则寒暄匹配 → 未命中时调用模型识别意图 → 对应子图或固定回复 → ChatService 输出 SSE。保险顾问可重复调用工具，也可直接答复或追问；Checkpointer 在 Graph 执行期间保存状态。

橙色节点明确标出当前的理赔和转人工占位回复；fallback 为兜底回复。业务用户 ID 当前仍来自演示请求头，真实认证与授权按 M02 完善。

### 8.3 条款知识库入库流程

![安心保条款知识库入库流程](diagrams/ingest-flow.svg)

[SVG](diagrams/ingest-flow.svg) · [PNG](diagrams/ingest-flow.png) · [draw.io](diagrams/ingest-flow.drawio) · [Mermaid](diagrams/ingest-flow.mmd)

本图遵循 RAGPipeline.ingest 的实际顺序：先解析、整理和切块；集合存在时先删除该产品旧子块，再在 Milvus.add_documents 内调用 Ollama 向量化并写入新子块，最后通过 PostgreSQL 事务替换父块。图中单独标出跨存储的一致性保护任务。

### 8.4 应用启动与关闭流程

![安心保应用启动与关闭流程](diagrams/startup-flow.svg)

[SVG](diagrams/startup-flow.svg) · [PNG](diagrams/startup-flow.png) · [draw.io](diagrams/startup-flow.drawio) · [Mermaid](diagrams/startup-flow.mmd)

该图对应 main.py 的正常启动与关闭主路径。配置、模型客户端和 RAG 全局对象可能在导入链中提前构造；进入 lifespan 后依次检查数据库、初始化 Checkpointer、编译 Graph、保存 app.state.agent 并提供服务。退出时依次关闭 RAG、SQLAlchemy 连接池和 Checkpointer 连接池；初始化异常时的资源恢复见 M10。

### 8.5 打开与编辑

- 直接查看：在 VS Code 或浏览器中打开 SVG；PNG 适合插入 Word、PPT 或其他文档。
- 编辑节点和连线：使用支持 draw.io 的编辑器打开对应 .drawio 文件。
- 修改流程源码：编辑 .mmd 文件；SVG、PNG、draw.io 是本次导出的版本，修改一种格式后需同步其他格式。
- 图中的橙色表示当前占位功能或需完善的一致性保护，功能状态仍按第 1 节及第 9 节核对。

## 9. 必须完善的内容与验收标准

以下内容属于实现现有页面承诺、保证核心调用正确所需的工作。P0 为多用户使用或核心演示前的阻断项；P1 为稳定交付前必须完成的项。

| 编号 / 优先级 | 当前依据与问题 | 必须完成的工作 | 验收标准 |
| --- | --- | --- | --- |
| M01 / P0 | Ollama 不可连接、Milvus 无集合、父块为空 | 启动模型服务，完成条款入库，验证混合检索与重排 | 每个计划支持的产品均有知识块；典型条款问题能返回对应产品章节，模型失败有明确提示 |
| M02 / P0 | `auth.ts` 固定用户 ID 1；后端信任客户端的 `x-user-id` | 实现服务端登录和身份依赖，从可信凭据解析用户 ID，所有会话与业务资源统一授权 | 未登录被拒绝；用户 A 不能通过伪造请求头读写用户 B 的会话与方案 |
| M03 / P0 | 前端支持方案确认、`decision`、方案查询及投保状态请求；后端无对应实现 | 补齐方案与方案项的 Service/Repository/API、确认与拒绝恢复、模拟投保结果保存 | 从咨询形成方案，确认后保存，跳转投保演示后能更新方案项和演示保单；刷新页面后结果仍存在 |
| M04 / P0 | 前端期待 `additional_info`、引用与 `interrupt`；后端只发文本与结束事件 | 定义并实现统一 SSE 协议，支持结构化产品、引用、确认、错误与结束事件；历史接口保存并返回对应信息 | 实时回答与刷新后的历史内容一致；确认请求不因缺少 `message` 返回 422；错误后前端结束加载状态 |
| M05 / P1 | 分页未筛选上架状态；候选查询参数缺少完整范围限制；响应字符串字段与 ORM 可空字段存在差异 | 统一列表、分页、工具查询的筛选规则、预算边界、分类和数量约束，统一 nullable 字段 Schema | 下架产品不进入展示结果；分页总数准确；非法数量被拒绝；合法空图片/描述不造成 500 |
| M06 / P1 | 入库先删除并写入 Milvus，再提交 PostgreSQL；检索回查可能得到缺失父块 | 引入入库版本和发布状态，补齐失败补偿、重试、空块检查；检索过滤缺失父块并记录错误 | 模拟任一步骤失败后，已发布知识仍可用；重复入库无重复块；工具不会对 `None` 访问属性 |
| M07 / P1 | 父块正文经 LLM 整理后入库；工具只返回章节与正文文本 | 保存原文、整理结果和版本关系，增加数字/责任条款一致性核验；输出稳定引用 ID、文件名和章节 | 答案中的引用可定位到原文件及对应章节，整理过程不会静默修改关键内容 |
| M08 / P1 | 发送消息不更新 `chat_threads.updated_at`；删除消息状态与删除会话行分属不同连接/事务 | 聊天成功后更新会话活动时间；为跨事务删除增加可重试或补偿机制，统一 UUID 表达 | 最近聊天会话排在前面；删除失败可恢复或重试；成功删除后元数据和消息均不可访问 |
| M09 / P1 | 理赔节点固定回复“尚未完成”；人工节点没有工单动作 | 完成演示理赔查询/材料说明与人工工单流程，将操作结果持久化，并实现用户归属校验 | 理赔结果来自当前用户数据；转人工返回可查询的工单标识，不能只显示已转交文字 |
| M10 / P1 | 在线导入 RAG 包会同时创建入库相关资源；健康接口只返回固定状态 | 分离在线检索与离线解析初始化，明确启动资源归属；增加数据库、检索和模型 readiness 检查及超时处理 | 非必要服务失败不拖垮产品浏览；初始化失败后资源被清理；健康结果能解释 RAG 不可用原因 |
| M11 / P1 | 结构由首次启动 SQL 创建，未发现版本化迁移及自动化测试配置 | 增加版本化数据库迁移和核心集成测试，维护不含真实密钥的环境模板与配置脱敏 | 已有数据可完成升级；分页、越权、会话 CRUD、SSE、检索与失败补偿有可重复检查；配置输出不泄露 Key |
| M12 / P1 | 本次已修正 README 的旧入口说明；查询历史与改名路由函数重名，部分类型与前端错误文案仍不一致 | 持续同步文档与 OpenAPI、清理重复函数命名和过期注释、完善前端错误文案与接口类型 | 按文档从本机启动成功；所有公开入口都有对应接口或清楚的完成状态，错误能帮助定位问题 |

M03 和 M09 的验收范围为本项目的演示业务闭环。真实承保、真实支付及保险公司生产接口接入属于后续迭代。

## 10. 未来迭代路线

按先闭环、再扩展的顺序推进。上一节的必做项先完成，后续迭代才有可验证的基础。

| 阶段 | 目标 | 主要内容 | 进入下一阶段的条件 |
| --- | --- | --- | --- |
| 阶段 A：核心交付 | 跑通已有产品、会话、聊天和演示投保入口 | 完成 M01—M12，固化本地启动与验收用例 | 必做项全部通过 |
| 阶段 B：后台管理 | 减少直接改数据库和跑脚本的操作 | 产品上下架、条款上传、入库任务进度、失败重试、版本回滚 | 业务人员可完成一次产品及条款更新 |
| 阶段 C：顾问质量 | 让推荐与检索可评估 | 需求画像、可解释推荐、引用质量评估、检索评测集、模型与提示词版本对比 | 质量和成本指标可持续比较 |
| 阶段 D：完整保险业务 | 从教学演示接入真实业务流程 | 保费试算、保险公司适配器、承保与支付状态机、回调幂等、真实理赔与客服协作 | 外部接口联调及失败恢复验收通过 |
| 阶段 E：规模与运行保障 | 支持更多文档和并发会话 | 后台任务队列、限流、断连取消、链路追踪、成本统计、数据备份与恢复演练 | 在明确负载下达到约定延迟和恢复目标 |

当前无需为项目额外引入远程服务器。后续按需求决定是否引入缓存、队列或其他基础设施，并继续沿用独立项目名、网络和数据卷的隔离方式。

## 11. 本机验收入口

以下均为只读检查，可在数据服务和后端启动后运行：

```powershell
Invoke-RestMethod http://127.0.0.1:8008/health
Invoke-RestMethod http://127.0.0.1:8008/api/v1/products
Invoke-RestMethod 'http://127.0.0.1:8008/api/v1/products/list_total?page=2&page_size=5'
Invoke-RestMethod -Headers @{'x-user-id'='1'} http://127.0.0.1:8008/api/v1/chat-threads
curl.exe --noproxy '*' http://127.0.0.1:11434/api/tags
```

分页检查还应覆盖首页、末页、超出末页、没有匹配记录及非法页码。会话写入、SSE 断流、方案确认和 RAG 问答需在完成相应必做项后纳入集成验收，不应以首页可打开或健康接口 200 代替业务通过。

## 12. 阅读代码的建议顺序

1. [main.py](../agent-service/app/main.py)：先理解启动、关闭和路由注册。
2. [product](../agent-service/app/modules/product)：学习完整的 Router → Service → Repository → SQL 分层。
3. [chat_thread](../agent-service/app/modules/chat_thread)：理解事务、用户归属与 Checkpointer 历史的关联。
4. [chat/service.py](../agent-service/app/modules/chat/service.py)：理解请求如何进入 Graph 并转换成 SSE。
5. [agents/orchestrator.py](../agent-service/app/agents/orchestrator.py) 与 [tools.py](../agent-service/app/agents/tools.py)：理解意图分支和工具如何复用业务层。
6. [rag/pipeline.py](../agent-service/app/rag/pipeline.py) 与 [rag/retriever.py](../agent-service/app/rag/retriever.py)：对照父子块的写入和读取流程。
7. [frontend/src/api.ts](../frontend/src/api.ts) 与 [AdvisorPage.tsx](../frontend/src/AdvisorPage.tsx)：核对前端请求、事件消费及历史恢复。

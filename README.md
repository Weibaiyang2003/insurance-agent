# 安心保本地运行与项目隔离

本项目使用 **本机 Python 3.12 后端 + 本机 Vite 前端 + Docker 数据服务 + 本机 Ollama**。Docker Compose 项目名固定为 `insurance-local`。

当前 `main.py` 已启用完整应用生命周期，以及产品、会话和聊天路由，健康接口为 `/health`。架构、功能状态、完整启动步骤、流程图、必须完善项及迭代计划见 **[项目架构与运行说明](docs/PROJECT_GUIDE.md)**（2026-11-24 核对）。

## 历史环境验证结果（2026-11-23）

- PostgreSQL、etcd、MinIO、Milvus 四个容器均已启动并通过健康检查。
- PostgreSQL 已初始化 12 个演示产品，后端连接池及 Checkpointer 初始化通过。
- 本项目的 Milvus 3.0.0 已通过 `127.0.0.1:19531` 连接验证，当前尚未执行条款知识库入库。
- ARK 基础调用、意图路由结构化输出以及 DashScope 重排接口均已验证。
- 前端生产构建、前端页面、练习健康接口和前端代理配置均已验证。
- 原有 10 个容器的镜像、端口和数据挂载经比对未发生修改。
- Ollama 程序和模型文件已经就绪；本机模型服务仍需按下文命令启动。

## 访问地址

| 服务 | 本机地址 | 说明 |
| --- | --- | --- |
| 前端 | http://127.0.0.1:5175 | Vite，端口占用时直接报错 |
| 后端 | http://127.0.0.1:8008 | FastAPI |
| 接口文档 | http://127.0.0.1:8008/docs | Swagger |
| 健康接口 | http://127.0.0.1:8008/health | 当前启用，返回进程健康状态 |
| PostgreSQL | `127.0.0.1:5433` | 数据库 `insurance` |
| Milvus | `127.0.0.1:19531` | 容器内端口仍为 19530 |
| Milvus 健康检查 | http://127.0.0.1:19091/healthz | 容器内端口 9091 |
| MinIO API | `127.0.0.1:19000` | Milvus 对象存储 |
| MinIO 控制台 | http://127.0.0.1:19001 | 账号密码见 `deploy/.env` |
| Ollama | http://127.0.0.1:11434 | 复用本机已安装的模型服务 |
| Attu（按需启动） | http://127.0.0.1:13000 | `tools` profile，不随基础服务启动 |

## 镜像复用与资源隔离

本项目复用本机已有的兼容镜像，创建自己的容器、网络和数据卷：

| 服务 | 配置镜像 | 复用情况 |
| --- | --- | --- |
| PostgreSQL | `postgres:16` | 复用已有镜像 |
| etcd | `quay.io/coreos/etcd:v3.5.18` | 复用已有镜像 |
| MinIO | `minio/minio:RELEASE.2024-05-28T17-19-04Z` | 复用已有镜像 |
| Milvus | `milvusdb/milvus:v3.0.0` | 当前项目单独准备的版本 |
| Attu | `zilliz/attu:v3.0.0-beta.6` | 可选，首次使用时准备 |

原有 Milvus 2.5 镜像继续供原项目使用。当前代码使用服务端模型重排，相关功能见 [Milvus DashScope Ranker 文档](https://blog.milvus.io/docs/dashscope-ranker.md)。本项目保留与 PyMilvus 3.x 配套的 Milvus 3.0。

Compose 设置 `pull_policy: missing`，已有相同标签的镜像直接复用。镜像层由 Docker 共享；容器写入和业务数据分别保存。

本项目资源名称如下：

- 容器：`insurance-local-postgres-1`、`insurance-local-etcd-1`、`insurance-local-minio-1`、`insurance-local-milvus-1`。
- 网络：`insurance-local_insurance-net`。
- 数据卷：`insurance-local_postgres_data`、`insurance-local_etcd_data`、`insurance-local_minio_data`、`insurance-local_milvus_data`。
- 可选 Attu 数据卷：`insurance-local_attu-data`。

所有宿主机端口绑定 `127.0.0.1`。端口选择同时避开了其他项目运行中及已停止容器声明的端口，便于之后同时启动其他项目。容器之间使用本项目网络内的 `etcd`、`minio`、`milvus` 服务名。

## 配置文件

| 文件 | 用途 |
| --- | --- |
| `agent-service/.env` | 后端、模型接口、数据库、RAG、CORS |
| `frontend/.env` | 前端监听地址与后端代理 |
| `deploy/.env` | Docker 镜像、端口、数据库及 MinIO 凭据 |
| `deploy/docker-compose.yml` | 本项目独立的数据服务 |
| `deploy/milvus/user.yaml` | Milvus 使用的 DashScope 重排 Key 和地址 |
| `agent-service/.python-version` | 固定默认 Python 3.12 |

数据库名、用户名和密码已在后端与 Docker 配置间对齐。`DatabaseSettings` 会把 `DB_NAME` 写入连接 URL，无需额外设置 `PGDATABASE`。

### 后端核心配置

```dotenv
APP_HOST=127.0.0.1
APP_PORT=8008
APP_CORS_ORIGINS=["http://127.0.0.1:5175","http://localhost:5175"]
DB_HOST=127.0.0.1
DB_PORT=5433
DB_NAME=insurance
DB_USER=admin
DB_PASSWORD=admin123
DB_ECHO=false
MILVUS_HOST=127.0.0.1
MILVUS_PORT=19531
MILVUS_COLLECTION=insurance_collection
OLLAMA_BASE_URL=http://127.0.0.1:11434
EMBEDDING_MODEL=qwen3-embedding:0.6b
EMBEDDING_DIMENSIONS=1024
```

密码和 API 凭据保留在本地配置文件中。修改数据库密码时，同步修改后端 `DB_PASSWORD` 和 Docker `POSTGRES_PASSWORD`；已有 PostgreSQL 数据卷的数据库密码需要在数据库内同步变更，修改环境变量不会自动修改已有账户。

当前本地 PostgreSQL 连接信息：地址 `127.0.0.1`，端口 `5433`，数据库 `insurance`，用户名 `admin`，密码 `admin123`。已将现有数据库角色改名并更新密码，原有数据及权限保留。修改账号后，重启每个已经打开的 Notebook 内核和正在使用数据库的后端进程，让连接池读取新凭据；数据库客户端中保存的连接也使用新账号和密码。

### ARK 模型接口

后端沿用你已有的模型名和凭据，通过 OpenAI 兼容客户端连接 ARK：

```dotenv
LLM_PROVIDER=openai
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
MODEL=deepseek-v4-1-flash-260910
```

Key 可使用现有的 `API_KEY` 或 `ARK_API_KEY`。配置类也兼容 `LLM_API_KEY`、`DEEPSEEK_API_KEY`；多个 Key 同时存在时优先级为 `LLM_API_KEY`、`API_KEY`、`ARK_API_KEY`、`DEEPSEEK_API_KEY`。模型名优先读取 `CHAT_MODEL`，其次读取 `MODEL`。

意图路由、闲聊、保险顾问和 RAG 入库统一读取这组配置，不再单独写死模型名。ARK 接口地址参见 [官方接入文档](https://docs.volcengine.com/docs/ark/quick-start?lang=en)。

### RAG 凭据

- `MINERU_TOKEN`：用于条款 PDF 解析。
- `DASHSCOPE_API_KEY`、`DASHSCOPE_BASE_URL`：保留现有配置。
- Milvus 的 `user.yaml` 已复用后端的 DashScope Key，并配置对应的重排地址。

Milvus 在容器内直接调用重排接口。以后更换 DashScope Key 时，同步修改后端 `.env` 和 `deploy/milvus/user.yaml`，然后仅重启本项目 Milvus。

### 前端配置

```dotenv
VITE_DEV_HOST=127.0.0.1
VITE_DEV_PORT=5175
VITE_BACKEND_HOST=127.0.0.1
VITE_BACKEND_PORT=8008
```

浏览器请求 `/api/v1/...`，Vite 将 `/api` 原样代理至本项目后端。`VITE_*` 中只放公开的前端配置。

## 启动顺序

### 1. Docker 数据服务

先打开 Docker Desktop，使用 Linux 容器引擎。在项目根目录执行：

```powershell
Set-Location D:\insurance

docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml config --quiet

docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml up -d --wait --wait-timeout 300
```

默认启动 PostgreSQL、etcd、MinIO、Milvus。首次新建的 PostgreSQL 数据卷会执行 `deploy/postgres/init/` 下的两份 SQL，创建业务表、12 个演示产品及 Agent 表；后端初始化 Checkpointer 时会创建相应检查点表。

如果镜像下载发生 `unexpected EOF`，重试上面的启动命令即可继续使用已缓存的镜像层。

### 2. Ollama

程序位置为 `D:\Ollama`，模型存储目录为 `D:\OllamaModels`，项目模型 `qwen3-embedding:0.6b` 已下载。

确认 Ollama 应用正在运行。也可以在独立 PowerShell 终端启动服务：

```powershell
ollama serve
在另一个终端可以进行测试
ollama run qwen3-embedding:0.6b "你好"
```

已有服务监听 `11434` 时直接使用现有服务。检查：

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/version
& "D:\Ollama\ollama.exe" list
```

### 3. 本机后端

项目环境已经使用 Python 3.12.14。首次在新环境安装依赖时执行 `uv sync --frozen --python 3.12`，日常启动：

```powershell
Set-Location D:\insurance\agent-service
uv run --frozen python -X utf8 -m app.main
```

`-X utf8` 避免 Windows 默认 GBK 编码无法输出日志中的 Unicode 字符。项目入口负责 Windows psycopg 所需的 Selector 事件循环。

Notebook 选择 **Insurance Agent (Python 3.12)**，解释器为 `D:\insurance\agent-service\.venv\Scripts\python.exe`。

Notebook 默认以所在目录运行。项目虚拟环境的 `.venv\Lib\site-packages\insurance_local.pth` 已加入后端根目录，直接选择这个 `.venv` 内核也能导入 `app`，并保留各 Notebook 原有的相对文件路径。新增此配置后，已打开的 Notebook 需重启内核，再从第一个单元格运行。

如果删除并重建 `.venv`，该导入路径配置也会被删除；此时选择已注册的 **Insurance Agent (Python 3.12)** 内核，它通过 `PYTHONPATH` 提供相同的后端导入路径。

### 4. 本机前端

首次在新环境安装依赖时执行 `npm.cmd ci`，日常启动：

```powershell
Set-Location D:\insurance\frontend
npm.cmd run dev
```

访问 http://127.0.0.1:5175。若该地址已经是本项目的 Vite 服务，可直接使用；配置已开启 `strictPort`，不会悄悄改用其他端口。

## 验证

```powershell
Invoke-RestMethod http://127.0.0.1:8008/health
```

当前应返回 `status: ok`。产品、会话和聊天路由均已注册；产品列表 `/api/v1/products` 返回数组，分页接口 `/api/v1/products/list_total` 返回分页对象。数据库已经初始化 12 个演示产品；当前前端登录为固定用户 ID 1 的演示登录。完整功能状态和必须完善的内容见 [项目架构与运行说明](docs/PROJECT_GUIDE.md)。

Notebook 已经导入过 `settings` 或数据库连接池时，修改 `.env` 后重启对应内核，再运行相关单元格，以加载新端口和连接地址。

Docker 状态与日志：

```powershell
Set-Location D:\insurance
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml ps
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml logs --tail 100
```

## 条款知识库入库

数据库初始化只创建业务表和演示数据。首次条款检索前，需要将 `agent-service/data/raw/kb/` 下的 PDF 解析入库：

```powershell
Set-Location D:\insurance\agent-service
uv run --frozen python -X utf8 -m scripts.ingest_rag
```

此过程调用 MinerU 和 ARK 云端服务，通过 Ollama 生成向量，将父块写入本项目 PostgreSQL、子块写入本项目 Milvus。运行前确认凭据、服务网络与用量额度可用。脚本按产品替换已有知识块，重复执行会重新解析并调用模型。

产品、会话管理及聊天路由已经启用。方案管理与投保页面还缺少相应后端业务接口，理赔和转人工节点目前仅返回固定文字；这些部分尚未形成业务闭环。

## 按需管理

Attu 为可选管理工具，显式指定服务时才启动：

```powershell
Set-Location D:\insurance
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml up -d attu
```

仅重启本项目 Milvus：

```powershell
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml restart milvus
```

仅停止本项目数据服务：

```powershell
docker compose --env-file .\deploy\.env -p insurance-local -f .\deploy\docker-compose.yml stop
```

所有管理命令都使用 `-p insurance-local` 和本项目 Compose 文件，作用范围限定在本项目。`stop` 保留容器和数据；不带 `-v` 的 `down` 保留数据卷。

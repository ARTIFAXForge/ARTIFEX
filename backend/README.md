# ARTIFEX Backend

ARTIFEX 后端服务基于 FastAPI 构建，负责多源岗位数据导入、岗位与技能信息抽取、知识图谱构建、岗位演化分析、能力匹配与推荐等功能。

项目使用 `uv` 管理 Python 版本、虚拟环境和依赖。

## 技术栈

* Python：`>=3.12,<3.15`
* 包管理与环境管理：uv
* Web 框架：FastAPI
* ASGI 服务：Uvicorn
* 数据库：PostgreSQL
* 图数据库：Neo4j
* LLM 接口：OpenAI 兼容接口
* 依赖注入：Dishka
* ORM：SQLAlchemy
* 数据校验与配置：Pydantic
* 数据库迁移：Alembic
* 测试框架：Pytest
* 日志：Loguru（配置与持久化方案见[日志持久化设计](../docs/deployment/logging.md)）

推荐使用 Python 3.12 作为开发和部署基线，以保证当前依赖生态、CI、Docker 和生产环境的一致性。

## 环境要求

开始前请确保本地已经安装以下软件：

* Python 3.12
* uv
* PostgreSQL
* Neo4j

检查 Python 和 uv 是否安装成功：

```bash
python --version
uv --version
```

安装 uv：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## 初始化项目

进入后端目录：

```bash
cd backend
```

根据 `pyproject.toml` 创建虚拟环境并安装依赖：

```bash
uv sync
```

如需安装开发依赖：

```bash
uv sync --group dev
```

## 环境变量配置

复制环境变量示例文件：

```bash
cp .env.example .env
```

然后编辑 `.env`，填写本地开发环境所需的配置信息：

```dotenv
# LLM
ARTIFEX_LLM_BASE_URL=https://api.deepseek.com
ARTIFEX_LLM_API_KEY=your_llm_api_key
ARTIFEX_LLM_MODEL=deepseek-v4-flash
ARTIFEX_LLM_TIMEOUT_SECONDS=60
ARTIFEX_LLM_MAX_RETRIES=2
ARTIFEX_LLM_TEMPERATURE=0.0
ARTIFEX_LLM_THINKING_ENABLED=
ARTIFEX_LLM_HEALTH_CACHE_TTL_SECONDS=300
ARTIFEX_LLM_HEALTH_ERROR_CACHE_TTL_SECONDS=30

# Import worker
ARTIFEX_EXTRACTION_TASK_CONCURRENCY=200
ARTIFEX_LLM_CONCURRENCY=50
ARTIFEX_DB_OPERATION_CONCURRENCY=10
ARTIFEX_IMPORT_WORKER_POLL_INTERVAL_SECONDS=1
ARTIFEX_EXTRACTION_LEASE_SECONDS=900
ARTIFEX_EXTRACTION_LEASE_RENEW_INTERVAL_SECONDS=60

# Import task completion -> automatic skill resolution
ARTIFEX_SKILL_RESOLUTION_POLL_INTERVAL_SECONDS=1
ARTIFEX_SKILL_RESOLUTION_EVENT_BATCH_SIZE=1000
ARTIFEX_SKILL_RESOLUTION_MAX_RETRIES=10
ARTIFEX_SKILL_RESOLUTION_RETRY_BASE_SECONDS=5
ARTIFEX_SKILL_RESOLUTION_RETRY_MAX_SECONDS=300

# PostgreSQL Outbox -> Neo4j
ARTIFEX_GRAPH_SYNC_POLL_INTERVAL_SECONDS=1
ARTIFEX_GRAPH_SYNC_MAX_RETRIES=10
ARTIFEX_GRAPH_SYNC_RETRY_BASE_SECONDS=2
ARTIFEX_GRAPH_SYNC_RETRY_MAX_SECONDS=300

# Neo4j
ARTIFEX_NEO4J_URI=bolt://localhost:7687
ARTIFEX_NEO4J_USER=neo4j
ARTIFEX_NEO4J_PASSWORD=your_neo4j_password
ARTIFEX_NEO4J_DB=neo4j

# PostgreSQL
ARTIFEX_POSTGRES_HOST=localhost
ARTIFEX_POSTGRES_PORT=5432
ARTIFEX_POSTGRES_USER=artifex
ARTIFEX_POSTGRES_PASSWORD=your_postgres_password
ARTIFEX_POSTGRES_DB=artifex
ARTIFEX_POSTGRES_POOL_SIZE=10
ARTIFEX_POSTGRES_MAX_OVERFLOW=5
ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS=30
ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS=1800
```

### LLM 配置

| 环境变量                          | 说明                    | 示例                         |
| ----------------------------- | --------------------- | -------------------------- |
| `ARTIFEX_LLM_BASE_URL`        | OpenAI 兼容服务的 API 基础地址 | `https://api.deepseek.com` |
| `ARTIFEX_LLM_API_KEY`         | LLM 服务的 API Key       | `your_llm_api_key`         |
| `ARTIFEX_LLM_MODEL`           | 调用的模型名称               | `deepseek-v4-flash`        |
| `ARTIFEX_LLM_TIMEOUT_SECONDS` | 单次请求超时时间，单位为秒         | `60`                       |
| `ARTIFEX_LLM_MAX_RETRIES`     | 请求失败后的最大重试次数          | `2`                        |
| `ARTIFEX_LLM_TEMPERATURE`     | 模型生成温度                | `0.0`                      |
| `ARTIFEX_LLM_THINKING_ENABLED` | 可选的模型思考模式开关；留空时使用服务默认值 | 留空 |
| `ARTIFEX_LLM_HEALTH_CACHE_TTL_SECONDS` | LLM 健康检查成功结果缓存秒数 | `300` |
| `ARTIFEX_LLM_HEALTH_ERROR_CACHE_TTL_SECONDS` | LLM 健康检查失败结果缓存秒数 | `30` |

项目通过 OpenAI 兼容接口访问大语言模型，因此也可以替换为其他支持兼容 API 的服务。
`GET /api/v1/health/dependencies` 会真实检查 LLM，但会按上述窗口缓存结果，并对
缓存过期后的并发探针做单次合并，避免常规健康检查反复消耗 Token。

#### 自动选择 LLM 后端

运行时会根据 `ARTIFEX_LLM_BASE_URL` 的 hostname 自动选择 Provider 和模型
profile，无需新增 `ARTIFEX_LLM_BACKEND`。目前识别：

| 后端 | 自动识别的基础地址 | 模型名示例 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com` | `deepseek-v4-flash` |
| 阿里云百炼 | `dashscope*.aliyuncs.com`、`*.maas.aliyuncs.com` | `qwen3.5-plus` |
| Kimi / Moonshot | `https://api.moonshot.ai/v1` | `kimi-k2.6` |
| 智谱 / Z.AI | `https://open.bigmodel.cn/api/paas/v4`、`https://api.z.ai/api/paas/v4` | `glm-5.2` |
| OpenRouter | `https://openrouter.ai/api/v1` | `qwen/qwen3.5-32b` |
| SiliconFlow | `https://api.siliconflow.cn/v1`、`https://api.siliconflow.com/v1` | `Qwen/Qwen3.5-32B` |
| Together AI | `https://api.together.ai/v1`（兼容旧域名 `api.together.xyz`） | `Qwen/Qwen3.5-32B` |
| Fireworks AI | `https://api.fireworks.ai/inference/v1` | `accounts/fireworks/models/qwen3-235b-a22b` |
| Nebius AI Studio | `https://api.studio.nebius.com/v1` | `Qwen/Qwen3-235B-A22B` |
| SambaNova | `https://api.sambanova.ai/v1` | `Qwen3-235B` |
| Ollama | `http://localhost:11434/v1`、Docker 主机 `ollama`、`*.ollama.com` | `qwen3.5:9b` |

这些后端会保留各自的模型族 profile，并让岗位抽取优先走提示式 JSON，再由
`JobExtractionResult` 做严格校验和重试，从而避免把所有服务都假设成支持
OpenAI 的强制工具调用。Kimi K2.5/K2.6/K2.7/K3 的固定温度不会被
`ARTIFEX_LLM_TEMPERATURE=0` 覆盖；GLM 在温度为 `0` 时也会省略该参数，让
服务使用合法默认值。`ARTIFEX_LLM_THINKING_ENABLED` 会分别映射为百炼的
`enable_thinking`、SiliconFlow 支持模型的 `enable_thinking`、Together 的
`reasoning.enabled`、OpenRouter/Ollama/Z.AI 的统一 thinking 设置，以及其他
兼容服务的 `thinking.type`。Kimi K2.7、Kimi K3 和 SiliconFlow 上的
DeepSeek R1 这类不可关闭思考的模型不会收到服务会拒绝的禁用参数。

未命中的地址仍使用通用 OpenAI 兼容 Provider。因此 One API、LiteLLM 和企业
自建网关无需登记域名即可继续使用；此时项目无法从任意自定义域名可靠推断其
上游厂商。自动选择只针对当前配置的单个后端，不提供多后端负载均衡或故障转移。

#### 使用 Qwen 抽取

阿里云百炼的 Qwen 使用 OpenAI 兼容 Chat Completions 接口，例如：

```dotenv
ARTIFEX_LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
ARTIFEX_LLM_API_KEY=your_dashscope_api_key
ARTIFEX_LLM_MODEL=qwen3.5-plus
ARTIFEX_LLM_THINKING_ENABLED=false
```

运行时会识别百炼中国站、国际站、美国站及工作空间地域域名，并使用
Alibaba/Qwen 兼容 profile。Qwen 的结构化抽取走提示式 JSON 输出，再由生产
`JobExtractionResult` 契约校验；这可避开 DashScope 不支持
`tool_choice="required"` 的差异，同时保留字段、Evidence 引用和重试校验。
通过其他 OpenAI 兼容网关调用 Qwen 时，模型名需保留 `qwen` 或 `qwq` 前缀，
例如 `Qwen/Qwen3-32B`，以便自动启用同一兼容 profile。

### 导入 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_EXTRACTION_TASK_CONCURRENCY` | 同时处于调度流程中的岗位明细上限 | `200` |
| `ARTIFEX_LLM_CONCURRENCY` | 实际远程 LLM 请求上限 | `50` |
| `ARTIFEX_DB_OPERATION_CONCURRENCY` | 短生命周期 PostgreSQL 操作上限 | `10` |
| `ARTIFEX_IMPORT_WORKER_POLL_INTERVAL_SECONDS` | 无可处理任务时的轮询间隔，单位为秒 | `1` |
| `ARTIFEX_EXTRACTION_LEASE_SECONDS` | 任务和明细租约时长，单位为秒 | `900` |
| `ARTIFEX_EXTRACTION_LEASE_RENEW_INTERVAL_SECONDS` | 独立短事务续租间隔，必须小于租约时长 | `60` |

Worker 将每条 JD 拆成“短事务领取和读取 → 关闭 Session 后调用 LLM → 新建
Session 幂等保存”三个阶段。任务调度、LLM 请求和数据库操作分别限流，因此把调度
并发提高到 200 不会产生 200 个长期数据库连接。`ARTIFEX_IMPORT_WORKER_CONCURRENCY`
和 `ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS` 仍作为旧部署的兼容别名，但新部署
应使用上表中的新名称。数据库操作并发不能大于
`ARTIFEX_POSTGRES_POOL_SIZE + ARTIFEX_POSTGRES_MAX_OVERFLOW`；建议不超过常驻池大小，
为 HTTP 请求和其他后台操作保留溢出连接。

任务与明细都使用 `locked_by`、`locked_until` 和 `attempt_count` 标识租约。长调用
通过独立短事务续租；Worker 崩溃后，其他实例只能领取已过期租约。结果保存会校验
租约所有者，并在短保存事务中对 extraction fingerprint 加 advisory lock、复查已有
成功结果；数据库部分唯一索引继续保证同一 fingerprint 只有一条成功结果。

Worker 日志会携带 `task_id`、`job_id`、`worker_id`、`attempt_count`，并记录活跃任务、
LLM 等待/执行数量、数据库调度与连接等待、连接池状态、读取/LLM/保存/总耗时，以及
领取失败、租约丢失和重试计数；不会输出完整 JD 或 API Key。

导入失败可通过 `GET /api/v1/imports/{task_id}/items?status=failed` 分页查询；`POST /api/v1/imports/{task_id}/retry-failed` 会基于终态任务创建一个只包含可重试失败条目的新任务，并保留原任务及其历史结果。

### 技能解析 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_SKILL_RESOLUTION_POLL_INTERVAL_SECONDS` | 没有待处理解析事件时的兜底轮询间隔 | `1` |
| `ARTIFEX_SKILL_RESOLUTION_EVENT_BATCH_SIZE` | 一轮合并共同消费的 task 结束事件上限 | `1000` |
| `ARTIFEX_SKILL_RESOLUTION_MAX_RETRIES` | 解析请求进入 `failed` 前的最大尝试次数 | `10` |
| `ARTIFEX_SKILL_RESOLUTION_RETRY_BASE_SECONDS` | 失败指数退避的初始秒数 | `5` |
| `ARTIFEX_SKILL_RESOLUTION_RETRY_MAX_SECONDS` | 单次退避上限秒数 | `300` |

每个导入 task 首次进入 `succeeded` 或 `failed` 时，会在同一 PostgreSQL
事务中写入 `skill.resolution.requested` Outbox 事件；事务提交后立即唤醒技能解析
Worker，轮询则负责进程崩溃后的持久化补偿。多个已结束 task 会合并为一次全局
解析；解析运行期间结束的新 task 保持 `pending`，当前轮完成后自动补跑。
滚动发布该版本时应先退出旧版应用实例，再启动新版实例，避免旧版 Graph Worker
把新增事件类型当作未知图事件消费。

### 图同步 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_GRAPH_SYNC_POLL_INTERVAL_SECONDS` | 没有待处理 Outbox 事件时的轮询间隔 | `1` |
| `ARTIFEX_GRAPH_SYNC_MAX_RETRIES` | 单个事件进入 `failed` 前的最大尝试次数 | `10` |
| `ARTIFEX_GRAPH_SYNC_RETRY_BASE_SECONDS` | 指数退避的初始秒数 | `2` |
| `ARTIFEX_GRAPH_SYNC_RETRY_MAX_SECONDS` | 单次退避上限秒数 | `300` |

应用启动时会同时启动导入 Worker、技能解析 Worker 和图同步 Worker。岗位发布请求只在同一个
PostgreSQL 事务中更新岗位并写入 `outbox_events`；图同步 Worker 随后执行幂等
Neo4j 投影。它不是请求内的跨库两次提交，因此 Neo4j 暂时不可用时不会回滚已经
成功发布的 PostgreSQL 事实数据。

### Neo4j 配置

| 环境变量                     | 说明              | 示例                      |
| ------------------------ | --------------- | ----------------------- |
| `ARTIFEX_NEO4J_URI`      | Neo4j Bolt 连接地址 | `bolt://localhost:7687` |
| `ARTIFEX_NEO4J_USER`     | Neo4j 用户名       | `neo4j`                 |
| `ARTIFEX_NEO4J_PASSWORD` | Neo4j 密码        | `your_neo4j_password`   |
| `ARTIFEX_NEO4J_DB`       | Neo4j 数据库名称     | `neo4j`                 |

Neo4j 主要用于存储岗位、技能、行业及其关联关系，并支持知识图谱查询和演化分析。

### 运行环境保护

| 环境变量 | 说明 | 示例 |
|---|---|---|
| `ARTIFEX_ENV` | 维护工具的环境保护标识 | `development` |

当 `ARTIFEX_ENV` 为 `production` 或 `prod` 时，PostgreSQL 清库和 Neo4j 清图工具
都会拒绝执行。该保护不能替代备份、权限隔离和目标数据库核验。

### PostgreSQL 配置

| 环境变量                        | 说明               | 示例                       |
| --------------------------- | ---------------- | ------------------------ |
| `ARTIFEX_POSTGRES_HOST`     | PostgreSQL 主机地址  | `localhost`              |
| `ARTIFEX_POSTGRES_PORT`     | PostgreSQL 端口    | `5432`                   |
| `ARTIFEX_POSTGRES_USER`     | PostgreSQL 用户名   | `artifex`                |
| `ARTIFEX_POSTGRES_PASSWORD` | PostgreSQL 密码    | `your_postgres_password` |
| `ARTIFEX_POSTGRES_DB`       | PostgreSQL 数据库名称 | `artifex`                |
| `ARTIFEX_POSTGRES_POOL_SIZE` | 常驻连接池大小 | `10` |
| `ARTIFEX_POSTGRES_MAX_OVERFLOW` | 连接池临时溢出上限 | `5` |
| `ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS` | 等待连接超时秒数 | `30` |
| `ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS` | 连接回收周期秒数 | `1800` |

PostgreSQL 用于存储数据源、导入任务、原始岗位数据、结构化岗位信息、技能信息、评估记录和审计日志等事务型数据。

> `.env` 文件包含数据库密码和 API Key，已经被 Git 忽略。不要将真实的 `.env` 文件、密码或 API Key 提交到代码仓库。

## 准备 PostgreSQL

确保 PostgreSQL 服务已经启动，并创建项目所需的用户和数据库。

进入 PostgreSQL：

```bash
psql postgres
```

创建用户：

```sql
CREATE USER artifex WITH PASSWORD 'your_postgres_password';
```

创建数据库：

```sql
CREATE DATABASE artifex OWNER artifex;
```

退出 PostgreSQL：

```sql
\q
```

确保 `.env` 中的 PostgreSQL 用户名、密码和数据库名称与实际配置一致。

## 准备 Neo4j

启动 Neo4j 服务后，确认 Bolt 服务可通过以下地址访问：

```text
bolt://localhost:7687
```

Neo4j Browser 默认通常可以通过以下地址访问：

```text
http://localhost:7474
```

首次登录时，请根据 Neo4j 提示设置密码，并将密码填写到：

```dotenv
ARTIFEX_NEO4J_PASSWORD=your_neo4j_password
```

初始化 Neo4j schema：

```bash
uv run python tools/neo4j_migrate.py heads
uv run python tools/neo4j_migrate.py current
uv run python tools/neo4j_migrate.py upgrade head
uv run python tools/neo4j_migrate.py check
```

应用不会在启动时自动升级 Neo4j。首次运行和拉取新的 Neo4j migration 后，必须先
手动执行 `upgrade head`。完整的 migration、回退和清图说明见
`../database/neo4j/README.md`。

## 启动开发服务器

在 `backend` 目录下运行：

```bash
uv run uvicorn artifex.main:app --reload
```

## Label Studio 审核闭环

Label Studio 使用仓库根目录下独立的 `.venv-label-studio`，不会安装到后端
`.venv`，默认使用 `runtime/label-studio/data` 中的持久化 SQLite。完整操作说明见
[`docs/data/label-studio-integration.md`](../docs/data/label-studio-integration.md)。

从仓库根目录安装并启动：

```bash
bash scripts/install_label_studio.sh
cp .env.label-studio.example .env.label-studio
bash scripts/start_label_studio.sh
bash scripts/check_label_studio.sh
```

访问 `http://127.0.0.1:8080` 创建本地账号，在 Account & Settings 中生成 API
Token，并写入 `.env.label-studio` 的 `ARTIFEX_LABEL_STUDIO_API_TOKEN`。真实 Token、
SQLite 数据库、Annotation 和运行日志均已被 Git 忽略。

默认启动地址：

```text
http://127.0.0.1:8000
```

其中：

* `artifex.main` 表示 `src/artifex/main.py`
* `app` 表示该模块中的 FastAPI 应用实例
* `--reload` 表示检测到代码变化后自动重启服务，仅建议在开发环境使用

## 健康检查

启动完成后，可以访问健康检查接口：

```text
http://127.0.0.1:8000/api/v1/health
```

如项目启用了依赖服务检查，也可以访问：

```text
http://127.0.0.1:8000/api/v1/health/dependencies
```

该接口用于检查 PostgreSQL、Neo4j、LLM 和其他外部依赖是否可以正常连接。

也可以通过命令行测试：

```bash
curl http://127.0.0.1:8000/api/v1/health
```

## API 文档

FastAPI 会自动生成交互式 API 文档。

Swagger UI：

```text
http://127.0.0.1:8000/docs
```

ReDoc：

```text
http://127.0.0.1:8000/redoc
```

OpenAPI Schema：

```text
http://127.0.0.1:8000/openapi.json
```

### 动态领域字典

领域是独立的全局字典资源，不是岗位子资源。通过 `POST /api/v1/fields` 创建的领域
初始为 `draft`，再通过统一审核接口依次执行 `submit`、`approve` 和 `publish`。
下一个岗位导入任务会自动读取全部 `published` 领域并将其作为本次 LLM 抽取的
允许集合，无需重启服务。发布后可通过同一接口执行 `archive`；归档领域不再进入
新任务，但历史岗位引用仍然保留。

领域 `code` 是不可变稳定标识。`PATCH /api/v1/fields/{code}` 只允许修改 `draft`
或 `rejected` 领域的展示名称和说明；修改被拒绝的领域会将其退回 `draft`。岗位和
图谱对外仍使用简单的领域 code 字符串。

## PostgreSQL 数据库迁移

项目使用 Alembic 管理 PostgreSQL 数据库结构。

执行已有迁移：

```bash
uv run alembic upgrade head
```

创建新的自动迁移：

```bash
uv run alembic revision --autogenerate -m "describe migration"
```

回退最近一次迁移：

```bash
uv run alembic downgrade -1
```

提交迁移文件前，请检查自动生成的迁移内容是否符合预期。

## Neo4j Schema migration

项目使用版本化 Cypher 管理 Neo4j 约束、索引和图结构变更：

```bash
uv run python tools/neo4j_migrate.py heads
uv run python tools/neo4j_migrate.py history
uv run python tools/neo4j_migrate.py current
uv run python tools/neo4j_migrate.py upgrade head
uv run python tools/neo4j_migrate.py check
uv run python tools/neo4j_migrate.py downgrade -1
```

开发环境需要清空业务图数据时，使用以下交互式工具；它会保留约束、索引和
migration 记录：

```bash
uv run python tools/clear_graph.py
```

## 统一审核、岗位发布和图谱构建

岗位版本、技能和领域共用两个审核接口：

- `GET /api/v1/review-items`：按资源类型和状态查询审核队列；
- `POST /api/v1/review-items/{resource_type}/{resource_id}/transitions`：执行
  `submit`、`approve`、`reject`、`withdraw`、`publish` 或 `archive`。

迁移请求必须携带 `expected_status`，服务在 `SELECT ... FOR UPDATE` 锁内检查该值，
过期请求返回 `409`。完整主线为
`draft -> needs_review -> approved -> published -> archived`；审核也可进入
`rejected`，被拒绝资源允许重新提交。`reject` 和
`archive` 必须提供 `note`，每次成功迁移都会写入 `audit_logs`。当前项目尚未接入
用户鉴权，因此暂由请求传入 `actor_id`；接入认证后应改为服务端身份注入。

岗位审核使用详情接口返回的 `job_version_id`，且除归档当前生效发布版本外，只允许
迁移岗位最新版本。发布状态、审计记录和 `job.published` Outbox 事件在同一个
PostgreSQL 请求事务中提交。后台 Worker 会把岗位、技能、证据、来源以及
`REQUIRES`、`PREFERS`、`SUPPORTED_BY` 等关系写入 Neo4j，并在成功后把事件标记为
`processed`。归档生效岗位版本会写入 `job.archived` 并删除该岗位图投影。

可以随时从 PostgreSQL 的每个岗位最新已发布版本执行幂等更新：

```bash
uv run python tools/build_graph.py
```

开发环境需要丢弃已有业务图并做完整重建时使用：

```bash
uv run python tools/build_graph.py --replace
```

`--replace` 默认要求输入 Neo4j 数据库名称确认，并在 `production` / `prod` 环境中
拒绝执行。完整一致性、重试与故障恢复说明见 `../database/neo4j/README.md`。

### 离线统一修改审核状态

开发或演示环境可以用同一个离线工具，把全部审核资源统一切换到任一
`ReviewStatus`：`draft`、`needs_review`、`published`、`archived`、`approved` 或
`rejected`。先执行只读效果等价的事务预演：

```bash
uv run python tools/set_review_status.py published --dry-run
```

确认预演统计后执行修改。工具会先在一个 PostgreSQL 事务中更新数据并写入审计
日志，提交成功后默认清空并重建 Neo4j 业务图：

```bash
uv run python tools/set_review_status.py published
```

默认处理 `Job + 当前 JobVersion`、未合并的 `Skill` 和 `OccupationField`。可以重复
传入 `--entity jobs|skills|fields` 限定范围，例如：

```bash
uv run python tools/set_review_status.py needs_review \
  --entity jobs \
  --entity skills
```

脚本遵循岗位发布接口的聚合语义：只把当前 JobVersion 设为目标状态；切换到
`published` 时设置 `published_at` 和 `published_version`，并把其他已发布历史版本
归档。带 `merged_into_skill_id` 的合并源 Skill 必须保持 `archived`，不会被改成其他
状态。当前没有用户系统时 `reviewer` 保持 `NULL`；如需记录维护者，可传
`--actor-id` 和 `--review-note`。

`--skip-graph-rebuild` 可用于只修改 PostgreSQL，但 Neo4j 可能因此暂时不一致；
`--yes` 可用于受控自动化。工具在 `production` / `prod` 环境中拒绝执行。批量修改
前仍应先做并验证 PostgreSQL 备份。

### 全链路自动化测试与数据库导出

在 `backend/` 目录执行下面一条命令，会走真实的
`DataSource -> JD 导入 -> LLM 抽取 -> 技能与岗位审核发布 -> Outbox ->
Neo4j` 链路。每个导入 task 终态后，脚本会先等待
`skill.resolution.requested` 处理完成，再读取并发布最终技能 ID，避免自动归并与
审核发布之间出现旧 ID 竞态。每次运行都会在目标确认后先复用 `clear_graph.py` 和
`clear_database.py`，依次清空 Neo4j 业务图与 PostgreSQL 业务表；Schema、约束、
索引及 migration 记录会保留。清理完成后，脚本重新写入代码中硬编码的 31 个领域，
不读取 YAML；成功后把 PostgreSQL 全部 ORM 表导出为逐表 JSONL，并把 Neo4j 全图
和本次岗位子图导出为 JSON，同时生成一个无需安装依赖、可离线打开的交互式图谱
HTML：

```bash
uv run python tools/run_pipeline_e2e.py -y
```

默认直接从 Label Studio 项目 `7` 按 task ID 升序选取前 50 条文本唯一、非空的
真实 JD。源文本优先读取 `raw_text`，并兼容项目 7 使用的 `annotation_text`；脚本
保留 `ls-p7-task-<task_id>` 作为 `external_id`，不会向 JD 正文追加测试标记。此入口
只读取环境变量 `ARTIFEX_LABEL_STUDIO_BASE_URL` 和
`ARTIFEX_LABEL_STUDIO_API_TOKEN`，不会从 YAML 读取项目或领域：

```bash
ARTIFEX_LABEL_STUDIO_BASE_URL=http://label-studio.example \
ARTIFEX_LABEL_STUDIO_API_TOKEN=... \
uv run python tools/run_pipeline_e2e.py -y \
  --label-studio-project-id 7 \
  --label-studio-count 50
```

也可以传入已导出的 JD 对象、JD 数组或 Label Studio `tasks` JSON，以固定并复现
同一批样本：

```bash
uv run python tools/run_pipeline_e2e.py -y --input label_studio_project_7_50.json
```

50 条 JD 会在同一个 import task 中并发抽取。不同 `(source_id, external_id)` 即使
岗位名称相同，也会创建独立 Job；只有清洗后内容完全相同的输入才复用同一次抽取。
脚本会校验不同来源不得错误落入同一个 Job 的多个版本，并只发布每个 Job 的 current
JobVersion；共享 Skill 和完全相同内容复用的 JobVersion 只发布一次。单条 LLM 抽取
失败时，脚本默认最多执行 3 次 import attempt，后续只重试失败项，已成功项不会重复
调用模型；可用 `--max-import-attempts` 调整。批量导入与 Outbox 默认超时为 3600 秒，
可用 `--timeout-seconds` 调整。单条完整 LLM 抽取（含结构化输出重试）的总时限为
`ARTIFEX_LLM_TIMEOUT_SECONDS * (ARTIFEX_LLM_MAX_RETRIES + 1)`，避免流式响应持续
回传时无限阻塞整批任务。

每次运行都会新建 `../outputs/pipeline-e2e/<run-id>/`，不会覆盖旧结果。核心文件：

- `input_jobs.json`：本次实际导入的 JD 与 LS 溯源 ID；
- `report.json`：阶段、资源 ID、依赖状态、审核迁移、Outbox 和最终校验结果；
- `api_transcript.json`：本次调用的 API 请求与响应；
- `postgres/*.jsonl` 与 `postgres/manifest.json`：PostgreSQL 全量内容和行数/hash；
- `neo4j/full_graph.json`、`neo4j/job_graphs.json` 与
  `neo4j/manifest.json`：Neo4j 全图、本次全部 current 岗位子图和统计。
- `neo4j/graph.html`：自包含的 Neo4j 图谱网页，支持节点与关系类型筛选、搜索、
  缩放、拖拽、详情查看和表格替代视图，不依赖 CDN 或本地服务。

不加 `-y` 时必须输入目标 PostgreSQL/Neo4j 数据库名称确认清库与写入；`-y` 仅用于
独占的开发/测试数据库。脚本在 `ARTIFEX_ENV=production` 或 `prod` 时拒绝运行。
`report.json` 的 `cleanup` 字段会记录两库清理前后的节点、关系和行数。导出内容
可能包含原始 JD、LLM 响应和证据文本，应按敏感数据保管，不要提交到 Git。

## 运行测试

运行全部测试：

```bash
uv run pytest
```

显示更详细的测试信息：

```bash
uv run pytest -v
```

运行单元测试：

```bash
uv run pytest tests/unit
```

运行集成测试：

```bash
uv run pytest tests/integration
```

运行指定测试文件：

```bash
uv run pytest tests/unit/test_example.py
```

## 常用开发命令

同步项目依赖：

```bash
uv sync
```

添加运行依赖：

```bash
uv add package-name
```

添加开发依赖：

```bash
uv add --dev package-name
```

删除依赖：

```bash
uv remove package-name
```

在项目虚拟环境中运行 Python：

```bash
uv run python
```

启动开发服务器：

```bash
uv run uvicorn artifex.main:app --reload
```

## 自动修复碎片化技能

`tools/resolve_skills.py` 使用生产化的 Joint open-world repair 策略处理技能
碎片化。它先从 PostgreSQL 读取有效技能和当前岗位版本上下文，在内存中执行：

1. 多路排序键、固定窗口和固定 `top-k` 的稀疏候选生成；
2. 词形、技能类别、岗位领域、岗位标题和独立证据共现特征；
3. `EXACT`、`RELATED`、`DIFFERENT`、`ABSTAIN` 四类开放世界判定；
4. cannot-link 与 complete-link 簇修复；
5. 只把最终 `EXACT` 簇交给现有技能合并事务。

正常运行时不需要手工调用脚本：ImportTask 终态 Outbox 会自动触发应用内的
技能解析 Worker，并直接应用重新校验后的合并簇。自动 Worker 与本脚本共用
`skill-resolution-run` PostgreSQL advisory lock，因此多进程、多副本以及手工
CLI 同一时刻最多只有一轮全局技能解析。HTTP `POST /skills/merge` 也必须取得
这把锁；自动解析运行期间会返回 `409 SKILL_MERGE_IN_PROGRESS`，从而保证手工
合并不会插入自动解析轮次。

算法不调用 LLM。`ABSTAIN` 会自动保持独立，不会为了提高缩减率强制合并。
候选窗口、`top-k`、sense 数和簇大小均有不可绕过的固定上限。参数化复杂度为
`O(P*N*logN + P*N*(W+B) + M*D + N*D*C^2)`，且
`D <= K + P*(W+B)`；排序路数 `P`、窗口 `W/B`、候选数 `K` 和最大簇大小
`C` 都是常数上限，因此随技能数 `N` 次二次增长。

先执行完整事务预演：

```bash
uv run python tools/resolve_skills.py --dry-run \
  --report artifacts/skill-resolution-dry-run.json
```

预演会逐簇实际调用别名迁移、岗位关系折叠、Evidence 迁移、审计和 Outbox
写入逻辑，随后立即回滚，不提交业务行；PostgreSQL 自增序列可能正常前移。
确认结果后再应用：

```bash
uv run python tools/resolve_skills.py --apply \
  --report artifacts/skill-resolution-applied.json
```

应用时每个簇都会重新读取当前上下文并重新判定；技能集合、规范目标或 EXACT
关系发生变化时会拒绝过期计划。每个簇使用独立事务，复用
`SkillService.merge_skills()`，因此别名、岗位关系、Evidence、归档状态、审计日志
和 `skill.merged` Outbox 事件保持一致。`--yes` 仅供已经核对数据库目标的受控
自动任务使用。

## 目录结构

```text
backend/
├── README.md
├── Dockerfile
├── pyproject.toml
├── uv.lock
├── .env.example
├── alembic.ini
├── migrations/
│
├── src/
│   └── artifex/
│       ├── __init__.py
│       ├── main.py
│       ├── api/                # API 路由、请求模型和响应模型
│       ├── core/               # 配置、依赖注入、日志和应用基础设施
│       ├── models/             # 领域模型和共享数据结构
│       ├── ingestion/          # 数据采集、导入任务和原始数据管理
│       ├── ioc                 # 放置 IoC 容器、配置依赖注入
│       ├── cleaning/           # 数据清洗、规范化和去重
│       ├── extraction/         # 岗位、技能和关系抽取
│       ├── ontology/           # 岗位与技能本体定义
│       ├── graph/              # Neo4j 图谱构建与查询
│       ├── evolution/          # 岗位与技能动态演化分析
│       ├── matching/           # 岗位、简历和能力匹配
│       ├── recommendation/     # 岗位与能力提升推荐
│       ├── llm/                # LLM 客户端、提示词和结构化调用
│       ├── storage/            # PostgreSQL、Neo4j 和其他存储实现
│       └── evaluation/         # 抽取效果、匹配效果和系统评估
│
├── tests/
│   ├── unit/                   # 单元测试
│   ├── integration/            # 集成测试
│   └── fixtures/               # 测试数据和公共夹具
│
└── tools/
    ├── import_jd.py            # 导入岗位描述数据
    ├── build_graph.py          # 构建或更新知识图谱
    ├── resolve_skills.py       # 自动规划、预演或应用技能碎片修复
    ├── set_review_status.py    # 离线统一修改审核状态并重建图谱
    └── evaluate.py             # 运行系统评估
```

## 开发约定

* 不要提交 `.env`、API Key、数据库密码或其他敏感信息。
* 新增配置项时，应同步更新 `.env.example`。
* 修改 PostgreSQL 表结构时，应创建对应的 Alembic 迁移。
* API 路由应按业务模块组织，不要将全部接口写在 `main.py` 中。
* 数据库访问、业务逻辑和 API 层应保持职责分离。
* 新增功能时，应尽量补充对应的单元测试或集成测试。
* 提交代码前，应确保测试可以正常通过。

## 故障排查

### 无法读取环境变量

确认当前工作目录为 `backend`，并检查 `.env` 是否存在：

```bash
ls -la
```

检查环境变量名称是否以 `ARTIFEX_` 开头。

### 无法连接 PostgreSQL

检查 PostgreSQL 服务是否正在运行：

```bash
pg_isready
```

检查端口：

```bash
lsof -i :5432
```

确认 `.env` 中的主机、端口、用户名、密码和数据库名称正确。

### 无法连接 Neo4j

检查 Neo4j 服务是否正在运行，并确认端口：

```bash
lsof -i :7687
```

确认使用的是 Bolt 地址：

```dotenv
ARTIFEX_NEO4J_URI=bolt://localhost:7687
```

### LLM 健康检查失败

检查以下配置：

* API Key 是否有效
* `ARTIFEX_LLM_BASE_URL` 是否正确
* 模型名称是否受到当前服务支持
* 当前网络是否能够访问对应的 LLM 服务
* 请求超时时间是否过短

## 安全说明

以下内容不得提交到 Git 仓库：

* `.env`
* LLM API Key
* PostgreSQL 密码
* Neo4j 密码
* 生产环境连接地址
* 用户隐私数据
* 未脱敏的岗位或简历原始数据

仓库中只应保留不包含真实凭据的 `.env.example`。

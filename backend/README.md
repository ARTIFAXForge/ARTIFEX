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
* LLM 接口：OpenAI 兼容接口 + LangGraph 结构化输出图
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

来源网址发现功能通过 `WebSearchService` 统一调用 Crawl4AI。首次安装还需准备
Chromium（Docker 镜像已在构建时安装）：

```bash
uv run playwright install chromium
```

也可以运行 Crawl4AI 的完整初始化命令：

```bash
uv run crawl4ai-setup
```

## 环境变量配置

复制环境变量示例文件：

```bash
cp .env.example .env
```

然后编辑 `.env`，填写本地开发环境所需的配置信息：

```dotenv
# LLM：所有 provider、模型、apiKey、请求参数和价格只在一个 git-ignored JSON 文件。
ARTIFEX_LLM_CONFIG_FILE=../configs/llm.json
ARTIFEX_LLM_JOB_EXTRACTION_PROFILE=job-extraction
ARTIFEX_LLM_JOB_FIELD_RELABEL_PROFILE=job-field-relabel
ARTIFEX_LLM_JOB_QUALITY_PROFILE=job-quality
ARTIFEX_LLM_RESUME_EXTRACTION_PROFILE=resume-extraction
ARTIFEX_LLM_SKILL_PAIR_REVIEW_PROFILE=skill-pair-review
ARTIFEX_LLM_AGENT_PLANNER_PROFILE=agent-planner
ARTIFEX_LLM_SOURCE_PROFILE_PROFILE=source-profile
ARTIFEX_LLM_JOB_STATUS_PROFILE=job-status
ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE=evolution-context
ARTIFEX_LLM_AGENT_EVAL_JUDGE_PROFILE=agent-eval-judge
ARTIFEX_LLM_OFFLINE_SKILL_EVALUATION_PROFILE=offline-skill-evaluation
ARTIFEX_LLM_OFFLINE_TRAINING_RELABEL_PROFILE=offline-training-relabel
# 评测页真实验收（可选，留空沿用 JOB_EXTRACTION / RESUME_EXTRACTION）
ARTIFEX_LLM_ACCEPTANCE_JD_PROFILE=
ARTIFEX_LLM_ACCEPTANCE_RESUME_PROFILE=acceptance-resume
# 可选：仅简历解析阶段使用 PDF/OCR smoke 数据集；JD 与人岗匹配仍使用默认竞赛冻结集。
# ARTIFEX_EVALUATION_ACCEPTANCE_RESUME_DATASET_DIR=../data/acceptance/resume-smoke-v2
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
ARTIFEX_SKILL_RESOLUTION_LLM_ENABLED=true
ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PAIRS=64
ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE=16
ARTIFEX_SKILL_RESOLUTION_LLM_CONCURRENCY=4
ARTIFEX_SKILL_RESOLUTION_LLM_EXACT_THRESHOLD=0.95
ARTIFEX_SKILL_RESOLUTION_LLM_CONTEXTS_PER_SKILL=5
ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PROMPT_CHARS=24000
ARTIFEX_SKILL_RESOLUTION_LLM_MAX_OUTPUT_TOKENS=4096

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
ARTIFEX_POSTGRES_POOL_SIZE=30
ARTIFEX_POSTGRES_MAX_OVERFLOW=10
ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS=30
ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS=1800

# Authentication and first-run owner bootstrap
ARTIFEX_AUTH_SESSION_COOKIE_NAME=artifex_session
ARTIFEX_AUTH_SESSION_TTL_SECONDS=43200
ARTIFEX_AUTH_BOOTSTRAP_SESSION_TTL_SECONDS=900
ARTIFEX_AUTH_BOOTSTRAP_CREDENTIAL_TTL_SECONDS=7200
ARTIFEX_AUTH_INVITATION_TTL_SECONDS=604800
ARTIFEX_AUTH_LOGIN_WINDOW_SECONDS=300
ARTIFEX_AUTH_LOGIN_ACCOUNT_ATTEMPT_LIMIT=5
ARTIFEX_AUTH_LOGIN_IP_ATTEMPT_LIMIT=30
ARTIFEX_AUTH_LOGIN_LOCKOUT_SECONDS=900
ARTIFEX_AUTH_COOKIE_SECURE=false
ARTIFEX_AUTH_BOOTSTRAP_CREDENTIALS_PATH=runtime/bootstrap/owner-credentials.json
```

### LLM 配置

ARTIFEX 只读取一个 git-ignored 的 `configs/llm.json`：provider、模型、字面量
`apiKey`、请求覆盖和 `cost` 都在该文件；`.env` **仅**把业务场景路由到其中的
profile。格式兼容 OpenCode 的 `provider`（也接受 ARTIFEX `providers`）、
`settings.baseURL`、`options.baseURL`、模型 map、
`modelID` 和直接 `variants` option，也接受 Pi/OpenCode 风格的顶层
`baseUrl`/`apiKey`/`api`/`models` 单 provider JSON。可从
[`configs/llm.example.json`](../configs/llm.example.json) 复制：

`npm`/`package` 是 OpenCode 的 Node adapter 加载指令，不是 ARTIFEX 可执行的
HTTP 协议；ARTIFEX 会在启动时拒绝它们，改用显式 `api`。

```bash
cp ../configs/llm.example.json ../configs/llm.json
```

`cost.input`、`output`、`cacheRead` 和 `cacheWrite` 均是 **人民币/百万 Token**；
未标价模型在观测中会被显式列为 `unpriced_models`，不会用虚假的默认价格结算。
`apiKey` 必须是 JSON 中的非空字面量，`${...}` / `{env:...}` 形式被拒绝。生产环境应把
同类 JSON 作为只读 secret mount，再用 `ARTIFEX_LLM_CONFIG_FILE` 指向挂载路径。
完整格式、迁移命令和失败条件见
[`docs/deployment/llm-configuration.md`](../docs/deployment/llm-configuration.md)。

`.env` 需要为以下每个实际调用场景提供 `ARTIFEX_LLM_<SCENE>_PROFILE`：岗位抽取、字段重标、
质量评分、简历抽取、Skill 复核、Agent Planner、来源画像、岗位状态、演化语境、Agent 评测裁判、
离线 Skill 评测、离线训练重标。每个值可以是 `profiles` 中的名称，也可以直接是
`provider/model#variant`。不存在文件、重复 JSON 键/模型、空密钥、未知 profile/model 都会在
`Settings` 初始化时失败；不会等到 Worker 首次调用才暴露。

项目通过 OpenAI 兼容接口访问大语言模型，`GET /api/v1/health/dependencies` 会按场景探测
生产 runtime，并按配置的 TTL 缓存结果。响应中的 `llm.profiles` 会标明每一路实际检查的模型、
延迟和错误；缓存过期后的并发探针只会对同一路合并，避免常规健康检查反复消耗 Token。

#### 自动选择 LLM 后端

运行时会根据已解析 profile 的 `baseUrl` hostname 标记 Provider，并选择请求参数与
结构化输出策略；覆盖项写在 JSON 的 provider/model/variant/profile `settings`、`headers`、
`body` 中，无需再增加连接环境变量。当前仍识别：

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

岗位、简历、Skill 复核和字段重标统一经过无 Checkpoint 的 LangGraph 叶子图：
`call_model -> validate_output -> repair_output`。图不会发送强制 Tool Calling；
`json_object` 仅约束合法 JSON，最终仍由业务 Pydantic Schema 和 validation context
校验。通用兼容网关、百炼非 Qwen 3.5 模型等保守使用 `prompted_json`。Kimi
K2.5/K2.6/K2.7/K3 的固定温度不会被 profile 的 `settings.temperature=0` 覆盖；GLM
在温度为 `0` 时也会省略该参数，让服务使用合法默认值。JSON 中的
`settings.reasoningEffort` 使用 Provider-neutral `off/minimal/low/medium/high/xhigh/max`
契约。每个 Provider/模型只公布自己确切
支持的子集，不支持的显式档位会在 Provider I/O 前失败，不会被静默降级；Agent Run
还可以通过 `reasoning_effort` 覆盖 `agent_planner` 场景的 profile 默认值。显式 requested 值参与
Run 请求摘要，requested/effective 值都持久化到 Run，effective 值随图状态进入
Checkpoint。JSON 中的 `settings.thinkingEnabled` 会分别映射为百炼的
`enable_thinking`、SiliconFlow 支持模型的 `enable_thinking`、Together 的
`reasoning.enabled`、OpenRouter/Ollama/Z.AI 的统一 thinking 设置，以及其他
兼容服务的 `thinking.type`。Kimi K2.7、Kimi K3 和 SiliconFlow 上的
DeepSeek R1 这类不可关闭思考的模型不会收到服务会拒绝的禁用参数。

当前精确能力表如下。表中未列出的档位会被拒绝；“开关”表示该 Provider 只暴露
`off/high` 两个有效状态，并不伪装成可调 token 强度。
契约形状参考 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)：
使用统一档位词汇，由具体模型公布可选子集，并在请求发出前拒绝未公布的档位。

| Provider / 模型族 | 可选档位 | Wire 参数 |
| --- | --- | --- |
| DeepSeek 官方 | `off/high/max` | `thinking.type` + `reasoning_effort` |
| OpenAI 官方 reasoning 模型 | 模型允许关闭时含 `off`，其余为 `low/medium/high`；Pro 仅 `high` | `reasoning_effort` |
| OpenRouter 已识别 reasoning 模型 | 全部七档 | `reasoning.effort`（`off` 映射为 `none`） |
| Ollama 的 DeepSeek-R1/GPT-OSS/Qwen3/QwQ | `off/low/medium/high` | `reasoning_effort` |
| Together GPT-OSS | `low/medium/high` | `reasoning_effort` |
| 百炼 Qwen3.8 Max Preview | `off/low/medium/xhigh` | `enable_thinking` + `reasoning_effort` |
| Z.AI、SiliconFlow hybrid、百炼普通 hybrid、其他已识别开关模型 | `off/high` | Provider 原生 thinking 开关 |

未知自建 OpenAI-compatible 网关不会仅凭模型名猜测多档能力；已识别 Provider
上的未知模型族也不会继承整个 Provider 的思考能力。此时应在该 profile 的 JSON
`settings` 中显式设置 `thinkingEnabled`，或先为该路由补充并验证精确能力映射。

未命中的地址仍使用通用 OpenAI 兼容 Provider 和 `prompted_json`。因此 One API、LiteLLM 和企业
自建网关无需登记域名即可继续使用；此时项目无法从任意自定义域名可靠推断其
上游厂商。自动选择只针对当前配置的单个后端，不提供多后端负载均衡或故障转移。
仅 `api.openai.com` 启用官方 OpenAI 模型能力映射：输出上限改用
`max_completion_tokens`，并按 GPT-5 / o-series 的 reasoning 状态过滤不兼容的采样
参数；未知兼容网关继续保守发送 `max_tokens`，不会因模型名猜测上游能力。

#### 使用 Qwen 抽取

阿里云百炼的 Qwen 使用 OpenAI 兼容 Chat Completions 接口；在 `llm.json` 中为它声明
一个 provider/model，再让岗位场景选中对应 profile，例如：

```json
{
  "provider": {
    "dashscope": {
      "api": "openai-completions",
      "options": {"baseURL": "https://dashscope.aliyuncs.com/compatible-mode/v1"},
      "apiKey": "your_literal_dashscope_key",
      "models": {
        "qwen35": {
          "modelID": "qwen3.5-plus",
          "settings": {"thinkingEnabled": false}
        }
      }
    }
  },
  "profiles": {"job-extraction": {"model": "dashscope/qwen35"}}
}
```

运行时会识别百炼中国站、国际站、美国站及工作空间地域域名。Qwen 3.5 使用
`json_object`，其他百炼模型保守使用 `prompted_json`；两者都不发送
`tool_choice="required"`，并继续校验字段、Evidence 引用和业务约束。通过其他
OpenAI 兼容网关调用 Qwen 时，输出策略由网关 hostname 的能力映射决定；上线新
模型前仍需用目标 Provider 做结构化输出、Usage、超时和修复路径的 smoke test。

### 导入 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_EMBEDDED_WORKERS_ENABLED` | 当前进程是否内嵌启动全部后台 Worker | 开发环境 `true`，其他环境 `false` |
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
`ARTIFEX_POSTGRES_POOL_SIZE + ARTIFEX_POSTGRES_MAX_OVERFLOW`。内嵌 Worker 启用时，
所有 Worker 共用同一个连接池，因此
`ARTIFEX_DB_OPERATION_CONCURRENCY + ARTIFEX_RESUME_WORKER_CONCURRENCY +
ARTIFEX_ROLE_CAPABILITY_SUPPLEMENT_FETCH_CONCURRENCY`（补充采集关闭时不计最后一项）
同样不能大于连接池总容量，否则配置校验会拒绝启动并在报错里给出合计与容量；
默认值 `10 + 4 + 8 = 22` 落在默认常驻池 `30` 之内。建议这一合计不超过常驻池大小，
为 HTTP 请求和单通道后台 Worker 保留余量。

水平扩容 API 时，不应让每个副本都按进程级上限启动 LLM Worker。非开发环境未配置
该变量时默认按 API-only 启动；保留一个单副本、显式配置为 `true` 的 Worker-bearing
进程即可，否则 `ARTIFEX_LLM_CONCURRENCY` 会按进程数相乘。开发环境仍默认内嵌，
保持本地单进程使用方式不变。

任务与明细都使用 `locked_by`、`locked_until` 和 `attempt_count` 标识租约。长调用
通过独立短事务续租；Worker 崩溃后，其他实例只能领取已过期租约。结果保存会校验
租约所有者，并在短保存事务中对 extraction fingerprint 加 advisory lock、复查已有
成功结果；数据库部分唯一索引继续保证同一 fingerprint 只有一条成功结果。

Worker 日志会携带 `task_id`、`job_id`、`worker_id`、`attempt_count`，并记录活跃任务、
LLM 等待/执行数量、数据库调度与连接等待、连接池状态、读取/LLM/保存/总耗时，以及
领取失败、租约丢失和重试计数；不会输出完整 JD 或 API Key。

导入失败可通过 `GET /api/v1/imports/{task_id}/items?status=failed` 分页查询；`POST /api/v1/imports/{task_id}/retry-failed` 会基于终态任务创建一个只包含可重试失败条目的新任务，并保留原任务及其历史结果。

### 简历解析 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_RESUME_WORKER_CONCURRENCY` | 单个进程同时处理的简历解析任务上限，范围 `1-32` | `4` |
| `ARTIFEX_RESUME_WORKER_POLL_INTERVAL_SECONDS` | 无可领取任务时的轮询间隔，单位为秒 | `1` |
| `ARTIFEX_RESUME_PARSE_LEASE_SECONDS` | 简历解析租约时长，单位为秒 | `300` |

Resume Worker 先在短事务中使用 `FOR UPDATE SKIP LOCKED` 领取任务，再关闭
Session 执行文件读取、清洗和 LLM 调用；每个进程最多并行处理配置数量的简历，
LLM 调用仍受 `ARTIFEX_LLM_CONCURRENCY` 的进程级共享上限约束。保存结果前会再次
校验租约所有者，避免并发处理或租约恢复写入过期结果。

### 岗位创建入口与系统编号

岗位创建分为两条后端入口，但最终使用同一个 Job Entity 和 `JobService`：

- `POST /api/v1/imports/job-postings`：请求的每个导入项提供 `external_id` 和完整
  `raw_jd`，其中 `external_id` 只是来源系统的去重身份；Worker 随后清洗、AI 抽取，
  再调用统一岗位创建逻辑。
- `POST /api/v1/jobs`：接收 `job_name`、`field`、`level`、`definition`、技能/职责/场景
  以及可选 `note`，用于人工录入，不调用 LLM 或 JD Parser。
- `PATCH /api/v1/jobs/{job_id}`：仅更新已有岗位的人工备注 `note`；岗位结构化内容统一
  通过 `/api/v1/jobs/{job_id}/extraction` 的抽取 Revision 接口修改。

`jobs.job_id` 继续作为数据库和 Domain 主键，`job_number` 是独立的后端只读业务编号。
客户端不能在 Create/Update Request 中设置它；所有新岗位从 PostgreSQL
`job_number_seq` 原子领取 `JOB-000001` 形式的编号，历史岗位由 migration 一次性回填。
`note` 可空，只用于人工补充，不参与身份、去重、canonicalization 或 AI 抽取。

### 技能解析 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_SKILL_RESOLUTION_POLL_INTERVAL_SECONDS` | 没有待处理解析事件时的兜底轮询间隔 | `1` |
| `ARTIFEX_SKILL_RESOLUTION_EVENT_BATCH_SIZE` | 一轮合并共同消费的 task 结束事件上限 | `1000` |
| `ARTIFEX_SKILL_RESOLUTION_MAX_RETRIES` | 解析请求进入 `failed` 前的最大尝试次数 | `10` |
| `ARTIFEX_SKILL_RESOLUTION_RETRY_BASE_SECONDS` | 失败指数退避的初始秒数 | `5` |
| `ARTIFEX_SKILL_RESOLUTION_RETRY_MAX_SECONDS` | 单次退避上限秒数 | `300` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_ENABLED` | 是否用现有 env LLM 复核可复核的 `ABSTAIN` | `true` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PAIRS` | 单轮最多送入 LLM 的候选对 | `64` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE` | 单次模型请求最多包含的候选对 | `16` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_CONCURRENCY` | 技能复核自身并发上限，同时受全局 LLM 上限约束 | `4` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_EXACT_THRESHOLD` | 接受 LLM `EXACT` 的最低置信度 | `0.95` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_CONTEXTS_PER_SKILL` | 每个技能发送的代表性岗位语境上限 | `5` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PROMPT_CHARS` | 单次复核 Prompt 字符硬上限 | `24000` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_MAX_OUTPUT_TOKENS` | 单次结构化复核输出 token 上限 | `4096` |
| `ARTIFEX_SKILL_RESOLUTION_LLM_MAX_CONTINUATION_PAGES` | 单个 Outbox 请求的 LLM 分页续跑硬上限 | `16` |

每个导入 task 首次进入 `succeeded` 或 `failed` 时，会在同一 PostgreSQL
事务中写入 `skill.resolution.requested` Outbox 事件；事务提交后立即唤醒技能解析
Worker，轮询则负责进程崩溃后的持久化补偿。多个已结束 task 会合并为一次全局
解析；Worker 通过 `ImportTaskItem -> JobVersionSource -> JobVersionSkill` 求出这些
task 触达的 focus skill，只生成 focus 与全部 active skill、以及 focus 之间的候选，
不重复检查与本批无关的旧 skill 对。解析运行期间结束的新 task 保持 `pending`，
当前轮完成后自动补跑。手工 CLI 不传 task ID，仍执行全量审计。
Worker 用专用 PostgreSQL connection 持有 session advisory lock，但取得锁后立即结束
事务；领取请求、整轮原子合并和最终标记分别使用短 Session。等待 LLM 时没有活动
AsyncSession、数据库事务或 Outbox 行锁，取消后请求保持 `pending` 可重放。所有簇
会先在同一个事务中重新校验和暂存，只有整轮成功才一次 `commit()`；任一簇失败时
整轮回滚，不会留下部分合并。
LLM 超时、服务端错误或结构化输出不合法时，已成功的判定缓存仍保留，但本轮不会
写入任何技能合并，
Outbox 请求不会标记为 `processed`；它会按上述退避配置重试，并在重读
profile 后重新校验 review 指纹和合并簇。
合法结果会先写入 `skill_pair_reviews` 指纹缓存；因此部分批次失败时，重试只会
调用尚未缓存的 pair。当未缓存候选超过单轮预算时，同一 Outbox 请求保持
`pending` 并按页续跑，但不增加失败 retry_count；默认 16 页后仍有 backlog 则以
`SkillResolutionLLMContinuationLimitError` 进入 `failed`，避免持续漂移的 profile 无限消耗额度。
启动该版本前必须先执行 Alembic 升级到 `20260801_0017`，否则新 Worker 无法读写
复核缓存表。
滚动发布该版本时应先退出旧版应用实例，再启动新版实例，避免旧版 Graph Worker
把新增事件类型当作未知图事件消费。

### 图同步 Worker 配置

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `ARTIFEX_GRAPH_SYNC_POLL_INTERVAL_SECONDS` | 没有待处理 Outbox 事件时的轮询间隔 | `1` |
| `ARTIFEX_GRAPH_SYNC_LEASE_SECONDS` | 单次图同步领取的租约时长 | `300` |
| `ARTIFEX_GRAPH_SYNC_LEASE_RENEW_INTERVAL_SECONDS` | 图同步租约续期间隔，必须小于租约时长 | `60` |
| `ARTIFEX_GRAPH_SYNC_MAX_RETRIES` | 单个 Outbox 事件或 Desired-State 岗位投影进入 `failed` 前的最大尝试次数 | `10` |
| `ARTIFEX_GRAPH_SYNC_RETRY_BASE_SECONDS` | 指数退避的初始秒数 | `2` |
| `ARTIFEX_GRAPH_SYNC_RETRY_MAX_SECONDS` | 单次退避上限秒数 | `300` |

应用启动时会同时启动导入 Worker、技能解析 Worker 和图同步 Worker。导入 Worker
保存成功抽取结果时，会在同一个 PostgreSQL 事务中把当前 JobVersion、Job 和关联的
未合并 Skill 直接设为 `published`，同时写入 `job.published` /
`extraction.revision.changed` Outbox；ImportTask 终态只负责追加后台
`skill.resolution.requested`，不会阻塞已发布 JD。手工岗位发布请求同样只在
PostgreSQL 事务中更新岗位并写入 `outbox_events`；
图同步 Worker 随后执行幂等
Neo4j 投影。它不是请求内的跨库两次提交，因此 Neo4j 暂时不可用时不会回滚已经
成功发布的 PostgreSQL 事实数据。图同步会在短 PostgreSQL 事务内写入
`locked_by`、`locked_until` 和 `attempt_count` 后释放行锁，再读取权威快照并调用
Neo4j；等待网络调用时不持有 PostgreSQL Session 或事务。多个进程可以竞争不同
aggregate，但同一 Workspace 内同一 aggregate 的后续 `pending` 事件必须等待更早
事件结束，岗位发布和归档统一使用 `job` aggregate，避免跨版本乱序覆盖。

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
| `ARTIFEX_POSTGRES_POOL_SIZE` | 常驻连接池大小 | `30` |
| `ARTIFEX_POSTGRES_MAX_OVERFLOW` | 连接池临时溢出上限 | `10` |
| `ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS` | 等待连接超时秒数 | `30` |
| `ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS` | 连接回收周期秒数 | `1800` |

PostgreSQL 用于存储数据源、导入任务、原始岗位数据、结构化岗位信息、技能信息、评估记录和审计日志等事务型数据。
自动技能解析在整轮内用一个无事务连接持有全局锁，因此
`ARTIFEX_POSTGRES_POOL_SIZE + ARTIFEX_POSTGRES_MAX_OVERFLOW` 必须至少为 2；
否则配置校验会拒绝启动，避免全局锁连接与短事务互相等待。内嵌 Worker 启用时，
配置校验还会把 `ARTIFEX_DB_OPERATION_CONCURRENCY`、`ARTIFEX_RESUME_WORKER_CONCURRENCY`
和 `ARTIFEX_ROLE_CAPABILITY_SUPPLEMENT_FETCH_CONCURRENCY` 相加后与连接池总容量比较
（默认 `10 + 4 + 8 = 22`，总容量 `30 + 10 = 40`），见「导入 Worker 配置」。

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

## 账号、Workspace 与权限

首次启动前必须先执行 PostgreSQL 和 Neo4j 迁移；迁移会创建默认 Organization 和
Workspace。当默认 Organization 尚未记录初始 owner、且默认 Workspace 也没有
owner 时，应用才会创建一次性 owner 账号，并把邮箱、随机密码和失效时间同时输出到
控制台与
`runtime/bootstrap/owner-credentials.json`。目录权限为 `0700`，文件权限为
`0600`。控制台凭证仅在 owner 创建成功的第一次启动时输出一次，并紧跟在 Uvicorn
的 `Application startup complete.` 之后；后续重启不会再次输出。未使用的凭证在
后端重启后仍保持有效、不会重新生成或重新计算失效时间；它只会在首次成功登录后或
生成两小时后失效。首次登录只能访问
`GET /api/v1/auth/me`、退出和 `POST /api/v1/auth/bootstrap/complete`。完成初始化后
必须换成正式邮箱、密码和名称，凭证文件会被删除。

浏览器登录使用 HttpOnly 会话 Cookie；登录响应中的 `csrf_token`（SSO 重定向流程也会
写入可由同源前端读取的 `artifex_csrf` Cookie）必须通过 `X-CSRF-Token` 回传给非只读
请求。业务接口还必须通过 `X-Workspace-ID` 明确数据
边界。API Key 使用 `Authorization: Bearer <token>`，仅绑定一个 Workspace，不需要
CSRF，且不能访问账号管理接口。明文邀请 token 和 API Key 都只返回一次，数据库只
保存 SHA-256 摘要；本地密码使用 Argon2id 保存。

账号头像由 PostgreSQL 独立表持久保存，不跟随 Workspace，也不会在普通用户查询中
加载图片二进制。`GET /api/v1/auth/me` 只返回带版本号的 `avatar_url`；前端通过以下
会话接口上传、读取或删除头像，因此同一账号在不同浏览器和设备上会看到相同头像：

```text
GET     /api/v1/auth/me/avatar
PUT     /api/v1/auth/me/avatar     # multipart file，PNG/JPEG/WebP，最大 1 MB
DELETE  /api/v1/auth/me/avatar
```

上传内容会校验真实图片格式和像素尺寸，去除元数据并归一化到最长边 512 像素；读取
响应带私有缓存、版本 URL、ETag 和 `nosniff`。修改与删除请求必须携带 CSRF token。

严格本机开发时，可以显式设置 `ARTIFEX_AUTH_MODE=dev_auto_login`。该模式仅在
`ARTIFEX_ENV=development` 且请求来自 `127.0.0.1` 或 `::1` 时生效：未携带会话
Cookie 或 API Key 的 Workspace 业务请求会直接使用配置的开发 Workspace 和 owner
权限，不需要发送 `Authorization`、`X-CSRF-Token` 或 `X-Workspace-ID`。实现使用
内存快路径，不查询会话、API Key、成员或 Workspace 表；账号、成员、API Key 和
其他不允许 API Key 的管理接口仍要求真实登录。可以通过以下配置选择固定数据边界：

```env
ARTIFEX_AUTH_MODE=dev_auto_login
ARTIFEX_AUTH_DEV_WORKSPACE_ID=ws_default
ARTIFEX_AUTH_DEV_ORGANIZATION_ID=org_default
```

若请求显式携带凭证，后端始终验证该凭证，验证失败不会降级为开发身份。任何非
`development` 环境启用此模式都会在配置加载时失败。共享开发环境仍应保持
`ARTIFEX_AUTH_MODE=required` 并使用 Workspace API Key。

登录入口使用 PostgreSQL 共享限流状态：默认 5 分钟窗口内每个账号允许 5 次尝试、
每个来源 IP 允许 30 次尝试，超限后锁定 15 分钟并返回 `429` 与 `Retry-After`。
以上四个阈值可通过对应的 `ARTIFEX_AUTH_LOGIN_*` 环境变量调整。

`POST /api/v1/organizations` 默认独立创建 Organization 和 owner 成员关系，Organization
可以暂时没有 Workspace。旧客户端仍可提交已弃用的 `workspace_name`，兼容路径会原子
创建首个 Workspace。后续统一通过
`POST /api/v1/organizations/{organization_id}/workspaces` 创建 Workspace；只有此时后端
才把 `ws_default` 的已发布岗位领域复制到新 Workspace，因此创建 Workspace 前应先运行
`uv run python tools/seed_occupation_fields.py` 初始化默认目录。Organization 成员关系不会
自动授予任意 Workspace 的数据权限。owner/admin 可以修改 Organization 和创建 Workspace；
只有 owner 能在确认名称且清空活跃 Workspace 后软删除 Organization。

| 权限组 | owner | admin | data_manager | reviewer | analyst | viewer |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| Workspace 查看 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Workspace 配置 | ✓ | ✓ |  |  |  |  |
| 删除/转让 Workspace | ✓ |  |  |  |  |  |
| 成员管理 | ✓ | ✓ |  |  |  |  |
| 数据源与导入 | ✓ | ✓ | ✓ | 只读 | 只读 | 只读 |
| 岗位/技能编辑 | ✓ | ✓ | ✓ | 审核 | 只读 | 只读 |
| 知识库/图谱重建 | ✓ | ✓ | ✓ |  |  |  |
| 分析/匹配/评测运行 | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| Agent 运行 | ✓ | ✓ | ✓ | Workspace 可选 | ✓ |  |
| Agent 配置 | ✓ | ✓ |  |  |  |  |
| 审计日志 | ✓ | ✓ |  |  |  |  |
| API Key | ✓ | ✓ |  |  |  |  |

### 账号与 RBAC 全角色 E2E

`tools/run_identity_rbac_e2e.py` 用真实 FastAPI 请求和 PostgreSQL 事务验证账号与
Workspace 权限链，可以在已有账号和业务数据的非生产数据库运行。目标数据库必须已经
迁移到当前 Alembic head、初始化默认岗位领域目录，并存在一个已完成初始化且拥有
active Workspace 的本地密码 Owner。密码只从环境变量读取，不接受命令行参数；建议在
`backend/` 目录用终端隐藏输入：

```zsh
export ARTIFEX_E2E_OPERATOR_EMAIL=owner@example.com
read -rs ARTIFEX_E2E_OPERATOR_PASSWORD
export ARTIFEX_E2E_OPERATOR_PASSWORD
uv run python tools/run_identity_rbac_e2e.py -y
unset ARTIFEX_E2E_OPERATOR_EMAIL ARTIFEX_E2E_OPERATOR_PASSWORD
```

数据库名默认仍须包含 `test` 或 `e2e`。对已有开发库和远程 PostgreSQL，需要同时
确认目标并显式加入 `--allow-non-test-database`、`--allow-remote-postgres`；
`production`/`prod` 环境始终拒绝执行。`-y` 只跳过交互式目标确认，不会绕过这些
安全检查。

脚本覆盖以下流程：

1. 已有 Owner 的密码登录、CSRF、Session 和正式账号边界；
2. 已有 Owner 创建隔离的 seed Organization/Workspace，邀请一个全新的账号；新账号
   再创建主 Organization/Workspace，因此成为本次新建的 `owner`；
3. 继续创建 `admin`、`data_manager`、`reviewer`、`analyst`、`viewer`
   五个账号，确保六种 Workspace 角色账号全部由本次运行创建；
4. 新账号接受邀请、已有账号加入第二个 Workspace、错误密码、重复邀请和 token
   重放；
5. 对每种角色逐项探测所有已注册 HTTP 路由使用的权限，并验证跨 Workspace 隔离；
6. 创建 `data_manager`、`reviewer`、`analyst`、`viewer` 四种 API Key，验证权限、
   账号管理隔离、跨 Workspace 隔离、撤销和失效；
7. 删除/转让边界、退出、失效 Session、重新登录，以及运行中 PostgreSQL 持久化状态；
8. 无论成功、断言失败还是 Ctrl-C 中断，都在 `finally` 中按本次实际 ID 清理账号、
   Organization、Workspace、邀请、API Key、Session 和审计记录，并恢复已有 Owner 的
   `last_login_at` 与登录限流快照；清理后再用独立连接验证零残留。

为避免把“没有接口”误报成“权限通过”，脚本会从运行时 Router 读取已注册权限并与
探针集合比较；新增受保护路由但没有新增探针时，E2E 会直接失败。未注册 HTTP 入口的
权限会单独列在报告中，不计作已验证。报告默认写入
`outputs/identity-rbac-e2e/<run-id>/report.json`，不会保存密码、Cookie、CSRF、邀请
token 或 API Key 明文。

清理只使用预检时确认不存在的精确邮箱/名称，以及 API 实际返回的 ID、每个请求的唯一
`request_id` 和 Session token 摘要；不会用 `LIKE`、名称前缀、清表或删库作为删除
条件。如果任一 ID 与精确名称/邮箱或 Organization 归属不一致，脚本会拒绝删除；清理
失败或存在残留时整体退出码非零并保留报告供人工排查。该工具跳过应用 lifespan，避免
账号数据库测试调用 Neo4j、Qdrant 或 LLM 健康检查，因此结果不代表这些外部依赖已验证。

登录方式由后端白名单统一控制，未配置时只启用现有的邮箱加密码登录：

```env
ARTIFEX_AUTH_ENABLED_METHODS=password
```

例如同时启用密码、飞书、钉钉和微信开放平台网站扫码登录：

```env
ARTIFEX_AUTH_ENABLED_METHODS=password,feishu,dingtalk,wechat
```

启用 SSO provider 时必须同时填写对应 App ID/App Key、Secret 和 Redirect URI；未知、
空白或缺少凭据的配置会让应用在 Settings 初始化时失败。`GET /api/v1/auth/methods`
公开返回当前可展示的按钮；密码登录、SSO 授权和绑定入口仍会在服务层再次校验白名单。
禁用 provider 不删除既有绑定，已登录用户仍可查询或在保留其他可用方式的前提下解绑。
全新数据库仍需先启用 `password` 完成一次性 owner 初始化；owner 主动绑定可用 SSO 后，
才可以安全地从白名单移除 `password`。若首次 owner 尚未生成却禁用密码，启动会明确失败，
不会生成一个无法使用的初始凭据。

第三方登录和账号绑定使用以下接口：

```text
GET    /api/v1/auth/sso/{provider}/authorize
GET    /api/v1/auth/sso/{provider}/callback
POST   /api/v1/users/me/sso-identities/{provider}/authorize
GET    /api/v1/users/me/sso-identities
DELETE /api/v1/users/me/sso-identities/{provider}
```

OAuth state 只以 SHA-256 摘要保存在 PostgreSQL，包含服务端确定的 `login`/`bind`
操作、绑定用户和允许的跳转目标，并且短期、一次性消费。授权入口同时设置只发往对应
provider 回调路径的短期 HttpOnly state Cookie；回调必须通过常量时间比对，防止把其他
浏览器发起的登录或绑定 state 用于当前会话。首次 SSO 登录会创建正常
`User` 和 scoped `AuthIdentity`，但不会创建本地密码；第三方邮箱和手机号只作为可选
资料保存，绝不据此静默合并已有账号。`wechat` 专指微信开放平台网站应用，企业微信
应使用独立的 `wecom` provider 和身份作用域。

## 健康检查

启动完成后，可以访问健康检查接口：

```text
http://127.0.0.1:8000/api/v1/health
```

如项目启用了依赖服务检查，也可以访问：

```text
http://127.0.0.1:8000/api/v1/health/dependencies
```

该接口用于检查 PostgreSQL、Neo4j、Qdrant，以及 `agent`、`job`、`resume` 三路 LLM
是否可以正常连接。`data.dependencies.llm.profiles` 下会分别返回三路探针结果；
只要任一路 LLM 失败，聚合的 `llm.status` 和整体依赖状态都会标记为 `error`/`unhealthy`。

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

领域是独立的 Workspace 字典资源，不是岗位子资源。通过 `POST /api/v1/fields` 创建的领域
立即为 `published`，下一个岗位导入任务会自动读取全部 `published` 领域并将其作为本次
LLM 抽取的允许集合，无需重启服务。通过 `POST /api/v1/fields/{code}/archive` 归档后，
领域不再进入新任务，但历史岗位引用仍然保留。

领域 `code` 是不可变稳定标识。`PATCH /api/v1/fields/{code}` 允许修改未归档领域的
展示名称和说明；归档领域不可直接修改。岗位和图谱对外仍使用简单的领域 code 字符串。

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

## Agent 设置与验收

Agent 使用 PostgreSQL 保存 Session、Run、Message、RunEvent、RunLease、Outbox、
Workspace 事件流，以及 ToolInvocation、ActionRequest、ActionDecision 和 ToolReceipt。
当前生产 Registry 精确注册五个 Tool：R1 `jobs.search@1` 按 ID、名称包含匹配、领域、
级别和技能组合查询已发布 JD。图谱新鲜时它用 Neo4j Skill/Field 关系生成候选，返回前仍由
PostgreSQL 校验精确已发布版本；图谱未同步或 Neo4j 不可用时自动回退到索引化 SQL。结果
使用固定上限和批量详情装载，不执行全量 COUNT/OFFSET，并只返回有界岗位安全投影；
R2 `data_sources.create@1`、`job_postings.import@1`、`graphs.generate_job@1` 与
`matching.create_match@1` 必须等待正式 Human Decision。JD 导入批准后只创建 ImportTask，
由现有 ImportWorker 继续抽取；岗位图谱批准后只原子投递 `job.published` Outbox，Neo4j
写入由 GraphSyncWorker 完成；匹配 Tool 只创建绑定精确资源版本的派生分析记录，不代表
录用或淘汰决定。LangGraph
PostgreSQL Checkpoint 使用同一个 PostgreSQL 目标，但
其官方 checkpoint 表由独立的运维命令初始化；应用启动和 Agent Worker 不会自动调用
`AsyncPostgresSaver.setup()`。

Planner 会看到当前运行时注册且符合权限/风险上限的精确版本 Tool，并根据当前用户消息
自动决定直接答复、追问或提议 Tool。对于四个 R2 Tool，模型提议后还会在 Tool 预算
计数、事件和 Action 持久化之前执行独立的显式意图决策；`workflow_name` 和 `purpose`
不能替代用户明确要求创建数据源、人岗匹配、JD 导入或岗位图谱生成。这层动态决策不替代 Tool 调用时的
Workspace/RBAC、风险、正式审批、资源版本绑定和执行前重验。

### 初始化顺序

在 `backend/` 目录、`.env` 已配置且 PostgreSQL 已启动后，按以下顺序执行：

```bash
# 1. 安装依赖
uv sync --group dev

# 2. 创建/升级 ARTIFEX 业务表和 Agent 控制面表
uv run alembic upgrade head

# 3. 初始化或升级 LangGraph PostgreSQL checkpoint 表，并复核 schema
uv run python tools/setup_agent_checkpoints.py

# 4. 初始化/升级 Neo4j schema
uv run python tools/neo4j_migrate.py upgrade head
uv run python tools/neo4j_migrate.py check
```

`setup_agent_checkpoints.py` 使用当前 ARTIFEX 配置中的 PostgreSQL 连接信息，使用
PostgreSQL advisory lock 串行化 setup，并在完成后验证 checkpoint schema 版本。该命令
可以重复执行；如果多个部署进程同时执行，只有持有 setup lock 的进程会修改 schema。
目标数据库或 `.env` 发生切换后，应重新确认命令连接到预期的 PostgreSQL，而不是只看
本地默认值。

### 本地开发认证

严格本机开发可以使用 README 前文的 `dev_auto_login` 配置：

```dotenv
ARTIFEX_ENV=development
ARTIFEX_AUTH_MODE=dev_auto_login
ARTIFEX_AUTH_DEV_WORKSPACE_ID=ws_default
ARTIFEX_AUTH_DEV_ORGANIZATION_ID=org_default
```

此模式只允许来自 `127.0.0.1` 或 `::1` 的开发请求。HTTP 请求可以使用配置的开发
Workspace；生产式调用仍建议显式带 `X-Workspace-ID`。WebSocket 的 `workspace_id`
必须通过查询参数传入，但服务端会重新校验 Workspace 成员关系和 `agent.run` 权限。
Agent API 不接受 API Key：

- 正式登录的 HTTP 写请求使用 Session Cookie，并在需要时携带 `X-CSRF-Token`；本地
  `dev_auto_login` 可省略这些凭证；
- WebSocket 使用现有 Session Cookie，并校验同源 `Origin`；
- WebSocket 是只下行连接，创建、回答、暂停、恢复和取消都必须使用 HTTP。

非开发环境请使用正式登录 Session，并在所有 Agent HTTP 请求中明确发送
`X-Workspace-ID`。不要把真实 Cookie、CSRF Token、API Key 或 LLM Key 写入命令行、
README 或测试报告。

### 启动与健康检查

完成上述初始化后启动 API：

```bash
uv run uvicorn artifex.main:app --reload
```

如果需要一次性验收“应用 lifespan + Agent Worker + 真实 HTTP/WebSocket”，可以让
验收工具自动启动并回收一个独立 API 进程。它默认只启动 Agent Worker，避免导入、图谱
等无关 Worker 干扰；它不会自动执行迁移或初始化 checkpoint 表：

```bash
uv run python tools/run_agent_e2e.py --write --confirm-write
```

`--write` 会在指定 Workspace 留下 Session、Run、Message 和事件，并调用配置的 Agent
LLM；脚本会等待 `run.started`，因此 Run 创建成功同时证明 checkpoint、Run lease 和
Agent Worker 已经通过启动就绪检查。只想验证服务和 HTTP/WebSocket 读路径时，省略
`--write` 即可。

先检查基础服务和依赖：

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/health/dependencies
```

`/api/v1/health/dependencies` 应至少报告 PostgreSQL、Neo4j、Vector Store 和 LLM
为 `ok`。如果 Agent Run 创建返回 checkpoint 未就绪或 `503`，优先确认：

1. `uv run alembic upgrade head` 已连接到应用实际使用的数据库；
2. `uv run python tools/setup_agent_checkpoints.py` 已成功输出 checkpoint schema 版本；
3. API 进程重启后读取的 `.env` 与 setup 命令使用的是同一份配置；
4. Workspace `ws_default` 存在，当前请求的 Workspace 权限包含 `agent.run`。

### Agent API smoke 验收

默认 smoke 测试是只读的，不创建 Session、Run、Message 或控制回执：

```bash
uv run python tools/test_agent_api.py
```

它会检查健康状态、运行时 OpenAPI 中的 12 个 Agent HTTP 路由及 operationId/鉴权声明、
成功和错误 envelope、查询参数及请求体校验、幂等键缺失、未知资源 404、无效 Session/API
Key、跨 Workspace、Workspace 事件分页与精确游标恢复、WebSocket `connection.ready`、
未来游标 resync、无效 Origin、只下行约束和断线重放。默认不等待 30 秒 heartbeat；如需
覆盖 heartbeat：

```bash
uv run python tools/test_agent_api.py --exercise-heartbeat
```

前置条件是 API 已成功启动且 `/api/v1/health` 可访问；如果服务在 lifespan 阶段因
Checkpoint schema 未就绪而退出，脚本会 fail-fast 报告服务不可达，不会把同一个连接问题
扩散成大量伪失败。当前 HTTP/WS 传输边界是：

| 方向 | 接口 | 用途 |
| --- | --- | --- |
| HTTP | `POST /api/v1/agent/sessions` | 创建 Session |
| HTTP | `POST /api/v1/agent/sessions/{session_id}/runs` | 创建并排队 Run |
| HTTP | `POST /api/v1/agent/runs/{run_id}/messages` | 提交结构化追问答案 |
| HTTP | `POST /api/v1/agent/runs/{run_id}/pause` | 暂停 Run |
| HTTP | `POST /api/v1/agent/runs/{run_id}/resume` | 恢复 Run |
| HTTP | `POST /api/v1/agent/runs/{run_id}/cancel` | 取消 Run |
| GET | `/api/v1/agent/actions/{action_id}` | 查看本人 Action 的安全摘要、版本与摘要绑定 |
| HTTP | `POST /api/v1/agent/actions/{action_id}/decision` | 提交正式 Human approve/deny；只唤醒 Run，不在 HTTP 内执行 Tool |
| GET | `/api/v1/agent/sessions/{session_id}/messages`、`/agent/runs/{run_id}`、`/agent/runs/{run_id}/events` | 首次加载和断线恢复 |
| GET | `/api/v1/agent/events?after_sequence=` | Workspace 事件历史恢复 |
| WebSocket | `/api/v1/agent/events?workspace_id=&after_sequence=` | 实时事件下行 |

完整写入场景必须显式确认，因为会在目标 Workspace 中留下持久化测试数据，并可能
调用 LLM：

```bash
uv run python tools/test_agent_api.py --write --confirm-write
```

如果要继续测试“结构化提问 → durable wait → HTTP 回答 → 幂等重试”的完整路径：

```bash
uv run python tools/test_agent_api.py \
  --write \
  --confirm-write \
  --exercise-input
```

在已经手工启动 API 的情况下，也可以直接给现有脚本增加 Worker 领取检查：

```bash
uv run python tools/test_agent_api.py \
  --write \
  --confirm-write \
  --exercise-worker
```

测试脚本不会自动清理写入的 Session、Run 或事件；请只在专用开发 Workspace 执行写入
模式，并在执行前确认数据库备份和 Workspace 选择。API 的请求/事件 schema、恢复规则
和鉴权细节见 [`docs/architecture/agent-frontend-api.md`](../docs/architecture/agent-frontend-api.md)。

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

## 自动生效、归档和图谱构建

AI 抽取在 JSON/Pydantic、Evidence、规范化和技能解析通过后直接写入当前生效结果，
不再进入 `review-items` 审核队列。简历目录外技能和 canonical Skill 同样直接生效，
不再提供简历技能候选的 approve/reject 接口。Agent 的 `ActionRequest` / `Decision`
属于独立的人类行动审批链，本次不受影响。

五类业务对象分别提供显式归档接口：

- `POST /api/v1/jobs/{job_id}/archive`
- `POST /api/v1/jobs/{job_id}/unarchive`
- `POST /api/v1/skills/{skill_id}/archive`
- `POST /api/v1/skills/{skill_id}/unarchive`
- `POST /api/v1/fields/{code}/archive`
- `POST /api/v1/fields/{code}/unarchive`
- `POST /api/v1/resumes/{resume_id}/archive`
- `POST /api/v1/resumes/{resume_id}/unarchive`
- `POST /api/v1/resume-skills/{resume_skill_id}/archive`
- `POST /api/v1/resume-skills/{resume_skill_id}/unarchive`

归档是软删除：目录对象写入 `archived`，简历写入 `deleted_at`，简历技能写入
`is_active = false`。岗位归档同时写入 `job.archived` Outbox 事件，后台 Worker 会把
岗位、技能、证据、来源以及 `REQUIRES`、`PREFERS`、`SUPPORTED_BY` 等关系写入 Neo4j，
并在成功后把事件标记为 `processed`。

未被合并的 canonical Skill 可取消归档，恢复为 `published` 并写入
`skill.published` Outbox 事件；已合并的来源 Skill 保持归档状态。

岗位取消归档会恢复当前版本的 `published` 状态并写入 `job.published` Outbox 事件；
简历取消归档会清除 `deleted_at` 和 `purge_after`，简历技能取消归档会恢复
`is_active = true`。已合并的简历技能来源同样不能取消归档。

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

### 历史状态迁移

`20260816_0038_remove_extraction_review_workflows` 会把旧的草稿、待审核、已批准和
已驳回数据迁移为当前 `published` 快照，并把旧的简历技能审核候选物化为正式简历技能。
新业务不要再调用 `set_review_status.py` 制造审核队列；资源停用使用上面的五个归档接口。

### 全链路自动化测试与数据库导出

在 `backend/` 目录执行下面一条命令，会走真实的
`DataSource -> JD 导入 -> LLM 抽取并自动发布 -> Outbox ->
Neo4j` 链路。每个导入 task 终态后，脚本会先等待
Job 发布 Outbox，证明抽取结果没有等待 skill merge；之后才等待后台
`skill.resolution.requested` 和它产生的 `skill.merged` 图事件，再重新读取最终
canonical skill ID 做图谱验证。每次运行都会在目标确认后先复用 `clear_graph.py` 和
`clear_database.py`，依次清空 Neo4j 业务图与 PostgreSQL 业务表；Schema、约束、
索引及 migration 记录会保留。清理完成后，脚本重新写入代码中硬编码的 31 个领域，
不读取 YAML；成功后把 PostgreSQL 全部 ORM 表导出为逐表 JSONL，并把 Neo4j 全图
和本次岗位子图导出为 JSON，同时生成一个无需安装依赖、可离线打开的交互式图谱
HTML：

```bash
uv run python tools/run_pipeline_e2e.py -y --input input_jobs.jsonl
```

E2E 只接受本地 `.jsonl` 或 `.json` 文件，不再从 Label Studio 获取数据。新版
JSONL 每个非空行必须是一个直接包含 JD 文本的 JSON 对象；旧版 JSON 兼容单个 JD
对象或 JD 数组。文本字段支持 `raw_text`、`annotation_text`、`jd_text`、`text`，
并可选传入 `title`、`company`、`location`、`url`、`published_at`。例如：

```jsonl
{"title":"数据工程师","raw_text":"使用 Python 构建数据管道。","company":"Example"}
{"raw_text":"后端工程师\n负责 API 服务开发。","location":"Shanghai"}
```

这些是本地 E2E 文件的归一化输入；脚本提交到
`POST /api/v1/imports/job-postings` 时只发送 `external_id`、完整 `raw_jd` 以及
当前 API 允许的来源元数据，不会把 `title`、`company`、`location` 或任何岗位编号
作为岗位结构化字段传入后端。

```bash
uv run python tools/run_pipeline_e2e.py -y --input /path/to/jobs.jsonl
```

上次 50 条 E2E 数据也可以直接复用旧版文件：

```bash
uv run python tools/run_pipeline_e2e.py -y \
  --input /Users/zyw/Desktop/ARTIFEX/ARTIFEX/outputs/pipeline-e2e/20260730T004140-89669833/input_jobs.json
```

输入的 JD 会在同一个 import task 中并发抽取。不同 `(source_id, external_id)` 即使
岗位名称相同，也会创建独立 Job；只有清洗后内容完全相同的输入才复用同一次抽取。
脚本会校验不同来源不得错误落入同一个 Job 的多个版本，并只发布每个 Job 的 current
JobVersion；共享 Skill 和完全相同内容复用的 JobVersion 只发布一次。报告中的技能统计
以本次发布岗位的技能引用为准：`total_skills` 是唯一技能数，`skill_reuse_rate` 是
“重复技能引用次数 / 技能引用总次数”，每个唯一技能的首次引用不计为复用。单条 LLM 抽取
失败时，脚本默认最多执行 3 次 import attempt，后续只重试失败项，已成功项不会重复
调用模型；可用 `--max-import-attempts` 调整。批量导入与 Outbox 默认超时为 3600 秒，
可用 `--timeout-seconds` 调整。单条完整 LLM 抽取（含结构化输出重试）的总时限为
岗位抽取 profile 的 `settings.timeoutSeconds * (settings.maxRetries + 1)`，避免流式响应持续
回传时无限阻塞整批任务。普通字段校验错误会携带原答案执行局部 repair；检测到规范化技能重复、
证据 ID 重复、Provider 长度终止或循环片段时，会丢弃坏答案上下文，改从原始 JD 全量重新生成，
并进入可复现的备用解码轨道：若生产 profile 显式配置了零温度和 seed，重生成会按尝试次数使用
`temperature=0.2/0.4/...`（最高 0.6）以及确定性派生的新 seed，避免固定采样复现同一坏答案。
首次请求和普通 repair 的生产参数不变；所有有效参数都记录在原始响应审计信息中。整个过程仍受
同一 `maxRetries` 和总时限约束，不会把重复结果直接持久化为成功抽取。

每次运行都会新建 `../outputs/pipeline-e2e/<run-id>/`，不会覆盖旧结果。核心文件：

- `input_jobs.jsonl`：本次实际导入的规范化 JD，每行一个 JSON 对象；
- `report.json`：阶段、资源 ID、依赖状态、审核迁移、Outbox、最终校验结果及
  `skill_metrics`（技能总数、技能引用数和技能复用率）；
- `api_transcript.json`：本次调用的 API 请求与响应；
- `postgres/*.jsonl` 与 `postgres/manifest.json`：PostgreSQL 全量内容和行数/hash；
- `neo4j/full_graph.json`、`neo4j/job_graphs.json` 与
  `neo4j/manifest.json`：Neo4j 全图、本次全部 current 岗位子图和统计。
- `neo4j/graph.html`：自包含的 Neo4j 图谱网页，支持节点与关系类型筛选、搜索、
  缩放、拖拽、详情查看和表格替代视图，并展示技能总数与技能复用率；不依赖 CDN
  或本地服务。

不加 `-y` 时必须输入目标 PostgreSQL/Neo4j 数据库名称确认清库与写入；`-y` 仅用于
独占的开发/测试数据库。脚本在 `ARTIFEX_ENV=production` 或 `prod` 时拒绝运行。
`report.json` 的 `cleanup` 字段会记录两库清理前后的节点、关系和行数。导出内容
可能包含原始 JD、LLM 响应和证据文本，应按敏感数据保管，不要提交到 Git。

## 运行测试

### 简历解析一键 E2E

从 `backend/` 目录执行。脚本会在进程内启动真实 FastAPI lifespan 和
`ResumeWorker`，通过公开 HTTP 接口上传一份简历并等待解析完成；不会清空数据库，
也不会删除上传的简历文件。

```bash
uv run python tools/run_resume_e2e.py --input /path/to/resume.pdf
```

支持 PDF、DOCX、TXT 和 Markdown。默认等待 300 秒，报告写入
`../outputs/resume-e2e/<run-id>/`；可用 `--timeout-seconds` 和 `--poll-interval`
调整等待参数。解析结果在 `result.json`，完整诊断在 `report.json`。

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

## 基于来源网址发现新岗位

创建数据源时可同时提交 `allowed_domains`、`endpoints`、抓取周期和是否启用采集。
实现不按招聘网站域名编写适配器：每个入口先由 `WebSearchService` 调用 Crawl4AI
获取渲染后的 HTML，并在白名单域名内观察公开 JSON 响应。GET API 可做无凭据探测；
页面自身发起的 GET/JSON POST 先经过脱敏，用于识别分页字段；需要浏览器签名或会话
的接口只在内存中改写 URL 和嵌套请求体，不持久化 Cookie 或会话。若同一个 POST
经过无 Cookie、无凭据的安全 HTTP 回放仍能获取完整岗位正文，则自动切换到 HTTP，
只保存通过敏感字段检查的公开筛选和分页参数，避免每翻一页重新加载浏览器。随后根据
Schema.org、重复稳定身份、详情链接和通用 JSON 字段结构生成声明式 Crawl Profile。
Agent LLM 也可生成相同 Schema 的 Profile；若模型超时或输出不合规，通用结构推断会
回退接管。无论来源为何，Profile 必须先通过列表回放、身份唯一性、可导入正文或详情页
回放验证才会激活。

分页推断不依赖公司名称或域名，统一覆盖 `page`、`pageNum`、`pageIndex`、`curPage`
等页码，`offset`/`start`/`skip` 游标偏移，以及 URL 查询和请求体中的
`pageSize`/`limit`/`max_results`，包括 `{"page":{"pageNo":1,"pageSize":10}}`
这类嵌套结构。
自动发现的接口优先用每页 200 条回放；如果站点不接受，依次回退到 100、50、20 和站点
原始页大小，并只持久化真实回放成功的容量。明确配置的请求容量保持不变。
无法脱离浏览器的站点复用短生命周期、按来源及域名策略隔离的页面，点击站点原生的
下一页控件并恢复经过验证的公开筛选条件；两次请求之间禁止该页面继续发起网络请求，
缺少安全翻页控件时自动回退到完整页面加载。单个捕获响应和一轮响应总量均限制在 2MB，
因此包含完整岗位描述的大分页不会被旧的 512KB 阈值误判为不可采集。
响应中的 `total`/`count`、`totalPages`/`pages`、`hasNext` 和服务端实际返回的每页
容量会自动推断。真实总量优先于互相矛盾的 `hasNext=false` 或过期总页数；首次响应
确定有效容量后会跨页保持，避免最后一页记录较少时误判分页进度。offset 按真实返回
记录数递增，跨页岗位身份去重，并拒绝重复页或重复游标。单个 endpoint 默认最多
100 页；站点总量要求更多页面时会自动扩展，最多 500 页。

Profile 不允许保存 Cookie、Token、签名查询参数、任意 JavaScript 或跨白名单地址；
动态 API 中观察到的凭据会在离开 Crawl4AI 适配层前删除。站点要求登录、验证码或私有
API 凭据时会明确失败，不会把当前浏览器会话固化为采集规则。Crawl4AI 与普通 HTTP
抓取共用按域名的并发、最小请求间隔和 `429 Retry-After` 冷却。对已有激活 Profile
的来源，超时、429、5xx 或 robots.txt 临时不可达会提前进入退避重试，不必等待完整
抓取周期；默认从 30 秒指数增长并封顶 1 小时。持久化错误会删除 URL 查询参数、
凭据、邮箱和手机号。
之后可以通过以下 HTTP API 控制和查询：

```text
POST /api/v1/data-sources/{source_id}/probe
POST /api/v1/data-sources/{source_id}/discovery-runs
POST /api/v1/data-sources/{source_id}/reprofile
GET  /api/v1/discovery-runs/{run_id}
GET  /api/v1/job-source-bindings/{binding_id}/locators
POST /api/v1/job-source-bindings/{binding_id}/resolve-locator
```

腾讯招聘只是一个真实黑盒回归样例，不存在腾讯域名或接口路径特判。可按“首页探测 +
列表发现”两个 Endpoint 注册：首页用于检测入口可达性，岗位发现以 `search.html` 为准；
某个 Endpoint 不支持岗位回放时，不会阻止同一 DataSource 中其他已验证 Endpoint 激活：

```json
{
  "name": "腾讯招聘",
  "source_type": "company_site",
  "base_url": "https://careers.tencent.com/home.html",
  "trust_level": "high",
  "allowed_domains": ["careers.tencent.com"],
  "crawl_enabled": true,
  "crawl_interval_seconds": 3600,
  "endpoints": [
    {
      "name": "招聘首页",
      "url": "https://careers.tencent.com/home.html",
      "endpoint_type": "auto",
      "fetch_mode": "auto",
      "priority": 200
    },
    {
      "name": "岗位列表",
      "url": "https://careers.tencent.com/search.html",
      "endpoint_type": "search",
      "fetch_mode": "browser",
      "priority": 100
    }
  ]
}
```

部分服务端渲染页面只提供 `<button>` 翻页，不会在首次打开时暴露列表接口。这种
情况可将已验证的公开 API 声明在 endpoint 的 `scope.request` 中：支持有界 JSON/form
POST，只允许同源、没有查询参数的公开页面 Referer，并拒绝凭据、Cookie、Token、
签名和任意请求头。以下示例的每页 20 条是网站明确接受的容量，不会被自动升级：

```json
{
  "url": "https://talent.baidu.com/httservice/getPostListNew",
  "endpoint_type": "api",
  "fetch_mode": "http",
  "scope": {
    "request": {
      "method": "POST",
      "encoding": "form",
      "referer": "https://talent.baidu.com/jobs/list",
      "body": {
        "recruitType": "GRADUATE",
        "workPlace": [],
        "pageSize": 20,
        "keyWord": "",
        "postType": [],
        "curPage": 1,
        "projectType": ""
      }
    }
  }
}
```

若要为来源 Profile 生成单独选用模型，请在 `llm.json` 增加一个 profile，并让
`ARTIFEX_LLM_SOURCE_PROFILE_PROFILE` 选择它。密钥只放 git-ignored 的 LLM JSON 或生产
secret mount，绝不要写入 DataSource、业务 Profile 或源码：

```json
{
  "profiles": {
    "source-profile": {
      "model": "provider-id/catalog-model#variant",
      "settings": {"reasoningEffort": "low"}
    }
  }
}
```

可重复运行腾讯、Greenhouse、Workable、Ashby 等公开招聘页面的 Crawl4AI 黑盒实测；
该工具只输出耗时、内容大小、稳定身份提示数和脱敏后的公开 JSON Endpoint，不保存
岗位正文或浏览器凭据：

```bash
uv run python tools/evaluate_source_discovery_live.py --allow-fake-ip-proxy
```

加上 `--profile` 会关闭 LLM、强制走通用确定性推断，并验证列表回放、真实分页、
详情正文和前三条岗位元数据；这用于证明规则不是靠某次模型猜测才能工作。默认实测
三页，可通过 `--pages` 调整到 1-500 页；结果分别输出站点真实总量、每页容量、
实际页数、每页耗时、跨页唯一岗位数和是否已扫描完全部岗位。例如：

```bash
uv run python tools/evaluate_source_discovery_live.py \
  --profile --pages 3 --site tencent-search --allow-fake-ip-proxy
```

验证器还内置 vivo、OPPO、小红书、哔哩哔哩、滴滴、快手等多个官方招聘入口，以及
Greenhouse、Workable、Ashby 等通用招聘平台。可以一次检查多家公司，并且使用与
真实数据源一致的 `auto` 抓取模式：静态页面优先使用 HTTP，动态页面再升级到浏览器
并捕获站点自身的 GET/POST 招聘响应。

```bash
uv run python tools/evaluate_source_discovery_live.py \
  --profile --pages 100 \
  --site vivo-social \
  --site oppo-social \
  --site xiaohongshu-social \
  --site bilibili-social \
  --site didi-social \
  --allow-fake-ip-proxy
```

通用 Profile 会按正文完整性、真实职位集合语义和接口字段质量选择招聘响应，避免
把职位分类、城市筛选、封面图片等接口误识别成岗位列表；同时识别 `Duty`、`Require`、
`jobDuty`、`job_desc`、`jobRequirement`、`mainBusiness` 等职责与要求字段，合并
多段正文、展开多城市数组、优先选择实际有值的大小写变体，并解析秒或毫秒时间戳。
列表接口没有正文时，还会把真实岗位编号和渲染页面中的同域详情链接交叉匹配，推断
可复用的详情 URL 模板。只有模板通过域名白名单、敏感参数检查、真实页面回放及岗位
身份验证，才能作为无正文列表的导入路径。
临时抓取/robots 失败标记为 `degraded`，完整的入口错误代码与可重试状态保留在
失败运行的 `stats.endpoints`，不会将短暂故障直接误判为永久 `unsupported`。

`CrawlRun.status=succeeded` 表示来源列表扫描已经结束；只有响应中的
`candidate_processing_complete=true` 才表示该运行关联的新候选已经由现有
ImportWorker 完成首次导入，或进入不可重试的失败终态。`new_jobs_created` 只统计
真实落库并建立 `job_source_binding` 的岗位，不把 queued 当作完成。

调度器除日常增量扫描外，默认每 24 小时为每个启用来源安排一次完整扫描，周期由
`ARTIFEX_SOURCE_DISCOVERY_FULL_SCAN_INTERVAL_SECONDS` 调整。只有自然扫描到底且没有
重复页、无效条目或提前停止的 endpoint，才允许把本轮缺失的自动导入岗位追加为
`inactive`。旧数据可先 dry-run 再补登记状态观察方式；该工具不会伪造岗位状态：

```bash
uv run python tools/reconcile_job_status_refresh_states.py
uv run python tools/reconcile_job_status_refresh_states.py --apply
```

人工导入的详情页分类优先使用已匹配目标身份的 JSON-LD `JobPosting`。每次成功探测会
记录正文指纹；同请求 URL、同最终 URL、同分类策略且正文指纹不变时，Worker 追加一条
`PAGE_CONTENT_UNCHANGED` 继承观测并跳过 LLM。页面变化、规则升级、关闭确认进行中或
上次 LLM 暂时不可用时仍会重新分类。

浏览器动态列表页、详情页和定位验证走 `WebSearchService.crawl_page()` 包装的
Crawl4AI；已验证公开 GET/POST 列表接口、robots.txt 读取及既有状态刷新使用安全 HTTP
fetcher。两条路径都执行
域名白名单、DNS/IP、端口、重定向、响应大小和超时校验；默认拒绝内网与 Fake-IP，
不绕过登录、验证码、robots.txt 或访问控制。后台处理需要启用
`ARTIFEX_EMBEDDED_WORKERS_ENABLED=true`。

## 自动修复碎片化技能

`tools/resolve_skills.py` 使用 ARTIFEX OpenFuse（开放世界约束式技能归一融合算法）
的存量融合核心处理技能碎片。它先从 PostgreSQL 读取有效技能和当前岗位版本
上下文，在内存中执行：

1. 多路排序键、固定窗口和固定 `top-k` 的稀疏候选生成；
2. 词形、技能类别、岗位领域、岗位标题和独立证据共现特征；
3. `EXACT`、`RELATED`、`DIFFERENT`、`ABSTAIN` 四类开放世界判定；
4. 使用 `.env` 中同一套 LLM，对有界、无硬 blocker 的语义型 `ABSTAIN` 做结构化复核；
5. cannot-link 与 complete-link 簇修复；
6. 只把最终 `EXACT` 簇交给现有技能合并事务。

正常运行时不需要手工调用脚本：ImportTask 终态 Outbox 会自动触发应用内的
技能解析 Worker；JD 与技能在抽取保存事务中已经发布，后台解析不会阻塞导入完成。
只有完整计划（包括 LLM 分页）结束后，Worker 才在一个事务内应用全部重新校验后的
合并簇。自动 Worker 与本脚本共用
`skill-resolution-run` PostgreSQL advisory lock，因此多进程、多副本以及手工
CLI 同一时刻最多只有一轮全局技能解析。HTTP `POST /skills/merge` 也必须取得
这把锁；自动解析运行期间会返回 `409 SKILL_MERGE_IN_PROGRESS`，从而保证手工
合并不会插入自动解析轮次。

LLM 不会看到全量技能，也不能覆盖 `RELATED`、`DIFFERENT`、用途/版本/组合差异、
语义标点或超大别名分量等安全结论。单轮默认最多复核 64 对，每批最多 16 对、每个
技能最多 5 条聚合岗位语境，Prompt 不超过 24000 字符、输出不超过 4096 tokens；
低于 0.95 的 `EXACT` 自动降回 `ABSTAIN`。模型超时、拒绝、结构错误或合法
`ABSTAIN` 都不会触发合并。每个合法结果（包括 `RELATED`、`DIFFERENT` 和
`ABSTAIN`）都会以“完整 profile 输入指纹 + reviewer 策略指纹”写入
`skill_pair_reviews`。下一轮先短事务读取缓存，只把未复核候选交给 LLM；
模型、endpoint、Prompt、阈值或复核策略改变会自动切换缓存命名空间。写库事务
重读后只重放输入指纹仍一致的结果，并重新执行
complete-link 修复，事务内不会再次等待 LLM。

运行日志和 JSON 报告分别记录 `llm_eligible`（全部可复核对）、`llm_cached`
（本轮指纹缓存命中对）、`llm_selected`
（本轮预算内选中对）、`llm_reviewed`（成功得到合法结构化输出的对）以及
`llm_budget_skipped`（仅因单轮 pair 预算而跳过的对），避免把预算截断误报为全部已复核。
只要 `llm_budget_skipped > 0`，当前 Outbox 请求就会保持 `pending` 并延迟续跑，
不消耗失败重试次数。在 profile 快照稳定时，已持久化结果使后续轮次单调处理
下一页，不会让高分非 `EXACT` 候选反复占满前 64 个名额；分页或失败批次存在时
不会提前写入任何合并。持续导入可能改变
profile 指纹，因此每个 Outbox 请求默认最多续跑 16 页；到达上限仍未排空时，
请求进入 `failed` 并记录 `SkillResolutionLLMContinuationLimitError`，而不是无限消耗额度。

导入抽取和技能复核共享 `ARTIFEX_LLM_CONCURRENCY` 的应用级容量限制。候选窗口、
`top-k`、LLM pair/context、sense 数和簇大小均有不可绕过的固定上限。参数化复杂度为
`O(P*N*logN + P*N*(W+B) + M*D + N*D*C^2)`，且
`D <= K + P*(W+B)`；排序路数 `P`、窗口 `W/B`、候选数 `K` 和最大簇大小
`C` 都是常数上限，因此随技能数 `N` 次二次增长。

先执行完整事务预演：

```bash
uv run python tools/resolve_skills.py --dry-run \
  --report artifacts/skill-resolution-dry-run.json
```

如需对比纯确定性基线，可显式增加 `--no-llm-review`；正常自动 Worker 默认启用复核。

预演会在一个事务中逐簇实际调用别名迁移、岗位关系折叠、Evidence 迁移、审计和
Outbox 写入逻辑，随后整轮回滚，不提交技能、别名、岗位关系、Evidence、审计或 Outbox
业务行；PostgreSQL 自增序列可能正常前移。但默认启用 LLM 时，新的合法复核结果
会提前幂等提交到 `skill_pair_reviews` 缓存，以避免下一次预演或自动任务重复消耗
token；若需要完全无 LLM 缓存写入的纯确定性基线，使用 `--no-llm-review`。
手工 CLI 不会自己循环排空多页 backlog；如果存在 LLM 失败批次或
`llm_budget_skipped > 0`，它会保留报告与成功缓存并以退出码 `2` 结束，提示操作者
在服务恢复后或为下一页重新运行。应用内的自动 Worker 则会通过 Outbox 自动续跑。
确认结果后再应用：

```bash
uv run python tools/resolve_skills.py --apply \
  --report artifacts/skill-resolution-applied.json
```

应用时每个簇都会重新读取当前上下文并重新判定；技能集合、规范目标或 EXACT
关系发生变化时会拒绝过期计划。全部簇复用同一个事务中的
`SkillService.merge_skills()`，最终只提交一次，因此别名、岗位关系、Evidence、
归档状态、审计日志和所有 `skill.merged` Outbox 要么一起成功，要么一起回滚。
`--yes` 仅供已经核对数据库目标的受控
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

* `ARTIFEX_LLM_CONFIG_FILE` 是否指向存在且可读的 JSON
* 所选 profile 的字面量 `apiKey` 是否有效且非空
* profile 是否引用了该 provider 的已声明模型/variant
* `baseUrl` 和模型名称是否受到当前服务支持
* 当前网络是否能够访问对应的 LLM 服务
* profile `settings.timeoutSeconds` 是否过短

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

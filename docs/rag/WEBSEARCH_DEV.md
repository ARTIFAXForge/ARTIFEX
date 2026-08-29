# ARTIFEX 动态优先 WebSearch 与动态知识管线工作说明

更新时间：2026-08-22

> 文档性质：历史累积工程日志。各章的“当前状态”、真实网络结果、模型、耗时和计数
> 均绑定各自日期，不是 2026-08-28 实时监控。当前代码契约需以
> `backend/src/artifex/rag/`、OpenAPI 和新运行产物为准。

## 一、模块定位

`artifex.rag` 是 ARTIFEX 的证据与动态知识支撑层，不直接承担岗位、简历、匹配等业务功能。

搜索结果只能表示“搜索引擎认为某个 URL 可能相关”，不能直接成为技能、关系或图谱事实。完整流程如下：

```text
业务任务 -> 查询规划 -> SearchProvider -> SearchHit
  -> 网页抓取 -> FetchedDocument -> 清洗/归一化/去重/近重复检测
  -> EvidenceSpan -> ClaimCandidate -> KnowledgeCandidate
  -> 多源验证/趋势分析/置信度/Knowledge Gate
  -> 版本化动态知识 -> Graph Projection
```

## 二、代码目录

- `backend/src/artifex/rag/contracts.py`：跨模块数据契约、枚举和任务指标。
- `backend/src/artifex/rag/errors.py`：搜索、抓取、证据和知识存储异常。
- `backend/src/artifex/rag/websearch/`：搜索 Provider、配置、查询规划、缓存、编排、URL 处理、Fetcher 和正文清洗。
- `backend/src/artifex/rag/evidence.py`：内容哈希、精确/近重复检测、来源信任、来源独立性和 EvidenceSpan。
- `backend/src/artifex/rag/dynamicknowledge/`：候选抽取、实体归一化、趋势评分、验证、Knowledge Gate 和版本存储。
- `backend/src/artifex/rag/graphrag/`：动态知识到图投影的统一契约。
- `backend/src/artifex/rag/pipeline.py`：无需真实搜索 API 即可运行的完整 Fixture E2E 流程。

## 三、仓库审计与复用结果

项目已有以下能力，本次直接复用或通过接口接入：

- `httpx2.AsyncClient` 异步 HTTP 客户端；
- `artifex.core.retry.capped_exponential_backoff` 重试工具；
- `artifex.cleaning.markitdown_document` 文档清洗体系；
- `artifex.llm.runtime` 现有 LLM Runtime；
- `models/knowledge_store.py` 中的动态知识来源、文档、实体、关系、证据和版本模型；
- 现有 PostgreSQL Knowledge Repository、Outbox 和 Graph Projection Worker。

本次没有重复建设 HTTP 客户端、LLM SDK、数据库层、知识表或 GraphRAG 全量索引。

## 四、搜索能力

已实现 `SearchProvider`、`FakeSearchProvider`、`MockSearchProvider`、`PlaceholderSearchProvider`、`ProviderRegistry`、`SearchSettings.from_env()`、`QueryPlanner`、`TTLSearchCache` 和 `SearchOrchestrator`。

真实搜索 Provider 未配置时，会明确抛出 `SearchConfigurationError`，不会产生 `AttributeError`、`NoneType` 或未知 500 错误。

支持的配置项：

```env
WEB_SEARCH_PROVIDER=
WEB_SEARCH_API_KEY=
WEB_SEARCH_BASE_URL=
WEB_SEARCH_MODEL=
WEB_SEARCH_TIMEOUT=
WEB_SEARCH_MAX_RESULTS=
WEB_SEARCH_CACHE_TTL=
```

真实配置目前保持为空。查询规划受 `max_queries_per_task` 限制；缓存支持 TTL，并以 Provider、归一化查询、时间范围、域名限制和结果数量构造缓存键。

## 五、网页抓取与清洗

`Fetcher` 支持 HTML、Markdown 和纯文本，并提供请求超时、重试次数限制、响应大小限制、Content-Type 校验、重定向处理和 HTTP 失败分类。单个 URL 抓取失败只记录到任务指标，不会使整个搜索任务失败。

`FetchedDocument` 同时保存 `raw_content` 和 `clean_content`，方便审计和后续定位。HTML 清洗会移除脚本、样式、导航、页脚、表单等非正文内容，并保存内容哈希。

## 六、归一化与去重

URL 归一化会处理 `utm_*` 和常见跟踪参数、fragment、`www` 前缀、尾部斜杠、重复查询参数和默认端口。

近重复检测采用 token Shingling 与 Jaccard 相似度，不依赖额外 embedding。结果包含 `duplicate_cluster_id`、`similarity_score`、`is_near_duplicate` 和 `canonical_document_id`。

## 七、Evidence 与来源独立性

`EvidenceSpan` 保存原文片段、起止偏移、来源 URL、文档 ID、发布时间、抓取时间、来源类型、信任分数和内容哈希，能够定位回原始 `FetchedDocument`。

来源类型包括：

```text
OFFICIAL、STANDARD、ACADEMIC、COMPANY、RECRUITMENT、MEDIA、COMMUNITY、UNKNOWN
```

来源独立性不会简单按照 URL 数量或域名数量计算，而是综合近重复簇、来源类型、域名、内容相似度和来源元数据。低可信来源可以用于发现，高可信来源优先用于确认，但任何来源都不能绕过多源验证。

## 八、动态知识处理

知识处理严格遵循：

```text
FetchedDocument -> EvidenceSpan -> ClaimCandidate
  -> KnowledgeCandidate -> 验证 -> Validated Knowledge
```

已实现 Fixture 抽取器、实体名称标准化、`MCP` 与 `Model Context Protocol` 别名归一化、Evidence 数量统计、来源信任评分、独立来源评分、证据质量评分、抽取评分、新鲜度评分、趋势评分及最终置信度。

生产环境的真实抽取器应复用现有 `artifex.llm.runtime`，输入只能是抓取后的文档和 Evidence，输出只能是候选知识，不能直接输出 accepted 事实。

## 九、Knowledge Gate 与版本存储

状态机：

```text
DISCOVERED -> FETCHED -> EXTRACTED -> VALIDATING -> VALIDATED -> ACCEPTED
```

分支状态为 `REVIEW_REQUIRED` 和 `REJECTED`。版本存储会拒绝未经过 `VALIDATED` 或 `ACCEPTED` 的候选，并保留历史版本和有效时间。`InMemoryVersionedStore` 是领域契约和测试替身，生产持久化应连接项目已有 PostgreSQL Knowledge Repository。

## 十、图投影

`project_candidate()` 只接受已经通过 Knowledge Gate 的候选，输出实体、关系、Evidence ID、置信度和有效时间等 Graph Projection 信息。

本次没有调用 Neo4j，也没有执行昂贵的 GraphRAG 全量重建。生产写入应继续通过现有 Graph Projection、Outbox 和 Worker 边界完成。

## 十一、测试与验证结果

新增测试文件：`backend/tests/unit/test_dynamic_rag_pipeline.py`。

覆盖 Provider 配置、Fake Provider、查询缓存、URL 归一化、HTML 清洗、内容哈希、近重复检测、Evidence 定位、实体别名归一化、Knowledge Gate、版本存储，以及 FakeSearchProvider 到 Graph Projection 的完整 E2E。

执行结果：

```text
RAG 单元测试：5 passed
Graph Projection 回归测试：4 passed
数据库迁移审计：18 passed
Ruff 静态检查：通过
Python compileall：通过
```

测试运行期间只出现 pytest 缓存目录权限警告，不影响测试结果。

## 十二、当前状态与后续接入

此前阶段已完成真实搜索 Provider 接入前的领域工程骨架和 Fake E2E 验证；生产接线详见第十三节。

真实搜索服务接入还需要：

1. 设置 `WEB_SEARCH_PROVIDER`、`WEB_SEARCH_API_KEY` 和 `WEB_SEARCH_BASE_URL`；
2. 实现对应 Provider 的 `search()` 方法；
3. 将 Provider 注册到 `ProviderRegistry`；
4. 使用第十三节的 PostgreSQL 适配器接入运行任务；
5. 完成动态知识 Outbox 到专用 Graph 投影消费器的后续接线。

本次明确未做大规模静态知识库建设、ESCO/O*NET 全量导入、真实付费搜索调用、真实 API Key 配置、GraphRAG 全量重建、将搜索结果直接写入图谱，以及将 LLM 输出直接视为事实。

```text
STATUS: DOMAIN_PIPELINE_READY
```

## 十三、生产级闭环补充（2026-08-22）

本次补齐了领域契约到生产基础设施的接线，没有重新设计原有 WebSearch 或 Dynamic Knowledge 契约。

### 1. 新增生产适配

- `backend/src/artifex/rag/production.py`：真实 Structured LLM Runtime 适配器和 `PostgresVersionedKnowledgeStore`。
- `backend/src/artifex/rag/service.py`：`DynamicKnowledgeService.run()` 生产可调用入口。
- `backend/src/artifex/llm/prompts/dynamic_knowledge.py`：版本化动态知识抽取 Prompt。
- `backend/src/artifex/ioc/provider.py`：通过现有 Dishka 容器注入 LLM Runtime、PostgreSQL Session 和 Outbox。
- `backend/src/artifex/storage/postgres/knowledge_store.py`：增加当前关系查询和实体写入辅助方法。

### 2. PostgreSQL 长期存储

`PostgresVersionedKnowledgeStore` 只接受 `ACCEPTED` 候选，复用现有 `KnowledgeDocument`、`KnowledgeEntity`、`KnowledgeRelation`、`EntityEvidence`、`KnowledgeVersion` 和 `KnowledgeStoreRepository`，没有新增知识表，也没有新增 Migration。

每条长期 Evidence 保存：来源 URL、文档 ID、Evidence 偏移、来源类型、信任分数、内容哈希和版本 ID。实体按工作区、标准名称和实体类型复用；同一关系只保留一个当前有效边，旧边通过 `valid_to` 关闭。

### 3. LLM 生产接线

`DynamicKnowledgeLLMExtractor` 只调用项目已有 `StructuredLLMRuntime.run()`，不创建第二个 OpenAI Client。输入严格是 `FetchedDocument + EvidenceSpan[]`，输出严格是 Pydantic `DynamicKnowledgeExtraction`，内部包含结构化 `DynamicKnowledgeClaim[]`。

结构化校验覆盖：空 subject/object、未知关系、空 Evidence、Evidence 无法回溯、LLM 超时、Runtime 异常和重试。每个 Claim 转换为 `ClaimCandidate` 时必须具有非空 `evidence_ids`，并记录模型、Prompt 版本、Schema 版本、请求数、输入输出 Token 和耗时。

### 4. 两次运行演化

新增生产适配测试验证：

- 第一次运行创建实体、关系、版本、Evidence 和 Outbox 事件；
- 第二次运行复用原实体，不创建重复当前关系；
- 旧 `KnowledgeVersion.valid_to` 和旧关系 `valid_to` 被关闭；
- 新版本号递增；
- Evidence 持续追加；
- 每个版本产生稳定、幂等的 `evt_knowledge_projection_<version_id>` Outbox 事件。

### 5. 拒绝隔离与 Gate

`REVIEW_REQUIRED`、`REJECTED` 候选会在进入 PostgreSQL 适配器时被拒绝，不创建正式关系、不创建正式 Evidence、不发布正式知识 Outbox 事件。只有 `VALIDATED -> ACCEPTED` 才能进入长期知识存储。

### 6. Outbox 与 Graph 边界

Accepted 知识已经通过现有 `OutboxRepository.enqueue_knowledge_projection_required()` 写入事务性 Outbox，采用稳定事件 ID 保证幂等。本次没有重新实现 Graph Worker，也没有在 RAG 中直接调用 Neo4j。

审计当前仓库后确认：现有 `GraphProjectionWorker` 主要消费 `graph_projection_states`，现有 `GraphSyncWorker` 的事件列表也未包含 `GRAPHRAG_EXPORT_REQUIRED` 的动态知识投影处理。因此本次已完成 PostgreSQL -> Outbox 接线，但真实 Outbox -> 动态 Graph Projection Worker -> GraphRAG Retrieval 仍需项目后续增加专用消费适配；没有把这部分未运行能力伪装成 PASS。

### 7. 测试结果

```text
动态 RAG 原有测试：5 passed
生产适配测试：4 passed
IOC / Graph Projection / Worker / Migration 回归：30 passed
Ruff：通过
Python compileall：通过
```

本次仍为 `NO NEW MIGRATION`。真实 PostgreSQL、真实 LLM Provider 和 Neo4j 增量 Retrieval 未在当前环境执行，因此最终状态更新为：

```text
PRODUCTION_DYNAMIC_KNOWLEDGE_READY
GRAPHRAG_RUNTIME_PENDING

## 十五、Alibaba Cloud IQS 真实 WebSearch Provider 接入（2026-08-22）

本次按 Provider 接入要求完成 Alibaba Cloud IQS `LiteAdvanced` 适配，未新增其他搜索服务，也未重建已有自然语言任务、Fetcher、Evidence、Gate、PostgreSQL 或 Outbox 链路。

### 1. 代码与配置

- 新增 `backend/src/artifex/rag/websearch/aliyun_iqs.py`：`AliyunIQSSearchProvider`。
- `SearchSettings` 支持 `ALIYUN_IQS_ENGINE_TYPE`，默认并校验为 `LiteAdvanced`。
- `create_search_provider()` 根据 `WEB_SEARCH_PROVIDER=aliyun_iqs` 创建真实 Provider。
- 使用项目现有 `httpx2.AsyncClient`，没有引入 `requests` 或第二套 HTTP 基础设施。
- API Key 只从 `backend/.env` 的 `WEB_SEARCH_API_KEY` 读取，不进入源码、测试、报告或错误消息。

### 2. 请求与响应映射

IQS 请求固定使用 `/search/unified`，请求体包含 `engineType=LiteAdvanced` 以及关闭正文和摘要、开启 rerankScore 的 `contents` 配置。`max_results` 被限制在 1~50；`time_range` 支持 `Nd`、日期区间和斜杠日期区间，并动态转换为 `startPublishedDate/endPublishedDate`。允许/阻断域名分别映射为 `includeSites/excludeSites`。

IQS `pageItems` 只映射成现有 `SearchHit`，复用现有契约，不创建 Provider 专用 Hit 类型。标题、链接、snippet、排序、rerankScore 和搜索元数据被保留；snippet 明确不转换成 Evidence。

### 3. 错误、重试与缓存

401/403 映射为配置或权限错误；429 映射为限流错误；5xx 映射为上游 Provider 错误；超时和网络错误分别映射为可识别错误。429、5xx、超时和临时网络错误按现有 `capped_exponential_backoff` 重试，400/401/403/malformed JSON 不进行无意义重试。缓存继续使用 `TTLSearchCache`，其 key 包含 Provider、查询、时间范围、域名策略和结果数量。

### 4. 真实 Smoke 结果

已使用本地 `backend/.env` 执行一次真实 IQS 请求：

```text
provider: aliyun_iqs
engine: LiteAdvanced
query_count: 1
successful_requests: 1
result_count: 5
first_result_has_url: true
snippet_only_not_evidence: true
```

脱敏明细见：

- `aliyun_iqs_live_report.md`
- `aliyun_iqs_live_report.json`

### 5. 测试与状态

- `test_aliyun_iqs_provider.py`：14 passed
- 既有自然语言发现测试：13 passed
- Ruff：通过
- 数据库迁移：`NO NEW MIGRATION`

```text
ALIYUN_IQS_PROVIDER_READY
REAL_SEARCH_RUNTIME_PASS
REAL_WEBSEARCH_SMOKE_PASS
GRAPHRAG_RUNTIME_PENDING
```

本次真实 Smoke 只验证 IQS Search Provider，不执行真实网页抓取、LLM 提取、PostgreSQL 写入或 Outbox 发布；SearchHit 仍必须经过现有 Fetcher -> Evidence -> Extraction -> Validation -> Gate 链路。

## 十六、第一次真实 WebSearch -> Dynamic Knowledge E2E（2026-08-22）

已按指定任务执行真实 E2E runner，未修改 Provider、Task Interpreter 或 Discovery Planner，未运行 GraphRAG Full Rebuild。实际执行在 `TASK_UNDERSTANDING` 阶段停止：真实 LLM Runtime 返回 `internalServerError`，后续重试又返回 `APITimeoutError`，最终由现有 `KnowledgeTaskInterpreter` 抛出 `TaskPlanningError`。

因此本次没有发出 IQS 搜索请求，也没有产生真实 Search URLs、Fetched Documents、Evidence、Claims、Accepted、Review Required 或 Rejected 结果；没有进入 PostgreSQL、KnowledgeVersion 或 Outbox，也没有写入数据库。报告已准确标记后续阶段为 `NOT_REACHED`，没有回退 Fake Provider 或宣称 E2E PASS。

完整脱敏报告：

- `real_websearch_dynamic_knowledge_e2e.md`
- `real_websearch_dynamic_knowledge_e2e.json`

阶段状态：

```text
TASK_UNDERSTANDING = FAIL
SEARCH_PLANNING = NOT_REACHED
IQS_SEARCH = NOT_REACHED
FETCH = NOT_REACHED
EVIDENCE = NOT_REACHED
LLM_EXTRACTION = NOT_REACHED
VALIDATION = NOT_REACHED
KNOWLEDGE_GATE = NOT_REACHED
POSTGRES_PERSISTENCE = NOT_REACHED
KNOWLEDGE_VERSION = NOT_REACHED
OUTBOX = NOT_REACHED
GRAPH_REBUILD = NOT_RUN
```

失败点不是 Aliyun IQS Provider；IQS Provider 的此前确认状态保持不变。当前阻塞是本次 E2E 所依赖的真实 LLM API Runtime 不可用或超时，需要先恢复 `ARTIFEX_LLM_BASE_URL` 对应服务后再执行下一次真实 E2E。

## 十四、最终任务书补充：自然语言知识发现闭环（2026-08-22）

本次按最终任务书补齐了自然语言入口，仍然集中在 `backend/src/artifex/rag/`，并复用现有 Search、Fetcher、Evidence、Gate、LLM Runtime、PostgreSQL 和 Outbox 代码。

### 1. 任务解释与规划

- `rag/discovery.py` 新增 `KnowledgeDiscoveryTask`，包含任务类型、原始请求、目标、知识类型、时间范围、来源策略、检索预算、验证策略、输出要求和元数据。
- 支持四类 V1 任务：`OCCUPATION_DISCOVERY`、`OCCUPATION_SKILL_DISCOVERY`、`OCCUPATION_CHANGE_DETECTION`、`TECHNOLOGY_TREND_DISCOVERY`。
- `KnowledgeTaskInterpreter` 调用现有 `StructuredLLMRuntime` 进行结构化解释；Pydantic 校验失败后进入 Runtime 修复重试，仍失败则抛出 `TaskPlanningError`，不会静默把自然语言当成事实。
- `DiscoveryPlanner` 同样复用现有 Runtime，生成受预算约束的 `SearchRequest`。第一轮为主题发现，第二轮只能围绕已发现候选做针对性验证，最多两轮。
- `DiscoveryContext` 在任务、轮次、查询来源、候选聚焦和工作区之间传递上下文，防止检索、提取和持久化阶段丢失任务边界。

### 2. 服务入口与结果契约

`KnowledgeDiscoveryService.discover(natural_language_task)` 已实现：

```text
自然语言请求
  -> KnowledgeTaskInterpreter
  -> DiscoveryPlanner
  -> SearchRequest[] / SearchOrchestrator
  -> FetchedDocument / EvidenceSpan
  -> 任务约束下的结构化 ClaimCandidate
  -> resolve_claims / Knowledge Gate
  -> accepted 持久化 / review 汇总
```

`KnowledgeDiscoveryResult` 汇总任务、规划查询、轮次、搜索指标、抓取文档、Evidence 数量、候选/验证/接受/复核/拒绝数量、接受知识、复核知识、错误和三类 LLM 用量。生产提取器接收任务上下文，并明确只允许从 EvidenceSpan 绑定 claim；用户问题、搜索查询和任务描述均不构成 Evidence。

### 3. 成本与安全边界

`SearchLimits` 固化查询数、每轮查询数、单查询结果数、总结果数、文档数、轮次数、内容长度和 LLM 请求数上限。来源允许/阻断域名以及来源类型会随 `SearchRequest` 传递；查询缓存仍由现有 `TTLSearchCache` 管理。Accepted 之外的候选不会写入正式知识库，也不会产生正式投影事件。

### 4. 本次新增验证

新增 `backend/tests/unit/test_knowledge_discovery.py`，覆盖任务身份由应用生成、原始请求保留、Fake Search 闭环以及“任务描述不能成为证据”的约束。

```text
test_knowledge_discovery.py：2 passed
test_dynamic_rag_pipeline.py + test_dynamic_rag_production.py：9 passed
```

当前可确认的最终状态为：

```text
NATURAL_LANGUAGE_DISCOVERY_READY
PRODUCTION_DYNAMIC_KNOWLEDGE_READY
GRAPHRAG_RUNTIME_PENDING
```

其中最后一项保持未完成标记：现有仓库已具备 PostgreSQL -> Outbox 边界，但动态 Outbox -> 专用 Graph Projection Consumer -> GraphRAG Retrieval 的运行时适配仍需后续接入，未将其伪装为已通过。

### 5. 本轮补充测试清单

## 十七、DeepSeek 真实 LLM Smoke 与完整 E2E 结果（2026-08-22）

### 1. DeepSeek Smoke

已将本地 LLM 模型切换为 `deepseek-v4-pro`，使用现有 `StructuredLLMRuntime` 和 Pydantic contract 验证：

```text
DEEPSEEK_ENDPOINT_REACHABLE = PASS
BASIC_COMPLETION = PASS
STRUCTURED_LLM_RUNTIME = PASS
JSON_STRUCTURED_OUTPUT = PASS
KNOWLEDGE_TASK_INTERPRETER = PASS
```

Structured Runtime 实际使用 `output_strategy=json_object`，并发送 `response_format={"type":"json_object"}`；Task Interpreter 已成功生成合法 `KnowledgeDiscoveryTask`。Token、latency 和脱敏输出见 `deepseek_llm_smoke.md/json`。

### 2. 完整真实 E2E

在 runner 边界将本次固定任务的“最近90天”语义规范为 `90d`，没有修改 Aliyun IQS Provider、DiscoveryPlanner、Fetcher、Evidence、PostgreSQL 或 Outbox 架构。真实链路实际到达并执行：

```text
TASK_UNDERSTANDING = PASS
SEARCH_PLANNING = PASS
IQS_SEARCH = PASS
FETCH = PASS（5 成功，5 失败）
EVIDENCE = PASS（5）
LLM_EXTRACTION = PASS
VALIDATION = PASS
KNOWLEDGE_GATE = PASS（0 ACCEPTED，1 REVIEW_REQUIRED，0 REJECTED）
POSTGRES_PERSISTENCE = NOT_REACHED
KNOWLEDGE_VERSION = NOT_REACHED
OUTBOX = NOT_REACHED
GRAPH_REBUILD = NOT_RUN
```

真实 IQS 执行了 3 个查询，返回 10 个去重 SearchHit，抓取到 5 个文档。LinkedIn 结果出现 HTTP 451/999，已记录为真实 Fetch 错误。DeepSeek 提取产生 1 个 Claim，但只绑定 1 条 Evidence，未满足至少 2 个独立来源的 Knowledge Gate，因此没有写入 PostgreSQL、KnowledgeVersion 或 Outbox；本次不应标记为 `PRODUCTION_DYNAMIC_KNOWLEDGE_E2E_PASS`。

完整报告：`real_websearch_dynamic_knowledge_e2e.md/json`。Smoke 报告：`deepseek_llm_smoke.md/json`。

已补充并通过以下测试：

- `test_four_discovery_task_types`
- `test_planner_respects_query_budget`
- `test_planner_respects_two_round_limit`
- `test_round2_focuses_on_discovered_candidates`
- `test_source_policy_propagates_to_search_requests`
- `test_task_interpreter_invalid_target_rejected`
- `test_targeted_extraction_ignores_unrelated_knowledge`
- `test_planner_does_not_assume_candidate_is_true`

本轮结果：`13 passed`；Ruff 检查通过。
```

接入真实 Search Provider 仍只需配置 Provider、API Key、Base URL 并实现对应 `SearchProvider` 适配器；这不改变已完成的 Evidence、Gate、PostgreSQL 和 Outbox 边界。
## 十八、Real WebSearch 知识产出优化（2026-08-22）

本轮针对“搜索结果多、有效知识少”的问题完成了生产链路内优化，未新增数据库表或迁移，也未改变 Aliyun IQS Provider、Fetcher、Evidence、PostgreSQL、KnowledgeVersion 和 Outbox 的边界。

### 已完成

- `rag/discovery.py` 增加互补查询族元数据：`job_requirements`、`technical_skills`、`technology_stack`、`company_recruitment`；Round 1 标记为 `candidate_discovery`，Round 2 标记为 `candidate_verification`，并传递候选名称与候选 ID。
- `rag/websearch/relevance.py` 增加确定性 SearchHit 评分：`role_match`、`intent_match`、`source_score`、`freshness_score`、`fetchability_score`、`final_relevance_score`。搜索结果先去重、相关性排序，再进入抓取。
- 抓取统计按本次任务维护域名成功数、失败数和失败类型；HTTP 451/999/403 等失败会降低当前任务得分，但不会永久封禁域名。
- `CandidatePool` 对实体、别名、ClaimKey 和证据 ID 做运行期合并；`MCP` 与 `Model Context Protocol` 归并为同一候选。
- OCCUPATION_SKILL_DISCOVERY / OCCUPATION_CHANGE_DETECTION 在候选池前过滤公司、地点、薪资等无关关系；Round 2 没有候选焦点时直接拒绝规划。
- 保留原 Knowledge Gate 阈值：证据数、独立来源簇、任务相关性、模式、蕴含和置信度仍需全部满足，未强制把 REVIEW_REQUIRED 提升为 ACCEPTED。

### 分轮预算

`SearchLimits` 新增默认分轮上限：Round 1 每查询最多 8 条结果、最多 8 个文档；Round 2 每查询最多 5 条结果、最多 10 个文档，最多 3 个验证候选、每候选最多 2 条验证查询。原全局预算字段继续保留以兼容既有调用方；真实 E2E runner 仍按任务要求强制 `max_queries=3`、`max_results_per_query=5`、`max_documents=10`、`max_search_rounds=2`、LLM concurrency=1。

### 验证

新增 `backend/tests/unit/test_websearch_knowledge_yield_optimization.py`，覆盖查询族元数据、Round 2 候选验证、无关职位降权、抓取失败降权、别名合并和无关 Claim 过滤。相关回归测试结果为 `26 passed`，Ruff 检查通过。

本轮只完成代码和单元回归验证；没有用 Fake Provider 冒充真实 E2E，也没有在优化后重新宣称 PostgreSQL/Outbox 已写入。优化前真实报告中的结果仍以 `real_websearch_dynamic_knowledge_e2e.md/json` 为准，当前对比与后续复跑说明见 `websearch_knowledge_yield_optimization.md/json`。
## 十九、优化后真实 E2E 对比结果（2026-08-22）

本次使用真实 DeepSeek + Aliyun IQS 执行同一任务，未使用 Fake Provider，未修改 Gate 阈值。真实链路到达 Evidence，LLM Extraction 阶段因 7 个文档返回 `DynamicKnowledgeError` 未形成 ClaimCandidate。

```text
IQS_SEARCH = PASS: 3 provider calls, 15 raw hits, 10 deduplicated hits
FETCH = PASS: 8 success, 0 failed, success rate 100%
EVIDENCE = PASS: 8
LLM_EXTRACTION = FAIL: 0 candidates
VALIDATION = FAIL: 0 validated
KNOWLEDGE_GATE = PASS: accepted 0, review 0, rejected 0
POSTGRES_PERSISTENCE = NOT_REACHED
KNOWLEDGE_VERSION = NOT_REACHED
OUTBOX = NOT_REACHED
GRAPH_REBUILD = NOT_RUN
```

优化前后对比已写入 `websearch_knowledge_yield_optimization.md/json`。现有 E2E runner 没有持久化每个 SearchHit 的 relevance 分解，因此 `Relevant SearchHit` 只能标记为未记录，不能用搜索总数冒充相关结果数。真实详细报告为 `real_websearch_dynamic_knowledge_e2e.md/json`。
## 二十、抽取失败修复与三次真实重试（2026-08-22）

第 1 次修复前重试定位到两类真实问题：4 个文档抽取请求在 60 秒处超时；3 个文档返回的 `evidence_text` 是 EvidenceSpan 内的引用片段，但旧实现要求完全等于整条 EvidenceSpan，导致 Claim 被拒绝。

已完成最小修复：抽取证据窗口限制为 4,000 字符；Evidence 绑定允许模型引用 EvidenceSpan 内的连续片段，仍要求片段必须来自原始 Evidence，不放宽为无证据 Claim。

三次真实结果：

```text
ATTEMPT 1: extraction FAIL, candidate skill 0, fetch 8/1
ATTEMPT 2: extraction PASS, candidate skill 41, review 41, accepted 0
ATTEMPT 3: extraction PASS, candidate skill 47, review 47, accepted 0
```

第 2、3 次的 `Accepted=0` 不是抽取失败，而是 Knowledge Gate 按原阈值拦截：候选缺少足够的独立来源/证据数量，因此进入 Review Required。没有修改 Gate 阈值，也没有写入 PostgreSQL、KnowledgeVersion 或 Outbox。

详细三次脱敏报告：`real_websearch_dynamic_knowledge_e2e_attempt1.md/json`、`real_websearch_dynamic_knowledge_e2e_attempt2.md/json`、`real_websearch_dynamic_knowledge_e2e_attempt3.md/json`。
## 二十一、五项真实链路修复（2026-08-22）

### 1. Round 2 Candidate Verification

Round 2 现在根据 Round 1 CandidatePool 的 Top 候选强制生成候选验证查询，最多 3 个候选，每个候选至少生成一条包含 `task.target + candidate_name` 的验证查询，并写入 `purpose=candidate_verification`、`candidate_id`、`candidate_name` 元数据，不再依赖模型返回宽泛查询。

### 2. Occupation Subject 规范化

职业技能发现和变更检测中的 ClaimCandidate subject 统一规范化为 `KnowledgeDiscoveryTask.target`，避免 `AI Agent Developer`、`AI Agent Engineer` 等变体被拆成不同职业主体。

### 3. ncss.cn 来源类型

`ncss.cn`、`nowcoder.com`、`maimai.cn` 等招聘平台域名现在识别为 `SourceType.RECRUITMENT`；当 Provider 显式给出 `unknown` 时回退到域名识别，不再覆盖可靠的招聘平台判断。

### 4. ByteDance / Feishu JD 正文

Fetcher 的正文清洗增加了 ByteDance、Feishu 的结构化 JSON JD 字段提取，支持 `jobDescription`、`positionDescription`、`responsibilities`、`requirements` 等字段，并清理脚本、导航和 HTML 标签。

### 5. Temporal Semantics

候选的 `observation_window` 现在继承任务时间范围，例如 `90d`；变更检测任务没有历史基线时，候选统一标记为 `FIRST_SEEN`，并记录 `baseline_required_for_added=true`，不再把无基线观察伪装为 `ADDED`。只有显式提供历史基线时，才允许后续 ADDED 语义参与判断。

### 验证

```text
28 passed
Ruff = PASS
Gate 阈值 = 未修改
Aliyun IQS Provider = 未修改
PostgreSQL / KnowledgeVersion / Outbox schema = 未修改
```

## 二十二、Claim Aggregation 最小验收与真实 IQS 复跑（2026-08-22）

### 先行小测试

按照本轮要求，未直接启动完整 E2E，先新增：

`backend/tests/unit/test_claim_aggregation.py`

测试使用两个不同来源的同一技能 Claim：

```text
AI Agent Developer + REQUIRES_SKILL + RAG
AI Agent Engineer  + REQUIRES      + Retrieval-Augmented Generation
```

经过确定性规范化后，验收结果为：

```text
Candidate 数量 = 1
Canonical subject = AI Agent Engineer
Canonical predicate = REQUIRES
Canonical object = RAG
Evidence 数量 = 2
```

该测试首次运行时按预期暴露 `ClaimAggregator` 缺失，补充 `normalization.py`、`aggregation.py` 后通过。随后运行 Claim Aggregation、Knowledge Discovery 和 WebSearch 优化相关测试：

```text
20 passed
```

### 本轮实现

- 新增 `ClaimKey`、`ClaimEvidenceBundle`、`ClaimAggregator`。
- 支持职业主体、谓词和技能别名的确定性 canonicalization。
- 合并跨文档、跨轮次的 Evidence ID，并重新计算 `evidence_count`。
- Discovery Service 的 Round 1 / Round 2 结果统一回流同一个 Aggregator。
- 未新增数据库表、迁移；未修改 Aliyun IQS Provider、DeepSeek Runtime、Knowledge Gate 阈值、PostgreSQL、KnowledgeVersion、Outbox 或 GraphRAG。

### 测试通过后真实 IQS 复跑

使用本地 `.env` 中的真实 DeepSeek 与 Aliyun IQS 配置，执行同一任务，未使用 Fake Provider：

```text
TASK_UNDERSTANDING = PASS
SEARCH_PLANNING = PASS
IQS_SEARCH = PASS: 3 provider calls, 6 raw hits, 6 deduplicated hits
FETCH = PASS: 1 success, 5 failed
EVIDENCE = PASS: 0 usable EvidenceSpan
LLM_EXTRACTION = FAIL: 0 requests, 0 candidates
VALIDATION = FAIL: 0 validated
KNOWLEDGE_GATE = PASS: 0 accepted, 0 review, 0 rejected
POSTGRES_PERSISTENCE = NOT_REACHED
KNOWLEDGE_VERSION = NOT_REACHED
OUTBOX = NOT_REACHED
GRAPH_REBUILD = NOT_RUN
```

实际阻塞点：

- 5 个 LinkedIn 结果无法抓取，真实错误为 HTTP 451 或 HTTP 999。
- 唯一成功抓取的 SmartRecruiters 文档在 DynamicKnowledge 抽取阶段返回 `DynamicKnowledgeError`。
- 因没有可用 EvidenceSpan，本轮没有生成 ClaimCandidate，不能声称聚合、Validation 或 Gate 产生了真实知识结果。

脱敏报告已更新：`real_websearch_dynamic_knowledge_e2e.md`、`real_websearch_dynamic_knowledge_e2e.json`。

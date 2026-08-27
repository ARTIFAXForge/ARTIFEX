# JD 招聘状态定期刷新与时效评分设计

> 文档状态：人工页面刷新、自动招聘列表观察与分类器已实施；真实来源准确率待验证
> 适用范围：按导入方式分流的 JD 状态观察、状态证据留存和时效评分
> 关联 Rubric：`jd_comprehensive_rubric_v3.0`
> 更新时间：2026-08-27

## 1. 结论摘要

本方案不依赖招聘网站官方 API，也不假设存在公开 JSON 接口。状态证据按 `import_tasks.origin` 分为两条链路：人工导入的岗位维持原有详情页面刷新与保守分类；自动发现导入的岗位以招聘列表是否再次出现为权威证据，不再重复抓取岗位详情页面。两类结论都追加到同一张 `job_status_observations`，并由既有评分组合器动态读取。

最终链路如下：

~~~text
人工导入 origin=manual              自动发现导入 origin=discovery
        ↓                                    ↓
来源详情 URL 安全预检                  首次发现即追加 active
        ↓                                    ↓
StatusRefreshWorker 周期刷新           后续列表扫描按 source_job_key 匹配
        ↓                                    ↓
规则 / 有界 LLM 分类                  再次出现 → active
        ↓                             完整扫描后缺失 → inactive
        └────────────────┬───────────────────┘
                         ↓
             追加 job_status_observations
                         ↓
      查询时动态计算 temporal_score 和 jd_overall_score
~~~

本方案的关键取舍是：

1. 必须按真实导入任务的 `origin` 分流；`source_type`、是否存在来源绑定或是否带 URL 都不能代替导入方式，因为人工导入岗位也可能绑定自动爬取的数据源。
2. 人工导入的安全公网 URL 仍进入页面刷新队列；分类器只接受明确、可审计的 HTTP、页面标记或可逐字回验的 LLM 页面证据，无法确认时返回 `unknown`。
3. 自动导入岗位首次发现和后续列表再次发现均写入 `active`；只有同一所属 endpoint 成功完成全量覆盖且本轮确实未发现该岗位时，才写入 `inactive`。
4. 增量提前停止、重复分页、页面截断、无效条目、请求失败或列表覆盖范围不完整时，保留旧状态，不能推断岗位关闭或停止招聘。
5. 自动导入岗位不进入独立详情页刷新队列；既有刷新状态标记为 `disabled/suspended`，原因是 `DISCOVERY_LISTING_MONITORED`。
6. 两条链路都只追加状态证据，不复制整条质量评测记录；`market_freshness_score` 和综合分仍在查询时确定性组合。
7. 人工导入且没有来源 URL 时仍不可自动刷新；自动导入可以直接使用列表发现事实，不要求独立岗位详情 URL。
8. 详情页优先读取已匹配目标岗位的 JSON-LD `JobPosting`；同 URL、同最终地址、同分类策略且正文指纹未变化时追加继承观测，不重复调用 LLM。
9. 自动来源默认每 24 小时至少安排一次完整扫描；历史导入可用补登记工具恢复正确的详情页刷新或列表监控归属，但工具不伪造岗位状态。

## 2. 背景与问题定义

JD 静态内容质量和岗位当前状态是两个不同问题：

- 静态质量回答“这份 JD 写得是否完整、具体、可抽取，抽取结果是否有原文证据”；
- 状态时效回答“在指定时点是否有足够新的证据表明这个岗位仍在招聘”。

当前 v3 Rubric 已定义：

~~~text
temporal_score =
    0.40 × capture_latency_score
  + 0.60 × market_freshness_score
~~~

实施前运行时只读取已经存在的 `job_status_observations`，没有周期刷新调度、通用分类器和状态抓取 Worker。因此：

- 有状态观察时，可以按观察时间计算市场时效；
- 没有状态观察时，只能使用发布时间或采集时间作有限回退；
- 没有可靠时间时，`temporal_score=null`；
- 旧评测超过 `valid_until` 后可以投影为 `expired`，但不会自动获得新的状态证据。

当前实现已经补齐人工页面刷新、自动列表发现观察、追加证据和查询重算闭环。人工岗位只按 URL 安全性决定是否进入页面刷新队列；自动岗位只根据真实招聘列表发现与完整扫描结果更新状态。真实页面 Gold 样本和准确率报告仍缺失，因此不能把“可访问”解释为“所有站点都能准确识别状态”。

## 3. 当前数据可行性证据

对 `exports/jd-quality-scores-20260822.csv` 的 100 条远程评分导出进行只读统计，结果为：

| 指标 | 数量 |
| --- | ---: |
| 总记录数 | 100 |
| `source_type=manual` | 100 |
| `source_url` 非空 | 0 |
| `raw_published_at` 非空 | 0 |
| `temporal_score` 非空 | 0 |
| `score_status=partial` | 100 |

这意味着当前导出中的 100 条 JD 不能直接进入页面状态刷新流程。系统不知道应该访问哪个原始页面，也不能仅凭公司名和岗位标题可靠恢复来源 URL。

因此需要明确两个边界：

1. 对人工导入数据，希望获得持续状态观察时必须保存准确的来源页面 URL；自动发现导入则复用现有来源列表和岗位身份；
2. 对历史无 URL 数据，只允许人工核验后回填来源，不能通过模糊搜索结果自动建立权威来源关系。

没有 URL 的历史 JD 仍可作为高质量历史快照使用，其 `jd_snapshot_quality_score` 不受影响，但当前状态保持 `unknown`，时效分可以为 `null`。

## 4. 目标与非目标

### 4.1 目标

- 周期性确认人工导入且带安全公网 URL 的岗位页面状态；
- 以招聘列表重复发现和成功完整扫描确认自动导入岗位的在招状态；
- 以追加事件保存每次状态证据和分类策略版本；
- 失败时保留旧证据并明确过期，不误判关闭；
- 让当前综合分更新保持确定性；状态刷新仅在规则无法判定时使用有界 Agent LLM；
- 复用 ARTIFEX 现有 PostgreSQL、Worker、claim、lease 和短事务模式；
- 为来源限流、退避、停用和分类规则演进提供可配置边界；
- 支持多 Worker 并发、崩溃恢复、租约丢失和幂等重试；
- 提供可测试、可审计并默认保守返回 `unknown` 的实现方式。

### 4.2 非目标

- 不发现全网招聘页面；
- 不根据公司名和岗位标题自动搜索并绑定原始页面；
- 不绕过登录、验证码、访问控制或强反爬；
- 不使用用户 Cookie、账号会话或浏览器个人数据；
- 不重新抓取并覆盖原始 JD 快照；
- 不在状态刷新时重新执行 LLM 抽取或静态质量评分；
- 不把 `unknown`、网络失败或页面结构变化映射为 `closed`；
- 不承诺单一通用规则能够识别所有招聘网站；
- 不把当前状态判断扩展为企业真实性判断。

## 5. 可行性评估

| 范围 | 可行性 | 主要原因 |
| --- | --- | --- |
| 现有无 URL 的 100 条导出记录 | 不可直接实施 | 缺少页面定位和发布时间 |
| 有可靠 URL 的静态公开页面 | 高 | 可用异步 HTTP 和明确状态标记处理 |
| 有可靠 URL 的 JavaScript 页面 | 中 | 需要隔离浏览器，成本和故障面更高 |
| 任意来源的高准确率状态识别 | 低 | 页面语义、软 404、反爬和状态文案差异大 |
| Worker、租约和数据库调度 | 高 | ARTIFEX 已有成熟 claim/lease 模式可复用 |
| 页面状态到时效分的确定性组合 | 高 | 现有 v3 规则和纯函数已具备基础 |

总体判断：系统基础设施可以刷新任意安全公网 URL；状态识别覆盖率仍取决于页面是否提供明确身份、开放和关闭标记。分类器在证据不足时必须返回 `unknown`，后续以真实误差样本扩充规则。

## 6. 核心设计原则

### 6.1 人工导入的来源 URL 是详情页刷新前置条件

对 `origin=manual` 的岗位，`source_url` 为空时刷新状态为 `unrefreshable`。系统不得自动猜测来源 URL。`origin=discovery` 的岗位不依赖详情 URL，而是通过所属招聘列表、`source_job_key`、发现运行和 endpoint 保存真实状态观察。

`source_url` 非空也不代表可立即刷新。系统还必须确认：

- URL 通过安全校验；
- 当前 Workspace 和数据来源策略允许访问；
- 来源未处于全局熔断或长期停用状态。

### 6.2 明确证据才能确认业务状态

HTTP 状态只能作为证据的一部分。岗位页面返回 200 不一定仍在招聘，返回 404 也可能是临时路由、区域跳转或站点故障。

因此：

- 通用 Fetcher 只负责安全访问和响应归一化；
- 规则分类器先识别页面中的岗位身份、投递入口和关闭标记；
- 页面证据不足时默认输出 `unknown`；
- 只有 2xx 页面已匹配目标岗位身份且规则仍为 `unknown` 时，才调用 Agent LLM；输入最多 3,200 个状态相关字符，输出仅含状态、置信度和短引用；
- LLM 的非 `unknown` 结论必须达到置信度门槛，且引用能在发送给模型的页面文本中逐字回验；否则服务端降级为 `unknown`。LLM 不直接写数据库。

### 6.3 未知不等于关闭

以下情况必须返回 `unknown` 或刷新失败，不能写成 `closed`：

- DNS、连接、TLS 或读取超时；
- HTTP 403、429 或 5xx；
- 验证码、登录页、机器人挑战；
- 页面返回 200 但岗位身份无法确认；
- 页面结构变化导致选择器失效；
- 重定向到无法验证身份的页面；
- 单次 404 或软 404；
- 当前分类规则不能识别页面结构。

### 6.4 静态评分与动态状态分离

`job_quality_evaluations` 中的静态快照评分依赖固定 JD、抽取结果和评测版本。状态观察会自然变化，不能为了更新时间分而重复保存完整的 LLM 输出、Token 用量和大块 JSON。

权威数据分为：

- 静态权威：JD 快照评分；
- 动态权威：追加式 `job_status_observations`；
- 当前视图：基于查询时点、最新状态观察和版本化策略动态组合的质量摘要；
- 可选缓存：可重建的当前质量投影，不作为审计权威。

### 6.5 外部等待期间不持有数据库会话

Worker 必须在短事务中领取任务并复制不可变 DTO，然后关闭事务和会话。HTTP 或浏览器访问完成后，再在新的短事务中校验完整 claim identity 并追加结果。

### 6.6 安全失败

抓取器失败时：

- 不覆盖旧观察；
- 不降低为 `closed`；
- 更新失败计数和下次重试时间；
- 旧状态观察按照 SLA 自然变为 stale；
- 当前综合分超过有效窗口后投影为 `expired` 或缺少当前依据。

### 6.7 自动岗位以招聘列表发现事实为准

自动导入由 `import_tasks.origin=discovery` 且存在对应 `candidate_id` 判定。首次候选导入时，以岗位实际首次发现时间追加 `active`；后续每次列表再次出现同一 `source_job_key`，追加本轮 `active` 观察。事件使用 `classification_policy_version=discovery-listing-status-v1`，证据保留 `source_id`、`source_job_key`、`crawl_run_id`、`endpoint_id`、招聘列表 URL、列表存在性和是否完成完整扫描。

只有 endpoint 同时满足以下条件，才能对本轮没有再次出现的自动岗位追加 `inactive`：

- 发现运行成功结束，所属 endpoint 状态为 `succeeded`；
- 列表自然扫描到底，`listing_exhausted=true`；
- 未因已知岗位连续命中而提前停止，且没有重复分页；
- 不存在无效列表条目；
- 来源返回总岗位数时，已扫描条目不少于该总数；
- 当前发现运行的任一 endpoint 都没有再次观察到该岗位。

不完整或失败的扫描不得改变缺失岗位状态；之后重新发现 `inactive` 岗位时，追加新的 `active` 事件。相同岗位、发现运行和状态使用确定性幂等键，页面重放不会重复写入。人工岗位即使存在同一来源绑定，也不参与列表状态判定。

### 6.8 结构化状态优先与页面指纹继承

`explicit-page-status-v3` 在通用可见文本规则前读取有界 JSON-LD，只接受 `@type=JobPosting` 的节点。结构化节点必须通过以下任一方式确认是目标岗位：

- `identifier`、`@id` 或岗位 URL 中的稳定片段与 `external_id` 一致；
- 标题一致，并且 `hiringOrganization.name` 与目标公司一致。

匹配后，`jobStatus`、`status`、`applicationStatus`、`hiringStatus` 中明确的开放、暂停或关闭值，以及 `validThrough`，可以形成结构化状态证据。多个匹配节点给出冲突结论时仍返回 `unknown`；未匹配目标岗位的 JSON-LD 不能改变状态。

每次详情页成功观察都在 `evidence_payload.body_digest` 保存页面正文指纹。下次 2xx 抓取只有同时满足以下条件，才跳过规则和 Agent LLM：

- 请求 URL 和最终 URL 与上一条观测一致；
- 正文指纹完全一致；
- `classification_policy_version` 与当前分类器一致；
- 当前没有等待连续确认的关闭类状态；
- 上次结果不是 `LLM_STATUS_UNAVAILABLE`。

命中后仍追加一条新的 `job_status_observations`，原因码为 `PAGE_CONTENT_UNCHANGED`，并在 `inheritance` 中记录上一条 `observation_id` 和原始原因码。HTTP 304 同样继承上一条状态和正文指纹。这样可以保留每次探测的时间证据，同时避免对未变化页面重复消耗 Token；页面变化、规则升级、确认进行中或上次 LLM 暂时失败时都会重新分类。

### 6.9 周期完整扫描与历史补登记

来源调度器同时维护增量周期和完整扫描周期。`ARTIFEX_SOURCE_DISCOVERY_FULL_SCAN_INTERVAL_SECONDS` 默认是 `86400` 秒；当前激活 Profile 没有完整扫描记录或超过该周期时，调度器创建 `run_type=full`。完整扫描到期时即使下一次增量尚未到点也会单独调度，并且不会推迟原定增量时间；切换 Profile 后也必须先对新 Profile 做完整扫描。

历史岗位可以先预览再补登记：

~~~bash
cd backend
uv run python tools/reconcile_job_status_refresh_states.py
uv run python tools/reconcile_job_status_refresh_states.py --apply
~~~

工具以成功导入记录的 `import_tasks.origin` 为权威：自动发现岗位改为 `DISCOVERY_LISTING_MONITORED`，人工岗位重新应用安全详情 URL 登记规则。默认只读，`--apply` 才写入 `job_status_refresh_states`。它不创建 `active`、`inactive` 或 `closed` 观测；自动岗位的真实状态由后续完整列表扫描追加，人工岗位由后续详情页探测追加。

## 7. 总体架构

~~~text
RawJobPosting.source_url
        │
        ▼
Refresh Enrollment
  - URL 归一化
  - 安全预检
  - 创建 refresh state
        │
        ▼
PostgreSQL due queue
  job_status_refresh_states
        │
        ▼
StatusRefreshWorker
  - FOR UPDATE SKIP LOCKED
  - locked_by / locked_until / attempt_count
        │
        ▼
WebSearchService.fetch_page() ──┐
  - SSRF 防护                  │
  - 域名限流                    │ 网络等待期间
  - 超时/重定向/大小限制         │ 不持有数据库会话
  - HTTP 条件请求               │
        │                       │
        ▼                       │
ExplicitPageStatusClassifier  │
  - 单一确定性规则              │
  - 明确页面/HTTP 标记          │
  - 未决时校验岗位身份           │
        │                       │
        ▼                       │
AgentLLMPageStatusClassifier  │
  - 仅接收状态相关有界文本        │
  - 原文回验/置信度门槛          │
  - 证据不足仍为 unknown         │
        └───────────────────────┘
        │
        ▼
短事务校验 claim
  - 保存成功 observation
  - 更新 refresh state
  - 安排 next_refresh_at
        │
        ▼
Quality Summary Composer
  - 静态评分
  - 最新状态观察
  - query_as_of
  - temporal policy
        │
        ▼
quality_scores 当前视图
~~~

## 8. 来源接入与可刷新性

### 8.1 可刷新性状态

建议内部使用以下状态：

~~~text
eligible
unrefreshable
paused
disabled
~~~

语义：

| 状态 | 含义 |
| --- | --- |
| `eligible` | 来源 URL 通过公网访问安全预检 |
| `unrefreshable` | URL 缺失或不满足基本要求 |
| `paused` | 因连续失败、限流或来源熔断而暂时停止 |
| `disabled` | 业务、合规或安全策略禁止详情访问，或自动岗位已由招聘列表监控 |

人工导入的详情页可刷新性只根据 URL 是否存在、是否通过公网安全预检以及运行失败状态计算，不要求导入方提交 `refresh_mode`。自动发现导入始终设置 `disabled/suspended` 与 `DISCOVERY_LISTING_MONITORED`，避免详情页刷新 Worker 覆盖列表发现事实。

### 8.2 新导入数据

现有导入请求中的 `url` 可以继续保持可选，因为人工 JD 和历史数据集仍是合法输入。按导入方式处理：

- `origin=manual` 且 URL 为空：正常导入，页面刷新为 `unrefreshable`；
- `origin=manual` 且 URL 通过安全预检：导入成功后创建 `eligible` 页面刷新状态；
- `origin=manual` 且 URL 安全校验失败：不得安排抓取，记录明确的安全原因；
- `origin=discovery`：首次列表发现立即生成 `active` 观察，详情页面刷新状态为 `disabled/suspended`。

### 8.3 历史数据回填

历史 URL 回填必须是显式、可审计的业务操作。第一阶段建议提供离线管理工具，而不是公开批量更新接口。

回填输入至少包含：

~~~text
raw_posting_id
source_url
verification_method
verified_by
verified_at
evidence_note
~~~

不得把搜索引擎返回的相似标题页面自动写成权威来源。无法确认时保持无 URL。

## 9. Fetcher 与状态分类器契约

### 9.1 Fetcher 输入

~~~text
WebFetchRequest
- url
- etag
- last_modified
- allow_cross_origin_redirects
- allowed_ports
- total_timeout_seconds
- max_redirects
- max_response_bytes
~~~

### 9.2 Fetcher 输出

~~~text
WebFetchResponse
- requested_url
- final_url
- fetched_at
- status_code
- content_type
- headers
- content
- content_digest
- etag
- last_modified
- redirect_chain
- outcome
~~~

`content` 只在进程内短暂存在，不默认写入 PostgreSQL。日志不得记录完整页面、Cookie、认证信息或响应中的敏感内容。

状态分类必须使用这份有界原始 HTML，因为 `data-status`、`data-action` 等结构化标记会在正文清洗时丢失；岗位身份比对和最终证据摘要使用去除 script/style/标签后的可见文本，并再次脱敏、裁剪。普通 WebSearch 消费方仍可调用 `fetch_and_clean()` 获取确定性清洗结果。系统只抓取一次，原始页面不落库。

### 9.3 分类器接口

~~~python
class JobStatusClassifier(Protocol):
    version: str

    def classify(
        self,
        *,
        posting: JobStatusPostingContext,
        response: WebFetchResponse,
    ) -> JobStatusClassification | Awaitable[JobStatusClassification]: ...
~~~

`AgentLLMPageStatusClassifier` 先执行 `ExplicitPageStatusClassifier`。HTTP 304/404/410、明确关闭标记、“开放 + 可申请”，以及“未来明确结束日期 + 可申请”组合证据直接返回，不消耗 LLM Token；只有已匹配目标岗位身份的歧义页面进入 Agent LLM。模型名、Prompt 版本、Token 用量和延迟随 observation 证据保存，关闭类 LLM 结论还需连续刷新确认。强规则新增真实页面模式时必须提升分类器版本。

### 9.4 分类器输出

~~~text
JobStatusClassification
- observed_status: active | inactive | closed | unknown
- evidence_type: page_marker | http_state
- machine_reason_code
- matched_marker_ids
- matched_posting_identity
- evidence_excerpt
- confidence
- requires_confirmation
- limitations
- llm_model_name / llm_prompt_version
- llm_requests / llm_input_tokens / llm_output_tokens / llm_latency_ms
~~~

`confidence` 不能替代状态证据。只有满足来源策略的高置信分类才能进入正式 `active`、`inactive` 或 `closed`；其余结果降级为 `unknown`。

## 10. 状态判断规则

### 10.1 基础矩阵

| 页面结果 | 写入状态 | 处理 |
| --- | --- | --- |
| 岗位身份匹配且存在有效投递入口 | `active` | 追加新观察并刷新 SLA |
| 页面明确显示职位关闭、停止招聘或过期 | `inactive/closed` | 按分类器证据直接记录或进入确认流程 |
| HTTP 410 且来源策略认为是永久下线 | `closed` | 保存 `http_state` 证据 |
| 第一次 HTTP 404 | `unknown` | 短周期确认，不立即关闭 |
| 满足来源策略的连续 404 | `closed` | 保存确认链引用 |
| HTTP 403、429、5xx | 不新增正式关闭观察 | 记录刷新失败并退避 |
| 登录页、验证码或挑战页 | `unknown` | 返回 unknown 或进入长期退避 |
| 200 但无法确认岗位身份 | `unknown` | 标记页面结构或身份不匹配 |
| 跨域重定向且新页面无法确认身份 | `unknown` | 不跟随业务状态推断 |
| 304 且上次可靠观察为 active | `active` | 可作为新的时间点确认，但需保存本次请求证据 |

### 10.2 岗位身份校验

确认 active 前，分类器至少应校验以下一项稳定身份和一项内容身份：

- 稳定身份：external ID、URL 中岗位 ID、页面内岗位 ID；
- 内容身份：规范化岗位标题、企业名称或来源中的职位唯一标记；
- 行为证据：投递按钮或明确的开放状态标记。

仅看到“立即申请”“招聘中”等通用文字不足以确认目标岗位 active。

### 10.3 关闭确认

关闭证据分为：

- 强证据：明确关闭文案、来源定义的永久下线状态、HTTP 410；
- 中等证据：连续 404、岗位从明确的详情路由消失；
- 弱证据：通用首页、空列表、页面结构变化、投递按钮缺失。

强证据可以按来源策略直接写入关闭观察。中等证据至少需要两个独立刷新尝试并满足最小时间间隔。弱证据只能得到 `unknown`。

### 10.4 状态转移

`job_status_observations` 是事件历史，不维护破坏性状态机覆盖。当前状态是“查询时点之前最新的可用观察”。

允许的观察序列包括：

~~~text
unknown → active
active → active
active → inactive
active → closed
closed → active
inactive → active
~~~

岗位重新开放时追加新的 active 观察，不修改历史 closed 记录。

## 11. SSRF 与抓取安全

### 11.1 威胁模型

导入接口中的 URL 来自外部输入。如果后台直接请求该 URL，攻击者可能尝试访问：

- loopback 地址；
- RFC 1918 私网；
- 链路本地地址；
- 云实例元数据地址；
- 内部 DNS 名称；
- 非预期端口和协议；
- 通过重定向或 DNS rebinding 指向的内部资源；
- 超大响应、压缩炸弹或无限流式响应。

`AnyHttpUrl` 只能验证 URL 语法，不能替代 SSRF 防护。

### 11.2 强制控制

Fetcher 必须：

1. 只允许 `http` 和 `https`；
2. 默认只允许 80 和 443 端口；
3. 解析 DNS 后拒绝私网、保留、loopback、链路本地、多播和未指定地址；
4. 对每次重定向重新执行 URL、DNS 和 IP 校验；
5. 限制重定向次数；
6. 设置连接、首字节、读取和总时长上限；
7. 设置压缩前后响应大小上限；
8. 限制可接受 Content-Type；
9. 不发送用户 Cookie、Authorization、Referer 或内部请求头；
10. 禁止文件下载和协议切换；
11. 使用独立外网出口或网络策略阻断内网；
12. 对 DNS rebinding 和 IPv4/IPv6 混合解析进行测试；
13. 日志中只保存安全的元数据和摘要。

应用层校验和网络层出口隔离必须同时存在。只做字符串黑名单不足以防止 SSRF。

### 11.3 浏览器隔离

如果后续必须使用 Playwright：

- 浏览器运行在独立容器或进程；
- 容器没有内网路由和云元数据访问；
- 每个任务使用临时 Browser Context；
- 不复用用户浏览器、Cookie、登录态或本地配置；
- 禁止下载、文件上传、剪贴板和本地文件访问；
- 限制页面、子资源、CPU、内存和执行时间；
- 只对明确启用的来源使用浏览器；
- 浏览器失败仍返回 `unknown`，不得触发隐式绕过逻辑。

## 12. 数据库设计

### 12.1 现有权威表

现有 `job_status_observations` 继续作为状态证据权威。每次成功确认均追加一条记录，不覆盖旧记录。

现有字段包括：

~~~text
observation_id
workspace_id
raw_posting_id
observed_status
observed_at
evidence_type
evidence_digest
source_snapshot_ref
classification_policy_version
confidence
observation_origin
created_at
~~~

### 12.2 新增刷新状态表

建议新增：

~~~text
job_status_refresh_states
- workspace_id
- raw_posting_id
- refreshability
- normalized_source_url
- status
- next_refresh_at
- last_attempt_at
- last_success_at
- last_http_status
- consecutive_failures
- last_error_code
- pending_status
- pending_status_count
- pending_status_first_seen_at
- etag
- last_modified
- locked_by
- locked_until
- attempt_count
- disabled_reason
- created_at
- updated_at
~~~

建议约束：

- 主键或唯一键：`workspace_id + raw_posting_id`；
- `refreshability`：`eligible/unrefreshable/paused/disabled`；
- `status`：`pending/running/waiting/suspended`；
- `attempt_count >= 0`；
- `consecutive_failures >= 0`；
- `locked_by` 与 `locked_until` 同时为空或同时非空；
- `next_refresh_at` 使用 timezone-aware UTC；
- claim 索引覆盖 `status + next_refresh_at + locked_until`；
- 外键指向 `raw_job_postings`，删除原记录时级联删除刷新状态。

### 12.3 观察幂等键

现有唯一约束使用 `workspace_id + raw_posting_id + evidence_digest`。如果 `evidence_digest` 只表示页面内容，相同页面在不同日期被再次确认会被错误去重，导致 active 状态无法获得新的 `observed_at`。

建议增加：

~~~text
refresh_attempt_id
~~~

并使用 `workspace_id + refresh_attempt_id` 作为观察写入的幂等键。`evidence_digest` 保留为证据封装摘要或响应摘要，但不应阻止不同时间点的重复确认。

同一刷新任务重试必须复用相同 `refresh_attempt_id`；新的周期刷新使用新的 ID。

### 12.4 有界证据负载

当前没有通用对象存储实现，`source_snapshot_ref` 仍是可选字段。第一阶段不把完整 HTML 写入 PostgreSQL。

建议状态观察增加有界 `evidence_payload JSONB`，只保存：

~~~json
{
  "requested_url": "https://example.com/jobs/123",
  "final_url": "https://example.com/jobs/123",
  "http_status": 200,
  "body_digest": "sha256:...",
  "matched_marker_ids": ["posting-id", "apply-button"],
  "matched_posting_identity": "123",
  "evidence_excerpt": "职位正在招聘",
  "fetch_outcome": "success"
}
~~~

要求：

- `evidence_excerpt` 必须截断并去除脚本、Cookie、Token 和个人数据；
- `evidence_payload` 设定严格大小上限；
- 完整响应若未来确需保存，应进入对象存储，只在表中保存引用和 checksum。

### 12.5 不复制完整评测记录

当前 `job_quality_evaluations` 具有：

~~~text
workspace_id + raw_posting_id + extraction_id + rubric_version
~~~

唯一约束，并保存完整评测 JSON、LLM 原始输出和用量。周期刷新不应通过删除该约束后每天复制整条记录来实现。

推荐边界：

- `job_quality_evaluations`：不可变快照评分权威；
- `job_status_observations`：动态状态证据权威；
- 查询服务：动态组合当前摘要；
- `job_quality_current_projections`：仅在列表筛选或排序性能需要时增加，可重建、可覆盖，不作为历史权威。

## 13. Worker 设计

### 13.1 Worker 职责

建议使用职责单一的 `StatusRefreshWorker`。它复用现有 Worker 基础设施和数据库 session factory，但不塞入 `ImportWorker`：

- `ImportWorker` 负责一次性导入、清洗、抽取和初始评分；
- `StatusRefreshWorker` 负责人工导入岗位的长期、周期性详情页面观察；
- `SourceDiscoveryWorker` 负责自动导入岗位的招聘列表再次发现和完整扫描缺失判定；
- 三者共享状态规则和 Repository，不共享运行生命周期。

### 13.2 领取流程

~~~text
开始短事务
  ↓
按 next_refresh_at 选择 due rows
  ↓
FOR UPDATE SKIP LOCKED
  ↓
写入 locked_by、locked_until、attempt_count
  ↓
复制 URL、ETag、Last-Modified 和 claim identity
  ↓
提交并关闭会话
~~~

完整 claim identity 至少包含：

~~~text
workspace_id
raw_posting_id
worker_id
attempt_count
locked_until
refresh_attempt_id
~~~

### 13.3 外部访问

~~~text
WebSearchService.fetch_page()
  ↓
JobStatusClassifier.classify()
  ↓
生成不可变分类 DTO
~~~

网络访问期间：

- 不持有 `AsyncSession`；
- 不持有行锁或数据库事务；
- 可在独立短会话中续租；
- 任务取消时关闭响应流和浏览器资源；
- 超过租约且续租失败后，旧 Worker 失去写权限。

### 13.4 保存成功

~~~text
开始新短事务
  ↓
锁定 refresh state
  ↓
校验 worker_id、attempt_count 和 locked_until
  ↓
按 refresh_attempt_id 幂等追加 observation
  ↓
更新 last_success_at、ETag、Last-Modified
  ↓
计算 next_refresh_at
  ↓
清除租约并提交
~~~

如果所有权已变化，旧 Worker 不得追加观察或更新状态。

### 13.5 保存失败

可重试失败：

- 更新 `consecutive_failures`；
- 保存稳定错误码；
- 计算指数退避；
- 保留旧 observation；
- 清除当前租约。

不可重试失败：

- 设置 `paused` 或 `disabled`；
- 保存 `disabled_reason`；
- 不再自动领取；
- 保留人工恢复入口。

### 13.6 伪代码

~~~python
async def run_once() -> bool:
    claim = await claim_due_refresh_state()
    if claim is None:
        return False

    heartbeat = start_lease_heartbeat(claim)
    try:
        fetch_result = await safe_fetcher.fetch(claim.fetch_request)
        classification = status_classifier.classify(
            claim.posting_context,
            fetch_result,
        )
        await persist_classification_if_owner(claim, classification)
    except CancelledError:
        await shield_release_exact_claim(claim)
        raise
    except RetryableFetchError as error:
        await record_retryable_failure_if_owner(claim, error)
    except PermanentFetchError as error:
        await suspend_if_owner(claim, error)
    finally:
        await cancel_and_wait(heartbeat)

    return True
~~~

## 14. 调度、限流与退避

### 14.1 初始默认策略

| 当前结果 | 下次刷新 |
| --- | --- |
| 新建 eligible 目标 | 立即或加入随机抖动后执行 |
| 最近确认 active | 24 小时 |
| 最近确认 unknown | 6 小时 |
| 第一次 404，需要确认 | 1 至 6 小时 |
| closed/inactive | 7 天 |
| closed/inactive 连续 30 天 | 暂停自动刷新 |
| 403、429、5xx、超时 | 指数退避 |

建议失败退避：

~~~text
1 小时 → 6 小时 → 24 小时 → 72 小时 → 7 天
~~~

具体周期必须由版本化来源策略管理，不能永久写死在算法中。

### 14.2 域名级限制

必须维护域名级：

- 最大并发；
- 最小请求间隔；
- 429 冷却时间；
- 最近错误率；
- 熔断状态；
- 浏览器任务上限。

刷新时间应加入随机抖动，避免大量目标在整点同时访问同一来源。

### 14.3 条件请求

来源支持时保存并发送：

~~~text
If-None-Match
If-Modified-Since
~~~

HTTP 304 可以减少带宽，但是否能作为新的 active 观察必须由来源策略决定。只有此前存在可靠 active 观察且请求本身成功时，才可以刷新观察时间。

### 14.4 `valid_until` 对齐

当前全局 `valid_for=24h` 只适合作为初始默认值。实施后，`valid_until` 应与来源刷新策略和状态证据 SLA 对齐：

- 当前来源应在 24 小时内刷新，则 `valid_until` 不应超过该窗口；
- 来源只能低频访问，则必须明确显示较低的新鲜度和更长刷新周期；
- 刷新失败不能延长旧证据有效期。

## 15. 时效评分与查询组合

### 15.1 `market_freshness_score`

有可靠 active 观察时：

~~~text
observation_age_days = query_as_of - status_observed_at

market_freshness_score =
    round(100 × 2 ^ (-observation_age_days / source_half_life_days), 1)
~~~

closed 或 inactive 的市场时效分为 0。没有可靠状态观察时，只允许使用 Rubric 中已经定义的发布时间或采集时间回退；缺少必要证据时为 `null`。`temporal-policy-v2` 对发布时间估计使用 60 天半衰期和 80 分上限，对采集时间代理使用 21 天半衰期和 60 分上限；两种回退都不能赋予 `current_active_count_eligible` 资格。

### 15.2 查询时动态组合

岗位详情和导入条目查询应：

1. 读取最新静态快照评测；
2. 读取 `query_as_of` 之前最新的状态观察；
3. 使用该评测中记录的策略版本或当前明确选择的版本计算 D；
4. 计算 `temporal_score`；
5. 当 A/B/C/D/E 全部存在时计算 `jd_overall_score`；
6. 返回本次 `score_as_of=query_as_of`、观察 ID、状态依据和限制；
7. 不修改静态评测行。

该结果可复现，因为权威输入均已保存：

- 静态评测 ID；
- 状态观察 ID；
- `query_as_of`；
- temporal policy version；
- content provenance/corpus snapshot version。

### 15.3 列表性能

小规模列表可以批量读取最新 observation 后在服务层确定性组合，禁止逐条 N+1 查询。

当排序、筛选或分页必须直接依赖当前 `jd_overall_score` 时，可新增：

~~~text
job_quality_current_projections
- workspace_id
- job_version_id
- static_evaluation_id
- status_observation_id
- temporal_policy_version
- score_as_of
- valid_until
- temporal_score
- jd_overall_score
- current_active_count_eligible
- projection_input_digest
- updated_at
~~~

该表是可重建投影。状态观察或策略更新后可重算覆盖，不替代历史权威记录。

### 15.4 LLM 边界

当前分数组合不调用 LLM。状态分类的 Agent LLM fallback 不得：

- 自行访问来源页面或接收完整原始 HTML；
- 根据页面可访问、截图或常识猜测 active；
- 把网络错误解释为 closed；
- 提交页面输入中无法逐字回验的状态证据；
- 修改 `observed_at`；
- 延长 `valid_until`；
- 提交 `market_freshness_score` 或 `jd_overall_score`。

## 16. API 与可观测状态

### 16.1 当前质量摘要

现有 `quality_scores` 继续承载当前组合结果，并明确：

- `snapshot_evaluation_id` 指向静态评测；
- `status_observation_id` 指向动态状态证据；
- `score_as_of` 是本次组合时点；
- `valid_until` 是当前状态证据和来源策略得出的窗口；
- `basis` 区分真实状态观察和时间回退；
- `current_active_count_eligible` 只在 active 证据未过期时为 true。

当前契约已破坏性移除有歧义的单一 `evaluation_id`，显式使用：

~~~text
snapshot_evaluation_id
status_observation_id
~~~

但该变化必须同步更新 OpenAPI、Pydantic Schema、JSON Schema、示例和前端类型，不能只修改运行时响应。

### 16.2 刷新运维摘要

管理员或内部诊断接口可以返回：

~~~text
refreshability
last_attempt_at
last_success_at
next_refresh_at
consecutive_failures
last_error_code
disabled_reason
~~~

普通岗位消费者不需要看到 Worker 租约字段。

### 16.3 人工刷新

人工触发只负责把 `next_refresh_at` 提前，并由 Worker 正常领取。HTTP 请求本身不得在 API Router 内同步执行。

人工触发必须：

- 校验 Workspace 和资源权限；
- 设置幂等键；
- 遵守来源冷却和全局熔断；
- 返回已排队状态，不承诺即时完成。

## 17. 可观测性

### 17.1 指标

至少记录：

~~~text
status_refresh_due_total
status_refresh_claimed_total
status_refresh_succeeded_total
status_refresh_unknown_total
status_refresh_closed_total
status_refresh_failed_total
status_refresh_lease_lost_total
status_refresh_latency_ms
status_refresh_response_bytes
status_refresh_http_status_total
status_refresh_classifier_result_total
status_refresh_consecutive_failure_count
status_refresh_active_observation_age_seconds
~~~

指标必须可按分类器版本和受控域名聚合，但不得把完整 URL、查询参数或敏感内容作为高基数标签。

### 17.2 日志

日志至少包含：

- refresh attempt ID；
- raw posting ID；
- Worker ID 和 attempt count；
- 分类器版本；
- 安全的来源主机名；
- HTTP 状态和稳定错误码；
- 分类结果和 machine reason code；
- 各阶段耗时；
- 租约是否丢失。

日志不得包含完整响应正文、Cookie、Authorization、个人数据或未经清理的查询参数。

### 17.3 告警

建议告警：

- 分类器的 unknown 比率突然升高；
- 某域名持续出现 403/429；
- due backlog 持续增长；
- lease lost 或重复写入异常；
- active 观察年龄超过 SLA；
- SSRF 防护触发次数异常；
- 浏览器 Worker 内存或超时率异常。

## 18. 测试策略

### 18.1 分类器单元测试

通用分类器必须维护版本化 HTML fixture，覆盖：

- active 页面；
- 明确 closed 页面；
- inactive 页面；
- 软 404；
- 登录/验证码页面；
- 结构变化；
- 标题或岗位 ID 不匹配；
- 重定向后身份不匹配；
- 同一页面重复确认。

测试不得依赖实时网站。

### 18.2 安全测试

必须覆盖：

- `127.0.0.1`、`::1`；
- RFC 1918 私网；
- `169.254.169.254`；
- 内部 DNS 名称；
- DNS rebinding；
- 重定向到私网；
- IPv4-mapped IPv6；
- 非标准端口；
- 超大响应；
- 压缩炸弹；
- 无限重定向；
- 非 HTTP 协议。

### 18.3 Worker 并发测试

使用 `asyncio.Event` 或 Barrier 确定性验证：

- 两个 Worker 竞争同一 due row；
- 网络等待期间没有数据库 session；
- 租约续期；
- 租约丢失后旧 Worker 不得保存；
- 取消时释放准确 claim；
- 同一 refresh attempt 重试幂等；
- 失败退避；
- 暂停和人工恢复；
- 域名级并发限制。

### 18.4 数据库测试

- refresh state 的 CHECK、唯一约束和索引；
- `FOR UPDATE SKIP LOCKED` 竞争；
- `refresh_attempt_id` 幂等；
- 相同页面在不同刷新时间可以追加观察；
- 删除 raw posting 时的级联行为；
- 迁移 upgrade/downgrade/upgrade；
- Workspace 隔离。

### 18.5 评分测试

- active 观察随查询时点正确衰减；
- stale active 不能计入当前在招；
- closed/inactive 的市场时效分为 0；
- unknown 不补 0；
- 缺少 D 时总分为 null，不重分配权重；
- 查询组合不修改静态评测；
- 相同输入和策略版本可重复计算；
- 列表批量组合不产生 N+1 查询。

### 18.6 E2E 测试

使用受控本地 HTTP 测试服务模拟：

1. 导入带来源 URL 的 JD；
2. 创建 refresh state；
3. Worker 领取并访问 active 页面；
4. 追加 observation；
5. API 返回有依据的时效分；
6. 页面切换为 closed；
7. Worker 再次刷新；
8. API 返回 closed、市场分 0 和不可计入当前在招；
9. 页面返回 429；
10. 旧状态保留但按 SLA 过期。

本地 E2E 不能替代真实来源试点。真实来源验证必须明确访问范围、频率、停止条件和数据清理方案。

## 19. 分期实施

### Phase 0：数据准备与来源盘点

交付：

- 统计真实数据库中的 URL 覆盖率和来源域名分布；
- 准备 active/closed/unknown Gold 页面 fixture；
- 明确来源限流策略；
- 提供历史 URL 人工核验回填工具；
- 无 URL 记录明确标记为 `unrefreshable`。

停止条件：如果首批数据仍没有可靠 URL，不进入 Phase 1。

### Phase 1：静态 HTTP 最小闭环

交付：

- `job_status_refresh_states`；
- refresh attempt 幂等设计；
- WebSearchService 共享抓取入口和 SSRF 防护；
- 单一明确证据状态分类器；
- StatusRefreshWorker；
- observation 追加；
- 查询时动态时效分组合；
- 本地 E2E 和隔离 PostgreSQL 并发测试；
- 监控和来源级熔断。

约束：不引入浏览器；强规则优先，只有岗位身份已匹配的未决页面可调用有界 Agent LLM，且非 unknown 结论必须通过原文和置信度校验。

当前进度：模型、迁移、Repository、共享 `WebSearchService` 抓取入口、`ExplicitPageStatusClassifier`、`AgentLLMPageStatusClassifier`、人工岗位独立 `StatusRefreshWorker`、自动岗位列表发现状态、按导入来源分流、查询时动态组合、受控页面 fixture 和隔离 PostgreSQL 测试已完成。只有人工导入且通过安全预检的公网 URL 进入详情刷新队列；自动导入直接复用现有来源发现链路。独立外网出口、来源级指标/熔断、LLM 状态 Gold 集和真实来源准确率试点尚未完成，因此仍不能把本地测试解释为任意真实来源的准确率证明。

### Phase 2：来源扩展与浏览器兜底

进入条件：静态 HTTP 试点已证明状态准确率、错误处理和运维成本可接受。

交付：

- 按真实误差样本扩充通用分类规则；
- 隔离的 Playwright Fetcher；
- 来源级浏览器配额；
- 浏览器资源和安全测试；
- 分类器健康度和版本回滚。

### Phase 3：规模化与当前质量投影

进入条件：列表查询或排序出现可测量的性能瓶颈。

交付：

- `job_quality_current_projections`；
- 状态观察触发投影重建；
- 批量过期和重算；
- 来源容量规划；
- 分类规则发布、灰度和回滚流程。

## 20. 验收标准

以下勾选仅表示通用基础设施已经通过受控 fixture 或隔离数据库验证；
需要真实来源准确率验证、网络隔离或运维入口的项目仍保持未勾选。

### 20.1 数据边界

- [x] 无 URL 的 JD 不会进入刷新队列；
- [x] 无 URL 不会被补成 closed 或 0 分；
- [ ] URL 回填可追溯到人工或明确来源证据；
- [x] 原始 JD 快照不会被状态刷新覆盖。

### 20.2 状态正确性

- [ ] 每个启用来源都有 active/closed/unknown fixture；
- [ ] 403、429、5xx、超时和验证码均不会生成 closed；
- [ ] 单次 404 不会直接生成 closed；
- [ ] active 必须包含目标岗位身份和来源状态证据；
- [ ] 页面结构变化会触发 unknown 和分类器告警；
- [x] 相同页面在不同时间可以形成新的观察。

### 20.3 Worker 与数据库

- [x] 领取使用 `FOR UPDATE SKIP LOCKED`；
- [x] 外部访问期间没有打开的业务事务；
- [x] 保存前校验完整 claim identity；
- [x] 租约丢失的 Worker 无写权限；
- [x] 重试不会重复保存同一个 refresh attempt；
- [ ] 失败退避、暂停和恢复行为可验证；
- [x] 迁移在隔离数据库完成往返验证。

### 20.4 安全

- [x] 私网、loopback、链路本地和元数据地址均被阻断；
- [x] 每次重定向都重新校验；
- [x] 响应大小、协议、端口和超时均有上限；
- [x] 不使用用户 Cookie、账号或浏览器状态；
- [ ] 浏览器任务与主 API 及内网隔离；
- [x] 日志不包含完整页面或敏感信息。

### 20.5 评分与 API

- [x] 状态刷新仅在规则未决且岗位身份匹配时调用有界 Agent LLM；
- [x] 静态评分行保持不可变；
- [x] 时效分按查询时点和观察证据确定性计算；
- [x] 缺失维度保持 null，不补 0、不重分配权重；
- [x] stale active 不能计入当前在招；
- [x] 列表查询使用批量读取或投影，不产生 N+1；
- [x] OpenAPI、Pydantic、JSON Schema、示例和前端类型保持一致。

## 21. 主要风险与控制

| 风险 | 影响 | 控制 |
| --- | --- | --- |
| 当前数据没有来源 URL | 无法刷新 | 先盘点和人工回填；无 URL 保持 unrefreshable |
| 通用页面误判 | 错误关闭或错误 active | 严格身份与双标记门槛；默认 unknown |
| 站点结构变化 | unknown 激增 | 版本化 fixture、告警、分类规则灰度和回滚 |
| 403/429 和反爬 | 来源不可用 | 域名限流、退避、熔断；不绕过访问控制 |
| SSRF | 内网和凭证风险 | 应用校验 + 独立外网出口 + 重定向复检 |
| Playwright 资源消耗 | Worker 不稳定 | Phase 2、隔离容器、配额和严格超时 |
| 周期复制完整评测 | 数据膨胀、唯一冲突 | 动态组合，不复制 LLM 评测行 |
| 相同页面被证据摘要去重 | freshness 无法前移 | refresh attempt 幂等键与证据摘要分离 |
| Worker 租约竞争 | 重复写或旧 owner 覆盖 | 完整 fencing identity 和保存前校验 |
| 评分随时间变化难审计 | 历史不可复现 | 保存观察、静态评测、query_as_of 和策略版本 |

## 22. 已否决方案

### 22.1 假设存在官方 ATS API

否决原因：不能覆盖当前目标数据，也不能作为实现前提。

### 22.2 通用爬虫自动判断所有来源

否决原因：不同网站的岗位身份、关闭语义、软 404 和投递入口差异过大，误判风险不可接受。

### 22.3 把无约束 LLM 当作状态事实权威

否决原因：LLM 不能把网络失败或常识推断变成状态事实。当前实现只允许它复核已匹配岗位的有界页面文本，并由服务端执行逐字引用、置信度和关闭确认门槛；不满足即为 `unknown`。

### 22.4 每次刷新重新执行完整 JD 评分

否决原因：浪费 LLM 成本，重复保存大 JSON，并将动态状态与静态快照耦合。

### 22.5 删除评测唯一约束并周期复制整行

否决原因：只解决写入冲突，没有解决职责混合、数据膨胀和当前视图语义。

### 22.6 把状态抓取塞进 API 请求

否决原因：外部访问时延、限流和失败会破坏 API 延迟与事务边界，也无法可靠处理重试和租约。

### 22.7 第一阶段直接引入 Playwright

否决原因：当前还没有真实来源 URL 分布和静态 HTTP 覆盖数据，浏览器依赖会过早扩大部署、安全和运维成本。

## 23. 当前实现与规划边界

### 23.1 已实现

- `RawJobPosting.source_url` 和 `published_at` 字段，但均允许缺失；
- `job_status_observations` 追加式权威表，以及按 `workspace_id + refresh_attempt_id` 幂等写入；
- `job_status_refresh_states` 调度表、due 索引、状态约束和完整 fencing identity；
- `active/inactive/closed/unknown` 状态契约；
- `evaluate_temporal_quality()` 和半衰期计算；
- active 24 小时、closed/inactive 7 天的证据 SLA，stale active 不计入当前在招；
- `score_as_of`、`valid_until`、`score_status` 和查询时动态重算；
- `ImportWorker` 的短事务、claim、lease、heartbeat 和所有权校验模式；
- 导入成功或复用成功后登记 `eligible/unrefreshable/disabled`；
- `WebSearchService.fetch_page()` 统一承载协议、端口、DNS/IP、重定向、超时、Content-Type、响应大小和请求头控制，并且不回放 client auth 或来源 Cookie；
- 进程内域名并发、最小请求间隔和 429 冷却；
- 条件请求在 304 未回传 validator 时保留有效 ETag/Last-Modified，跨域重定向则清除条件头；
- 调度抖动只会提前、不会把下次刷新推迟到证据 SLA 之后；
- 独立 `StatusRefreshWorker`，网络访问期间不持有数据库会话，并支持续租、接管、退避、暂停、取消释放和关闭确认；
- 单一版本化分类入口：`ExplicitPageStatusClassifier` 强规则优先，`AgentLLMPageStatusClassifier` 仅复核已匹配岗位的未决页面，证据不足返回 `unknown`；
- 有界 `evidence_payload`，应用层裁剪和 PostgreSQL 8 KiB CHECK 双重约束；
- 岗位详情和导入条目列表基于最新 observation 动态组合 v3 摘要，列表使用 lateral 批量查询而非 N+1；
- OpenAPI、Pydantic、JSON Schema、示例和前端类型同步；
- 受控 active/closed/unknown fixture、SSRF/重定向测试、Worker 测试和隔离 PostgreSQL 并发测试。

### 23.2 尚未启用或尚未实现

- 真实来源 active/closed/unknown Gold 页面和准确率报告；
- 独立外网出口或容器网络策略。应用层校验不能替代该上线阻断项；
- 跨进程/跨实例共享的域名限流、近期错误率、来源级熔断和指标告警；
- 浏览器隔离运行时；
- 历史 URL 回填工具；
- 人工恢复/手动刷新运维 API；
- closed/inactive 连续 30 天后的独立停刷策略；
- `job_quality_current_projections` 以及按当前综合分执行数据库级排序和筛选；
- 真实来源试点报告。

上述缺项不影响无来源 URL 的 JD 完成导入和静态评分。人工导入且无 URL 或安全校验失败时，记录只会被登记为不可刷新或禁用，不会被猜测为 active/closed；自动导入则可以凭实际招聘列表发现确认 active，不依赖独立详情 URL。两种路径都不会给缺失维度补 0 分。

## 24. 实际代码落点

以下通用基础设施文件已经存在：

| 能力 | 建议位置 |
| --- | --- |
| 刷新状态与观察模型 | `backend/src/artifex/models/job_comprehensive_quality.py` |
| 刷新状态 Repository | `backend/src/artifex/storage/postgres/job_status.py` |
| Safe Fetcher 与强规则分类器 | `backend/src/artifex/ingestion/job_status.py` |
| Agent LLM 状态 fallback | `backend/src/artifex/ingestion/job_status_llm.py`、`backend/src/artifex/llm/prompts/job_status_classification.py` |
| StatusRefreshWorker | `backend/src/artifex/ingestion/status_refresh_worker.py` |
| 时效规则和当前分数组合 | `backend/src/artifex/evaluation/job_comprehensive_quality.py` |
| Dishka 注册 | `backend/src/artifex/ioc/provider.py` |
| 配置 | `backend/src/artifex/core/settings.py` |
| Alembic 迁移 | `database/postgres/migrations/versions/` |
| 分类器 fixture | `backend/tests/fixtures/job_status/` |
| 单元和并发测试 | `backend/tests/unit/`、`backend/tests/integration/` |
| 运维回填工具 | `backend/tools/` |

不得创建第二套 FastAPI App、SQLAlchemy Base、数据库引擎、Session Factory 或通用任务调度基础设施。

## 25. 上线前仍需确认的输入

来源访问已经统一批准，运行时不再维护来源注册表。以下参数仍需由业务或运行环境明确：

1. 默认刷新频率和并发上限；
2. active、inactive、closed 页面 Gold 样本；
3. 允许保存的状态证据内容和保留期限；
4. 独立外网出口或容器网络隔离方案；
5. 历史 URL 回填责任人和核验流程；
6. 是否需要普通用户可见的手动刷新入口；
7. 是否需要按当前综合分做数据库级排序和筛选。

在真实来源准确率和网络隔离未验证前，可以运行通用刷新基础设施，但不能宣称任意真实招聘来源都具有相同的状态识别准确率。

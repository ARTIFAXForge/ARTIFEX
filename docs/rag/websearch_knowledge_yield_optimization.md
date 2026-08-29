# ARTIFEX WebSearch → Dynamic Knowledge 知识产出优化报告

日期：2026-08-22

> 历史优化快照：本文保留当时基线、代码改动和未重跑项。其测试数、条目数和
> 网络产出不是会自动更新的当前指标；现行实现需回到 `backend/src/artifex/rag/`
> 与带日期的最新运行产物核对。

## 结论

已完成生产链路内的知识产出优化，并通过 26 个相关单元/回归测试及 Ruff 检查。优化目标是让搜索结果在进入 Fetcher 前更贴合任务，让提取结果在进入 Knowledge Gate 前完成任务约束、别名合并和 Claim 级证据聚合。

本报告没有把单元测试当作真实 E2E，也没有把 Fake Provider 结果标记为真实通过。优化后的真实 Aliyun IQS E2E 尚未重新执行；真实基线结果见 `real_websearch_dynamic_knowledge_e2e.md/json`。

## 优化前真实基线

| 指标 | 基线结果 |
|---|---:|
| IQS 查询数 | 3 |
| 去重 SearchHit | 10 |
| Fetch 成功 / 失败 | 5 / 5 |
| EvidenceSpan | 5 |
| ClaimCandidate | 1 |
| Accepted / Review / Rejected | 0 / 1 / 0 |
| PostgreSQL / KnowledgeVersion / Outbox | 未到达（无 Accepted） |

## 本轮实现

1. 查询族和来源策略进入 `SearchRequest.metadata`，Round 1 进行候选发现，Round 2 只做候选验证。
2. 增加确定性相关性评分和运行期 FetchabilityStats；不相关职位降低排名，临时抓取失败降低当前任务得分但不永久封禁。
3. 搜索结果执行“去重 → 相关性/来源/可抓取性排序 → Fetch”，避免先抓取低价值结果。
4. 增加 `CandidatePool`，对实体别名、ClaimKey、证据 ID 做合并；`MCP` 与全称统一。
5. 对职业技能发现/变更检测过滤公司、地点、薪资等非目标知识；Round 2 无候选焦点时拒绝规划。
6. 保留现有 Gate 阈值，不自动提升审核结果。

## 预算

- Round 1：每查询最多 8 个结果，最多 8 个文档。
- Round 2：每查询最多 5 个结果，最多 10 个文档，最多 3 个候选，每候选最多 2 个验证查询。
- 全局真实 runner：最多 2 轮、3 个查询、10 个文档、LLM concurrency=1。

## 验证状态

```text
UNIT_REGRESSION = PASS (26 passed)
RUFF = PASS
REAL_ALIYUN_IQS_REVALIDATION = NOT_RUN
FAKE_PROVIDER_E2E_CLAIM = NOT_USED
SCHEMA_OR_MIGRATION_CHANGE = NONE
```

重新执行真实链路后，应继续输出真实 Search URLs、Fetched Documents、Evidence、Claims、Accepted/Review/Rejected、token usage 和 latency；如某阶段失败，报告必须保留实际失败点。
## 优化后真实 E2E（2026-08-22）

本次已使用真实 DeepSeek + Aliyun IQS 重跑同一任务，未使用 Fake Provider，Gate 阈值未修改。真实链路到达 Fetch 和 Evidence，在 LLM Extraction 阶段未形成 ClaimCandidate，因此没有进入 PostgreSQL、KnowledgeVersion 或 Outbox。

| 指标 | 优化前 | 优化后 | 结论 |
|---|---:|---:|---|
| IQS 查询数 | 3 | 3 | 持平 |
| 去重 SearchHit | 10 | 10 | 持平 |
| Relevant SearchHit | 未记录 | 现有 runner 未单独记录，不能臆测 | 观测字段缺失 |
| Fetch 成功 / 失败 | 5 / 5 | 8 / 0 | 成功率 50% → 100% |
| Candidate Skill Count | 1 | 0 | 提取阶段失败 |
| EvidenceSpan | 5 | 8 | 增加 |
| Evidence Per Candidate | 1 | N/A | 无候选 |
| Independent Source Clusters | 1 | 0 | 未进入候选聚合 |
| Accepted / Review / Rejected | 0 / 1 / 0 | 0 / 0 / 0 | 未强行放行 |
| PostgreSQL / Version / Outbox | 未到达 | 未到达 | Gate 保护生效 |

### 优化后阶段状态

```text
TASK_UNDERSTANDING = PASS
SEARCH_PLANNING = PASS
IQS_SEARCH = PASS (3 provider calls, 15 raw hits, 10 deduplicated hits)
FETCH = PASS (8 success, 0 failed, 100% success rate)
EVIDENCE = PASS (8 spans)
LLM_EXTRACTION = FAIL (0 candidates; 7 documents DynamicKnowledgeError)
VALIDATION = FAIL (0 validated)
KNOWLEDGE_GATE = PASS (0 accepted, 0 review, 0 rejected; threshold unchanged)
POSTGRES_PERSISTENCE = NOT_REACHED
KNOWLEDGE_VERSION = NOT_REACHED
OUTBOX = NOT_REACHED
GRAPH_REBUILD = NOT_RUN
```

真实 token usage：Task Interpreter `1 / 1476 input / 3109 output`；Planner `2 / 1645 / 2370`；Extractor `1 / 1144 / 142`。总延迟约 `460569 ms`。真实 URL、文档、Evidence 和脱敏错误详见 `real_websearch_dynamic_knowledge.md/json`。
## 抽取修复后三次真实尝试

| 尝试 | Fetch 成功/失败 | 抽取结果 | Candidate Skill | Accepted/Review/Rejected | 主要情况 |
|---|---:|---|---:|---:|---|
| 1 | 8/1 | FAIL | 0 | 0/0/0 | 4 次抽取超时；3 次 Evidence 绑定过严；1 条无关 OBSERVED_IN 被过滤 |
| 2 | 8/0 | PASS | 41 | 0/41/0 | Evidence 片段绑定修复生效；Gate 正常拦截 |
| 3 | 8/0 | PASS | 47 | 0/47/0 | 抽取结果稳定生成；Gate 正常拦截 |

修复内容：抽取证据窗口从 12,000 缩短为 4,000 字符；Evidence 绑定从“必须等于整条 EvidenceSpan”改为“引用片段必须属于 EvidenceSpan”，仍然保持 Evidence 约束，不允许脱离原文生成 Claim。第 2、3 次均未使用 Fake Provider。

三次原始脱敏报告：`real_websearch_dynamic_knowledge_e2e_attempt1.md/json`、`real_websearch_dynamic_knowledge_e2e_attempt2.md/json`、`real_websearch_dynamic_knowledge_e2e_attempt3.md/json`。当前主报告为第 3 次结果。

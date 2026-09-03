# ARTIFEX 当前实现与报告口径

> 核对日期：2026-09-03
> 代码基线：`origin/main@7b03ca12`
> 用途：统一比赛报告、PPT、演示视频和验收材料中的“已实现 / 历史结果 / 未验证”口径。

## 1. 当前可演示的业务闭环

| 能力 | 当前主流程 | 当前版本或关键契约 | 可声称的结果 | 不能声称的结果 |
| --- | --- | --- | --- | --- |
| JD 导入、清洗、解析与质量评估 | 数据源或手工导入 → 清洗与证据分段 → LLM 结构化抽取 → 技能解析 → 五维质量快照 → PostgreSQL → Outbox/图投影 | 抽取 Prompt `1.3.3`；Rubric `jd_comprehensive_rubric_v3.0`；综合策略 `jd-overall-policy-v4`；来源检测 `jd-provenance-detector-v4` | 有完整代码、契约、持久化、Worker 和证据追溯闭环；岗位详情可直接查看综合分和五个维度，批量导入支持可选公司字段 | 正式 120 条 JD 推理尚未执行，不能先写“准确率 ≥90%”；仓库内评测导出不是正式 Gold |
| JD 内容复用检测 | 增量词法/可选向量召回 → 词法证据复核 → 自动关系与独立性分数 | v4；迁移 `0078`—`0082` | 只判定**跨数据源**内容复用；同一数据源内重复不判定抄袭或跨源复用 | 文本相似不等于法律意义上的抄袭；同源重复不应进入该指标 |
| 新岗位生成 | 用户给出岗位方向 → 已发布岗位/技能证据和生态趋势召回 → 有界 LLM 生成 → 技能、方向和证据校验 → 原子创建并发布 `JobVersion` | `POST /api/v1/emerging-jobs/generate`；operationId `generateAndPublishEmergingRole`；Prompt `directed-job-generation/1.5.0` | 成功即直接发布；返回 `published`；失败按 400/409/503 fail-closed，不写岗位 | 不能把 HTTP 成功、候选分析或未校验 Web 摘要写成已发布新岗位 |
| 新岗位分析 | 已发布岗位技能画像 → 聚类、新颖度和动态特征 → 候选记录 | `emerging-role-discovery/1.5`；`/analyze`、候选列表/详情/编辑 | 可生成和编辑分析候选，供研究、比较和留痕 | 分析候选不是正式 `Job`，当前没有“候选一键晋升为正式岗位”的自动桥接 |
| 既有岗位能力更新 | 当前岗位版本 + 已缓存生态趋势和岗位证据 → 有界 LLM 完整改写 → 对每个旧技能 retain/remove 校验 → 原子发布新 `JobVersion` | `POST /api/v1/jobs/{job_id}/evolution/optimize`；operationId `optimizeAndPublishJob`；算法 `capability-evolution/3.2`；Prompt `job-optimization/1.4.0` | 成功即直接发布不可变新版本，响应固定 `human_review_required=false` | 不能再把旧 RoleCapability 审批接口写成当前用户主流程 |
| 既有岗位统计分析 | 多窗口/生态趋势分析 → `RoleCapabilityProfile` 候选 → 兼容审批接口发布独立画像 | `job-evolution/1.3`；`analyze/latest/profile/approve` | 作为分析与兼容链路仍在后端保留 | 它不改写正式岗位 `JobVersion`，也不是当前岗位库页面的必经步骤 |
| 岗位生命周期 | 岗位库查看/编辑 → 归档 → 恢复为 published | `archiveJob` / `unarchiveJob` | 支持归档和恢复；编辑会产生可追溯新版本 | 当前没有单岗位硬删除 API；数据源删除不等于单岗位删除 |
| 简历解析与人岗匹配 | PDF/DOCX → 经历证据画像 → 岗位成功画像 → 逐要求 evidence adjudication → 匹配、差距和追问 | 简历 Prompt `3.6.0`（`v2_structured` 管线为 `2.0.0`）；匹配算法 `evidence-grounded/2.3.0`；匹配 Prompt `1.2.0` | 支持 direct/equivalent/transferable/potential 等逐项证据裁决和版本绑定 | 未执行正式 100 份简历、100 对匹配验收前，不能写“准确率 ≥90%” |
| 全景与图谱 | 已发布岗位/技能 → 多维聚合；PostgreSQL 事实 → Outbox → Neo4j/Qdrant 可重建投影 | Panorama 三个只读 API；岗位/领域/GraphRAG 页面 | 可按领域、级别、技能技术栈查看并追溯到岗位版本 | 图页面能打开不等于所有业务事实均已通过质量门禁 |
| Agent | 会话/Run/事件/暂停恢复/Action 决策 → 已注册读写 Tool → Receipt 与审计 | 当前写 Tool 使用 `ask_me` 监督模式 | 后端核心运行时和 25 个业务 Tool 已实现；正式 `/app` Agent 工作台与开发态 `/agent-test` 都能完成 R2 Action 决策 | 真实部署的 Worker/Receipt 终态尚未验证；`review_for_me`、`full_access` 未完成；Agent 动作审批与岗位发布审批不是同一概念 |

新岗位和既有岗位在当前产品中的闭环是：

```text
新岗位：方向 + 真实证据 → 生成与校验 → 直接发布 JobVersion → 可编辑 → 可归档/恢复

既有岗位：当前 JobVersion + 趋势/岗位证据 → 优化与旧技能完整裁决
        → 直接发布新 JobVersion → 可再次编辑 → 可归档/恢复
```

这两个主流程已经去掉业务人工审核步骤，以降低持续审核负担。系统仍保留三个不同概念，报告中不得混写：

1. 新岗位的**分析候选状态**：用于研究结果、人工改名和历史留痕，不是发布审批队列；
2. 旧 RoleCapability 的**兼容审批接口**：只发布独立能力画像，不是当前岗位版本更新入口；
3. Agent 的**动作审批**：约束自动化 Tool 写操作，不决定岗位生成/优化接口是否发布。

## 2. 当前页面与产品边界

- 岗位库页面已覆盖创建、AI 新岗位生成、岗位编辑、AI 能力更新、归档和恢复。
- 岗位详情已展示服务端返回的 JD 综合分、五个维度、评分规则和快照时间；没有评分时保持“未评测”说明，不把缺失证据显示为 0 分。
- 数据源页面已覆盖编辑、手工导入、归档、恢复和删除；删除数据源时按来源归属处理关联任务/岗位，不可写成“任意单岗位硬删除”。
- 来源发现 Worker 已对可重试抓取错误执行有上限的指数退避，并在 HTTP 与浏览器抓取之间共享域级并发、限流和 `Retry-After` 冷却；持久化错误会脱敏并限制长度。它提升故障恢复能力，不代表外部来源始终可访问。
- 简历解析、人岗匹配、能力图谱、GraphRAG、导入运行、技能/领域治理和 Agent 工作台均有实际入口；正式 Agent 工作台支持会话、Run、事件、追问、运行控制，以及 R2 Action 的脱敏摘要与批准/拒绝（`ChatThread` + `useAgentRun.decideAgentAction`）。开发态 `/agent-test` 只作完整协议验证，不再是 R2 决策的唯一入口。
- 仓库已提供后端、前端和独立 Embedding 服务的 Docker 打包与 Compose 编排；这证明交付配置已进入代码库，不等于任何目标环境已经部署或完成生产验收。
- 数据驱动的“新岗位发现”候选池当前没有页面入口：`/app/insights/emerging-jobs` 未挂载路由（`sectionWiring.test.ts` 固化为 404），`features/emerging-jobs/` 只保留 API 客户端；分析、候选列表/详情/编辑四个接口可经 Agent 工作台的 `emerging_jobs.analyze`（R2）与 `emerging_jobs.candidates`（只读）两个 Tool 触达。界面上直接可用的是 `POST /emerging-jobs/generate` 的“AI 新岗位生成”，它由人工给出方向，不是数据驱动的发现。“岗位动态”整块已于 2026-08-30 下线：页面、导航、路由与 `features/job-dynamics/` 全部删除，`/dashboard/posting-trend` 与 `/dashboard/role-growth-by-source` 因此没有前端消费方。

## 3. 报告可信度分层

### 3.1 当前事实源

以下文档应作为提交材料的当前事实入口：

- 本文：当前实现、主流程、版本和未实现边界；
- `docs/evaluation/xh-202621-acceptance-test-plan.md`：正式 120/100/100 验收方案与执行状态；
- `docs/evaluation/jd-quality-evaluation-rubric.md`：JD 五维评分、状态和跨源内容复用口径；
- `docs/evaluation/resume-evidence-matching.md`：现行简历证据提取和匹配语义；
- `docs/evaluation/jd-status-refresh-design.md`：人工导入页面刷新、自动来源列表观察与时效分组合；
- `docs/evaluation/job-capability-ecosystem-evolution-report.md`：生态趋势与既有岗位直接优化的实现和历史实测证据；
- `docs/architecture/open-world-technology-trend-discovery.md`：开放世界趋势发现架构；
- `docs/architecture/agent-runtime-spec.md`：Agent 模式、Tool Registry、Decision/Receipt 和未交付项；
- `docs/api/dashboard-backend-support.md`：Dashboard 真实指标、空值、缓存和部署口径；
- `docs/research/job-panorama-implementation.md`：全景图谱聚合与 API；
- `docs/rag/workspace_retrieval_readiness_bootstrap_report.md`：RAG 代码边界和最新带日期实测；其中数据库数量、延迟和指标仍是快照；
- `docs/rag/UI_MIGRATION_TRACKER.md`：当前 V2 视觉与导航基线，最终以 `tokens.css` 和 `navigationConfig.ts` 的代码为准。
- `frontend/README.md`：前端运行、开发命令、当前页面能力与交付限制；其历史接口明细段落已单独标记。

### 3.2 历史快照

下列文件保存特定日期、特定算法版本或特定数据库的实验，不应把其中数字自动外推为当前效果：

| 文件 | 历史性质 | 当前引用方式 |
| --- | --- | --- |
| `docs/architecture/job-capability-evolution-technical-summary.md` | 2026-08-23、JD-heavy `job-evolution/1.2` | 用于说明旧方案和为何改为生态优先，不作为现行审批流程 |
| `docs/research/job-capability-evolution-implementation.md` | 2026-08-24、v2 RoleCapability 画像链路 | 仅作兼容分析链路与演进历史 |
| `docs/research/新兴岗位发现方法对比评测报告.md` | 2026-08-22 合成方法族比较 | 保留方法论结论，不冒充 v1.5 真实数据结果 |
| `docs/research/新兴岗位发现真实JD评测报告.md` | 2026-08-24、70 JD、分析 `1.4` | 保留该次只读实验；当前规则线已到 `1.5`，正式生成走直接发布接口 |
| `docs/evaluation/open-world-technology-trend-real-run-20260825.md` | 单次 17 源扫描 | 只引用该扫描 ID、来源、Token、耗时和结果，不写成持续实时覆盖 |
| `docs/evaluation/open-world-technology-trend-real-run-20260826.md` | 单次完整采样扫描 | 1107 证据、228 主题、Token 与耗时均绑定该次 scan；`publishable` 不是已发布岗位 |
| `docs/research/resume-matching-algorithm-benchmark.md` | 旧词表/分类算法 Benchmark v2 | 只作算法演进对照；现行策略为 `evidence-grounded/2.3.0` |
| `docs/research/a10-production-model-report.md` | A10/A5 旧分类与技能精排实验 | 旧指标只用于算法演进对照，不再称为 Production 或当前最优架构 |
| `docs/research/技能相似字段合并性能测试报告.md` | Windows CPU + E5 + DeepSeek 的 1,000 pair 实验 | 只引用当时吞吐/Token，不外推为当前 Resolver SLA 或准确率 |
| `docs/architecture/agent-implementation-plan.md`、`agent-integration-report.md` | 2026-08-14 阶段计划 | 当前 Agent 事实只读 `agent-runtime-spec.md`；“空 Tool Registry/唯一匹配 Tool”已过时 |
| `docs/architecture/agent-foundation-framework.md`、`docs/research/agent-solution-proposal.md` | Agent 基础设计与选型历史 | 保留设计理由；当前已选 LangGraph 且 Registry 为 25 Tool，旧“全写操作业务审核”不是岗位产品规则 |
| `docs/evaluation/agent-context-compaction-final-plan.md` | 2026-08-21 Typed Prompt Projection 方案 | 消息历史有界压缩已部分落地；Tool observation Projection、digest 与模型摘要仍未实现 |
| `docs/architecture/agent-safety-boundary-v1-work-report.md` | V1 当次工作与 52 项定向测试 | 不冒充当前全仓或真实 Agent E2E |
| `docs/rag/ARTIFEX Evidence RAG 集成验证报告.md`、`ARTIFEX Evidence RAG Phase 2 Qdrant Dense Retrieval 工作完成报告.md` | RAG Phase 1/2 历史交付 | 当前读取 `workspace_retrieval_readiness_bootstrap_report.md`，数字仍按各自日期解释 |
| `docs/rag/ARTIFEX Smoke Knowledge Gate 最新运行报告.md`、`ARTIFEX Smoke Knowledge Gate 测试报告.md` | 受外部 LLM 阻断的 smoke 历史运行 | 文件名保留兼容，但不是最新总体状态，也不能反写成 E2E 已通过 |
| `docs/rag/worklog_evidence_rag_phase5_reranker.md`、`worklog_bge_reranker_runtime_fix_acceptance.md`、`worklog_phase5_reranker_http_e2e_acceptance.md` | Reranker 从离线到 HTTP 的三个时序快照 | 以最后 HTTP `PARTIAL/FAIL` 解释当时 CPU 性能；不得包装为生产 PASS |
| `docs/rag/worklog_artifex_phase7_unified_retrieval.md` | Phase 7 实施中快照 | 代码已收口为 retrieval-only；真实数据可用性只按新 readiness 运行判定 |
| 其他 `docs/rag/worklog_*.md`、`WEBSEARCH_DEV.md` 和分阶段工作说明 | RAG/WebSearch 演进日志 | 保留当时范围和证据；“未实现”、测试数、网络成功率和指标都不外推为当前结论 |
| `docs/rag/ARTIFEX GraphRAG Community Reports 切换 qwen3.7-plus 任务说明.md`、`worklog_graphrag_qwen_structured_output_fix.md` | Microsoft GraphRAG 修复任务与排障 | 离线 Index/Local Search 不再是在线 readiness 必要条件；定向测试不等于完整 index PASS |
| `docs/rag/*_e2e*.md`、`graphrag_full_e2e.md`、`deepseek_llm_smoke.md` | 原始运行/尝试产物 | PASS/FAIL 只绑定当次输入、配置和环境，不是当前健康监控 |
| `docs/rag/backend-local-change-summary.md` | 2026-08-27 未推送本地改动边界 | 不再作为当前 main 的发布状态或接口缺口清单 |
| `docs/rag/FRONTEND_BACKEND_AUDIT_2026-08-17.md`、`docs/api/claude-design-candidate-workflow-backend-truth.md`、`docs/research/dashboard-dynamic-collection-scope.md` | 旧前后端审计、设计 Truth Pack 和开发白名单 | 保留当时证据；路由数、Tool 数、缺口和修改权限不得外推为当前事实 |
| `frontend/DESIGN_SYSTEM.md` 中 V1 章节 | 旧视觉与信息架构基线 | 当前只采用 `ARTIFEX-WORKBENCH-BASELINE-V2`；以 UI Tracker、tokens 和 navigationConfig 为准 |

## 4. 正式提交前仍缺的证据

1. 在冻结输入上执行一次完整 120 条 JD、100 份简历、100 个人岗对的正式推理，生成三项点估计、95% 置信区间、分组结果和失败样例；三项都未实跑前不得先写 `≥90%`。
2. 生成覆盖率报告，确认全仓单元测试覆盖率是否达到 60%；已有测试数量或“测试通过”不能替代覆盖率。
3. 在提交环境验证 PostgreSQL、Neo4j、Qdrant、Worker、Outbox 和前端页面的完整运行闭环；本地实现不能直接写成已部署。
4. 为新岗位发现和趋势演化建立更大、独立标注的真实 Gold。70 JD 小样本和两个岗位正例只能证明可运行与存在有效案例，不能证明市场总体准确率。
5. 补齐比赛材料中的方案文档、PPT 和 10 分钟以内演示视频；演示必须同时展示新岗位直接发布、既有岗位直接更新、Before/After、来源证据、失败门禁和归档/恢复。
6. 若比赛演示要包含 Agent 写操作，应先把开发态 `/agent-test` 的 R2 Action 摘要与批准/拒绝能力接入正式 `/app` Agent 页面，并完成真实 Worker/Receipt E2E；否则只演示读操作和追问闭环。

## 5. 对外表述模板

推荐写法：

> ARTIFEX 已形成从多源 JD 导入、证据化解析、跨源内容复用识别，到新岗位直接生成发布、既有岗位能力直接优化发布、简历证据匹配和图谱投影的工程闭环。岗位修改生成不可变版本并保留审计；AI 生成/优化还保存参考来源、模型、Prompt 和 Evidence。证据不足或模型输出不合格时 fail-closed。当前实现不设置岗位业务审核队列，岗位发布后由用户继续编辑、归档或恢复。正式 120/100/100 准确率和 60% 覆盖率仍以冻结验收运行结果为准。

禁止写法：

- “系统已达到三项 90%”（正式验收尚未执行）；
- “同数据源重复属于抄袭”（当前只判断跨数据源内容复用）；
- “新岗位候选经人工审批发布”（当前产品主流程是证据校验后直接发布）；
- “岗位支持删除”（当前单岗位只支持归档/恢复）；
- “Agent 已可全自动执行所有写操作”（`review_for_me` / `full_access` 未完成）；
- “一次真实扫描证明长期市场趋势”（单次快照只能证明当时、该来源集合下的观察）。

# 删除链路 A（新兴岗位分析发现）并将其 Agent 入口迁移到链路 B

**决策**：① 新增删表迁移；② 删除 `emerging_jobs.analyze/.candidates` 两个 Agent 工具，新增 R2 审批写工具 `emerging_jobs.generate` 挂到 `DirectedJobGenerationService`；③ 删 8 个链路 A 评测脚本及依赖模块，研究文档归档注记。

**保留不动**：`discovery/pipeline.py` 及 cluster/novelty/define/dynamic/skills_clean/schema（链路 B 在 `job_generator.py:634` 复用）；`EmergingRoleDiscoveryRepository` 的 `list_listings/list_generation_references/find_generation_replay` 三方法；链路 B 全部（`job_generator.py`、`POST /emerging-jobs/generate` 路由与 schema、JobsPage 生成弹窗）。

## 1. 后端 src：删除链路 A 专属

**整文件删**：
- `discovery/service.py`（EmergingRoleService）
- `discovery/evaluate.py`、`discovery/llm_refine.py`
- `models/emerging_role.py`（四表 ORM；同步收敛 `models/__init__.py:199-204,416-420`）
- `evaluation/emerging_contract.py`
- `agent/tools/emerging_jobs.py`（旧两工具，见 §2 重写）

**文件内删**：
- `discovery/service_types.py`：删 MemberRecord/SkillRecord/CandidateRecord/DiscoveryRunRecord（:15-79），保留 Generation* 三个
- `discovery/__init__.py`：收敛 service 相关 re-export
- `storage/postgres/discovery.py`：删 `list_skill_demand_trends/_build_skill_growth/add_run/flush/list_candidates/get_candidate/update_candidate` 及四 ORM import
- `api/routers/emerging_jobs.py`：删 analyze + candidates GET/GET{id}/PATCH 四路由（:147-276）与 `_candidate_detail_schema`；保留 generate
- `api/schemas/emerging_job.py`：删 12 个 A 模型（:120-230），保留 B 的 7 个，更新 `__all__`
- `ioc/provider.py`：删 `provide_emerging_role_service`（:1119-1131）；保留 repository provider（B 注入用）
- `core/settings.py`：删 `emerging_role_semantic_mode/top_k`（:346-347，仅 service.py 消费）

## 2. Agent 工具：analyze/candidates → emerging_jobs.generate（R2）

**拆除旧接线**（manifests 与注册表双向 fail-closed，必须同步）：
- `agent/security/manifests.py:147-162` 删两条 manifest；`agent/runtime.py` 删 import(:95-98)、`_F1B_FROZEN_TOOLS` 两条(:200-201)、bound_tools 注册(:350-351)、`readable_resources` 的 "emerging_jobs"(:488)（`writable_resources`:510 保留，新工具仍写该资源）
- `agent/action_integrity.py`：删 dispatch 分支(:76-81)、`validate_emerging_analyze_action`(:222-265)
- `agent/action_runtime.py`：删 imports、`_EmergingInputChangedError`(:183)、提案预览分支(:424-447)、批准 dispatch(:648-663)、`_execute_emerging_analyze`(:957-1103)、receipt 校验(:1862-1867)、`_is_supported_tool_value` emerging 分支(:1976-1980)
- `agent/artifacts.py`：删 `EMERGING_ROLE_ANALYSIS` 枚举(:36)与投影(:84-96)；`api/schemas/agent.py:397` Literal 同步
- `agent/progress.py`：清理全部 emerging 条目与分支（:117-118,:178,:201-202,:279-290,:342-343,:363,:459-461,:476-518,:546,:588-593）
- `agent/permissions/admission.py`：删 `_EMERGING_OBJECT/_EMERGING_ANALYZE_ACTION/_explicit_emerging_analyze_intent` 与 intent 规则条目(:219-226,:301-306,:353-356)
- `agent/planner.py`：删 candidates 参数修复分支(:770-782)、`_EMERGING_DIRECTION_QUERY`(:1312)、`_infer_emerging_name_query`(:1336)；`_TOOL_ROUTE_GROUPS` 从「演化/生态/新兴」组移除两工具名但保留组（:1120,:1129,:1132-1140）
- `agent/tools/__init__.py`：清 import 与 `__all__`

**新增 `emerging_jobs.generate` v1（R2 persistent_write + approval_required）**，建议新文件 `agent/tools/emerging_jobs_generate.py`：
- 输入对齐 `EmergingRoleGenerateRequest` 字段（方向/查询等）；提案阶段仅产出审批卡摘要（方向、参数、目标数据源），不跑 LLM
- 批准执行调 `DirectedJobGenerationService.generate_and_publish`，`Idempotency-Key` 由 action id 派生（重放幂等）；输出含岗位摘要与生成质量分
- 配套：manifests.py 新 manifest；action_integrity 注册校验分支；artifacts.py 新投影 + 新 `AgentRunArtifactKind`（如 `directed_job_generation`）+ `api/schemas/agent.py` Literal 增值；progress.py 文案；admission.py 意图规则（"生成新岗位/定向生成"）；planner `_TOOL_ROUTE_GROUPS`「新兴」组与 `tools/registry.py:64-103`、`llm/prompts/agent/planner.py:20,30,38` 的工具指引改为 generate
- 历史数据：已持久化的 analyze Action/Artifact 在 decide/重放时 fail-closed，属预期，不迁移旧数据

## 3. 数据库迁移

新增 `20260904_0095_remove_emerging_role_discovery.py`（先核实当前 head 仍为 `20260902_0094`）：upgrade drop 四张 `emerging_role_*` 表（先 members/skills 后 candidates/runs），downgrade 复现 `20260820_0042` 建表 DDL + `20260824_0057` 三列。历史迁移文件不动。

## 4. 评测脚本与数据

整删 `backend/tools/`：`benchmark_emerging_{methods,temporal_holdout,contract,stability,real_jd,llm_refine,e2e}.py`、`run_emerging_discovery_e2e.py`；连带删产物 `backend/evaluation/emerging_e2e_benchmark.json`、`emerging_methods_benchmark.json`（若存在）。
`build_agent_live_dataset.py` 删 5 个 emerging case（:367-371,:491-494,:557-559,:765-781 等）并新增 generate case；`run_agent_benchmark_v2.py:1206-1218` 的 `cleanup.emerging_run` 分支同步。`benchmarks/agent/live/*.jsonl` 优先重跑再生成；若环境不具备则机械清洗 emerging 工具引用与 case 行并在 README 注明。

## 5. 契约

`contracts/api/openapi.yaml`：删 `/emerging-jobs/analyze`、`/emerging-jobs/candidates`（GET+PATCH）三条路径(:4118-4245)、`parameters/CandidateId`(:7142)、12 个 `EmergingRole{Analyze,Candidate,Member,Skill,Page,List,Detail,Edit}*` 组件(:7791-8047)；保留 generate 三组件。历史 legacy `EmergingJobCandidate*/PromoteCandidate*` 组件与两个示例 json 无 path 引用、属另一遗留域，本次不动。

## 6. 测试

**整删**：`test_emerging_llm_refine.py`（其中 :66-83 两条 skills_clean 用例迁入 `test_emerging_discovery.py` 保覆盖）、`test_emerging_eval_contract.py`、`test_emerging_discovery_e2e.py`、`test_agent_emerging_jobs_tool.py`。
**部分删**：`test_emerging_discovery.py`（evaluate/service 三用例 :209,:227,:493）、`test_emerging_discovery_repository.py`（:46,:65,:80 三条 skill trend 用例）、`test_main.py`(:759-761)、`test_contracts.py`(:2338-2341)、`test_config.py`(:1139)、`test_agent_planner.py`(:1103-1106,:1209,:1372)、`test_agent_progress.py`(:132-139,:214-243)、`test_agent_runtime.py`(:71-75,:639-641)、`test_agent_workbench_api.py`(:988,:1094-1096)、`test_agent_safety_boundary.py`(:25)。
**新增**：新工具单测（对齐旧 `test_agent_emerging_jobs_tool.py` 模式：提案摘要/批准执行/幂等重放/失败路径）；planner/progress/runtime/workbench 投影中 generate 的对应用例。

## 7. 前端

- 整删 `frontend/src/features/emerging-jobs/`（api.ts 无人引用）；`frontend/src/api/additionalFeatureApis.test.tsx` 删 import 与 describe 块(:147-195)
- `agent/agentLogic.ts:524,531` 工具标签、`agent/types.ts:578` artifact kind、`agent-workbench/workbenchLogic.ts:27-28,55-56` 标签 → 换成 `emerging_jobs.generate` 对应项
- `frontend/mocks/server.mjs`：删 emerging seed(:2228-2290) 与 analyze/candidates handlers(:5949-5972)，按需补 generate 的 agent mock
- 保留：jobs/api.ts 的 `generateEmergingJob`(:613)、JobsPage、DashboardPanoramaPage 的 'emerging' 生态标签、commandTemplates、sectionWiring.test 负向断言

## 8. 文档

- 归档注记（头部"链路 A 已下线，算法核心由链路 B 沿用"）：`docs/research/新兴岗位发现方法对比评测报告.md`、`新兴岗位发现真实JD评测报告.md`、`emerging-role-temporal-holdout-evaluation.md`
- 改写：`docs/research/emerging-role-discovery-implementation.md`（:19-23 两链路表格收窄、:304-311 四表段、:333、:348-360 路由表删 4 条、:370-395 评测/测试段）
- 架构/评估文档删改 emerging 行：`agent-runtime-spec.md`(:53,:144,:151,:188-189 改为 generate)、`agent-workbench-handoff.md`(:56,:106,:265,:295)、`agent-workbench-delivery-report.md`(:119)、`agent-workbench-gap-analysis.md`(:20,:28,:80,:137)、`current-implementation-status.md`(:14,:33,:45)、`xh-202621-acceptance-test-plan.md`(:5,:15,:34,:51)、`artifex-capability-evolution-roadmap.md`(:15,:52)、`frontend/README.md:226`、`frontend/ARCHITECTURE.md:214`、`benchmarks/agent/live/README.md`(:70-72,:94)；核查根 `README.md:15` 等处"新岗位发现"措辞指向

## 9. 验证

1. 后端：`ruff check src tests tools` + 全量 `pytest backend/tests`（等价 CI）
2. 迁移：本地 `alembic upgrade head` → `downgrade -1` → `upgrade head`；确认单头
3. 契约：`test_contracts.py` 与 `test_directed_job_generation_api.py` 的 openapi 校验绿
4. 前端：tsc/build + 相关 vitest 文件
5. 收尾 grep：全仓 `emerging_jobs.analyze|emerging_jobs.candidates|EmergingRoleService|emerging_role_|analyzeEmergingRoles` 仅剩归档文档/历史报告

## 执行顺序

迁移文件 → 后端 src 删除 → Agent 工具重写 → 契约 → 测试 → 脚本/数据集 → 前端 → 文档 → 全量验证（在同一 feature 分支分批提交，便于回溯）。
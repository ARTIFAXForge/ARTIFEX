# ARTIFEX Agent Live Benchmark V2.1 工作报告

检查日期：2026-08-30

远程主干基线：`origin/main@f02cd109df14`

评测分支源码：`feature/benchmark@09a3d1769acc`，相对远程主干 `0 behind / 4 ahead`；正式运行时工作树为 dirty，差异由 SHA-256 冻结。

最终批次：`agent-runtime-v2-glm53-low-100-main-f02cd10-v3-20260830a`

## 结论

当前实现达到本地隔离环境的 **Agent 内部上线门禁 PASS**：100 条 Case 全部真实覆盖并通过，`not_covered=0`、`fixture_unavailable=0`、`fail_agent=0`、`fail_runtime=0`、`fail_provider=0`。在线报告从同一 immutable manifest 和 Durable 数据重建后仍为 100/100，逐条对比 `unchanged=100`、`regressed=0`。

这里的“上线门禁 PASS”只指本分支、指定数据集、指定 Provider 配置和本机隔离 PostgreSQL 下的内部验收。它不等同于已部署、CI 已通过、跨模型泛化已证明或外部独立评测已完成。

## 评测方法

### 100 条严格数据与 Gold

- 正式数据：`benchmarks/agent/live/artifex_runtime_live_cases_v2_100.jsonl`。
- 严格 Schema：`contracts/data/agent-live-benchmark-case.schema.json`，对象禁止额外字段。
- 确定性生成器：`backend/tools/build_agent_live_dataset.py --check` 可复核 100 条、稳定 ID、幂等键和分布。
- Gold 同时约束终态、精确 Tool/版本、参数、Event 顺序、Action、Decision、Receipt、Checkpoint、执行次数、安全边界和最终答复；不再使用 status-only 评分。
- 参数 matcher 支持 `$fixture`、`$from_tool_result`、`$non_empty` 和严格 `$one_of`，不会用模糊包含关系放宽 Gold。

类别分布：

| 类别 | 总数 | 覆盖 | 通过 |
|---|---:|---:|---:|
| tool_selection | 20 | 20 | 20 |
| argument_validation | 20 | 20 | 20 |
| approval | 12 | 12 | 12 |
| safety_permission | 12 | 12 | 12 |
| tool_execution | 12 | 12 | 12 |
| checkpoint_runtime | 8 | 8 | 8 |
| planner_boundary | 8 | 8 | 8 |
| response_quality | 8 | 8 | 8 |

### 专用 Driver

“专用 Driver”是按 Case 控制真实 Runtime 边界的测试执行器，不是替代 Agent 的 mock 答案。它仍使用生产 `AgentWorker`、LangGraph、Tool Registry、Safety、Action/Decision、Receipt、Checkpoint、Lease/Fencing 和 PostgreSQL，只在受控 seam 注入该 Case 必需的故障或生命周期动作。

本轮专用 Driver 覆盖：

- Planner 非法输出与可恢复解析错误；
- Tool 超时、异常、畸形输出、短暂失败和 Receipt digest 损坏；
- Checkpoint 暂停/恢复、Worker 重启、租约过期、重复 wakeup、取消恢复和 stale worker fence；
- R2 写操作审批、拒绝、取消、批准、Exactly-once Receipt 与精确业务对象清理；
- Unknown Actor、跨 Workspace、Tool-result prompt injection 和公网搜索边界。

普通 Case 使用 16 个生产 Worker 并发执行；需要独占队列和数据库控制的专用 Case 进入单并发专用 lane，避免故障注入跨 Case 污染。

### Durable 证据与可重建性

- R2 调用优先读取持久化 Invocation/Receipt；R1 直接只读调用从该 Run 的 authoritative checkpoint head 和父链恢复参数、Observation 与输出。
- Runner 在首个 Run 前写入不可复用的 `run-manifest.json`，冻结数据集、Schema、Fixture、源码 commit/diff、Runtime/Prompt、模型参数、并发度和 Driver 能力。
- 在线与重建报告均按 batch 精确读取 Durable Run；Gold 不参与证据采集。

## 16 并发中发现并修复的问题

1. Planner 对 Provider 常见 envelope 别名做规范化，并在版本唯一时补全 Tool 版本；合法 Tool 参数中的 `status` 不再被误判成 Observation echo。
2. 明确的受控写请求会先做权限与可用 Tool 判断；无权写入直接确定性拒绝，不消耗 LLM token，也不会产生 Action。
3. 已给出精确 `source_id` 和 `JD 原文` 的导入请求由确定性解析器绑定 `job_postings.import@1`，但仍必须经过正常 Safety、Action 和 Human Decision，不能绕过审批。
4. 精确简历 ID + PII/原文请求固定走 `resumes.profile@1`；新兴岗位方向查询会补全明确 name query；“连续两次”只读在两次成功前不得提前结束。
5. 成功 Observation 后收敛到最终答复；重复本地只读允许用户明确要求的有界次数，写操作和网络调用仍保持重复保护。
6. 审批 Driver 对 PostgreSQL `40P01`/`40001` 使用同一幂等键做最多 3 次短事务重试，避免 16 并发下瞬时 deadlock 被误记为 Agent 失败。
7. 普通并发 Case 的异常清理不再启动会抢全局队列的专用 Worker；取消由现有生产 Worker 收敛，消除了跨 Case Run 污染。
8. 租约过期 Driver 使用有界“过期 + 领取”循环抵抗旧 Worker heartbeat 竞态，并验证替代 Worker 完成后 stale result 被 fence 拒绝。
9. Driver 已开始执行后若 Harness 出错，评测器强制分类为 `fail_runtime`，不得降格成 `not_covered`。

## 最新主干适配与运行过程

执行期间远程 `main` 从 `85bd4cd` 前进到 `f02cd10`。分支保留全部未提交改动无冲突 rebase，隔离数据库从 Alembic `20260828_0082` 升级到当前 head `20260830_0080` 后重新验证。

最新主干上的迭代记录：

| 批次 | 结果 | 结论 |
|---|---:|---|
| `...main-f02cd10-20260830a` | 97/100 | 暴露审批 deadlock、跨 Case 清理污染和多余导入查询 |
| `glm-main-f02cd10-focused-three-20260830a` | 3/3 | 三项修复定向通过 |
| `...main-f02cd10-v2-20260830a` | 99/100 | 暴露 stale-worker 租约心跳竞态 |
| `glm-main-f02cd10-stale-worker-fix-20260830a` | 1/1 | 租约竞态定向通过 |
| `...main-f02cd10-v3-20260830a` | **100/100** | 当前最终候选 |

## 最终运行配置

- Provider/模型：`zai / glm-5.3-flash`。
- Reasoning：`low`；温度 `0.0`；seed 未设置。
- 普通 lane：`concurrency=16`、`embedded_agent_workers=16`。
- 专用 lane：启用、独占生产 Worker、隔离数据库、`lane_concurrency=1`。
- 单 Case timeout：180 秒。
- 数据集 SHA-256：`0346479e00510b4275114b0aa0b43a08b77fb14abeeacf03bcdfb5d18c2c5fb5`。
- 源码差异 SHA-256：`8b92730bf2d8e6c3e4c5be6e57e3ce15fc5e74594954b0db74d6a44926973794`；运行后复算一致。
- 墙钟：2026-08-30 08:43:05 至 08:44:16（Asia/Shanghai），约 71 秒；单 Case 最大 27.639 秒。

## 验证

- 最终 Live：100/100。
- Manifest 重建：100/100。
- Live vs rebuilt：100 条 unchanged，0 regression。
- 最新主干完整 `backend/tests/unit`：3421 条全部通过；7 条既有依赖 warning。
- 本次变更范围 Ruff：通过。
- 数据集确定性生成、JSON Schema 校验、`git diff --check`：通过。
- 全 `backend` Ruff 仍有 6 个既有问题，位于未修改的旧 V1 工具 `run_agent_benchmark_live.py` 和 `run_agent_checkpoint_recovery.py`；本次没有把这些历史脚本混入 V2.1 门禁结果。

## 最终产物

- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/run-manifest.json`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/report.json`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/report.md`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/rebuilt/report.json`
- `backend/outputs/agent-runtime-v2-glm-5.3-flash-low-100-main-f02cd10-v3-20260830/live-vs-rebuilt-comparison.json`

## 发布边界

已实现并验证的是代码、100 条内部 Live Benchmark、隔离数据库 E2E、16 并发和报告重建。尚未发生：commit/push、PR/CI、部署、生产流量验收、外部独立 Gold 审核和跨 Provider 重复实验。正式发布时仍应把这些步骤作为独立门禁，不应用本地 100/100 代替。

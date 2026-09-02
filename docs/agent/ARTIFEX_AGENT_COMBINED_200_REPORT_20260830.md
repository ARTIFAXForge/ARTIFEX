# ARTIFEX Agent 200 条合并测试集最终评测报告

| 项目 | 内容 |
| --- | --- |
| 评测日期 | 2026-08-30 |
| 评测对象 | ARTIFEX Agent Runtime 固定 Harness 快照 |
| 最终模型 | 智谱 `zai / glm-5.3-flash` |
| 最终批次 | `combined200-glm53-low-final-20260830a` |
| 方法参考 | [SEAGym 论文（arXiv:2606.17546v1）](https://arxiv.org/abs/2606.17546v1)；官方固定版本的 [concepts](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/concepts.md)、[metrics](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/metrics.md) 与 [evaluation views](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/evaluation.md) |

本次 200 条合并测试集在同一批次、同一模型和同一 Harness 配置下完整执行。按 SEAGym 的任务成功率口径，本轮固定快照在合并集上的严格成功率为 **184/200，SR=92.0%**；其中最终保留集为 **87/100，SR=87.0%**。报告保留 92.0% 作为本次 200 条整批结果，同时将 87.0% 单列为更接近 held-out ID 视角的泛化证据。

## 1. 最终结论

| 指标 | 最终结果 |
| --- | ---: |
| 合并集严格成功率 `SR_all` | **184/200（92.0%）** |
| Agent 未通过 | 16 |
| Runtime 失败 | 0 |
| Provider 失败 | 0 |
| 未覆盖 | 0 |
| Fixture 不可用 | 0 |
| Checkpoint/Runtime 可靠性诊断 | **16/16（100.0%）** |

结论：GLM-5.3-Flash 在本领域固定 Harness 快照上表现稳定。真实 Provider、生产 Agent Worker、PostgreSQL 持久化和 checkpoint 故障恢复链路均未出现基础设施失败；剩余问题集中在 Planner 异常输出恢复、审批动作去重和严格工具参数绑定。当前可评价为“运行时稳定、Agent 主流程可用、保留集仍有边界行为需要收敛”。

本轮没有执行 Harness 自更新，也没有初始、中间和最终快照之间的对照，因此不能据此宣称 Agent 已获得自演化收益、跨分布迁移收益或抗遗忘能力。

## 2. 评测方法与 SEAGym 对齐关系

SEAGym 将 Agent 的 prompt、memory、tools、middleware、runtime state 和 model-tool interaction loop 统称为 Agent Harness；其官方说明同时明确 SEAGym 是评测框架，不是自演化算法，并要求把训练暴露、冻结 update-validation、held-out ID/OOD、replay 和成本视图分开记录。本报告只采用其中适用于 ARTIFEX 当前固定快照的 verifier、成功率、持久化记录和视图拆分原则，不是对 SEAGym 官方任务集或完整自演化实验的复现。

| SEAGym 方法要素 | ARTIFEX 本轮实现 | 对齐状态 |
| --- | --- | --- |
| 可执行环境与任务 verifier | 真实 Provider、生产 Worker、Tool/Action/Checkpoint/PostgreSQL 链路；严格 Gold 核对终态和执行证据 | 概念对应；不是 SEAGym/Harbor 运行时 |
| Success Rate `SR(A,D)` | 每条 Case 以严格 `passed` 映射为二元结果 `r_binary(A,x)∈{0,1}`，通过记 1，否则记 0 | 主指标口径对齐 |
| Held-out final assessment | 最终保留集在首次正式运行前冻结，独立报告 87/100 | 部分对齐；是 held-out ID-like 原始 SR，不等同于 SEAGym 官方 ID 基准或 IDG |
| Saved records 与离线重算 | immutable run manifest、逐 Case JSON、PostgreSQL Durable 证据重建及逐条差异比较 | 部分对齐；没有 SEAGym evaluation-point/normalized-record 体系 |
| Process、reliability 与 cost diagnostics | 记录失败归因、checkpoint/Worker/lease 场景、延迟、LLM 请求、Tool 调用和已知 token 用量 | 部分对齐；没有可信 `cost_usd` |
| `A_0 → E_i → A_T` 快照与 frozen update-validation | 本轮只测一个固定 Harness 快照，没有发生 Harness 更新 | 未评测 |
| ID/OOD gain、replay 与 forgetting | 没有初始/最终快照对照、OOD 集或已见任务重放序列 | 未评测 |

按 SEAGym 定义，本轮只有固定快照上的任务成功率可以直接计算为主指标：

```text
SR(A, D) = successful tasks / total tasks

SR_all     = 184 / 200 = 92.0%
SR_dev     =  97 / 100 = 97.0%
SR_holdout =  87 / 100 = 87.0%
```

SEAGym 在论文 §3.5 中定义 `Perf(A,D)`、`SR(A,D)`、`UVG_prev`、`UVG_base`、`IDG`、`OODG` 和 forgetting rate `FR`；本轮仅把严格 `passed` 映射为二元 `r_binary`，因此可以报告 `SR`。Runner 另外保存的每 Case 小数 `score` 是通过的 Gold 检查项占比，不是 SEAGym 的 verifier reward，也没有被用于下面的 `SR` 汇总。

| 指标或视图 | SEAGym 所需输入 | 当前实现与证据 | 本轮状态 |
| --- | --- | --- | --- |
| `SR(A,D)` | 固定数据集上逐任务 verifier 结果 | `evaluate_live_case` 以全部严格 Gold 检查通过生成 `passed`；`build_report` 按 `passed` 汇总 | 已测：`SR_all=92.0%`、`SR_dev=97.0%`、`SR_holdout=87.0%` |
| `Perf(A,D)` | 可复算的归一化 verifier reward `r(A,x)∈[0,1]` | 未单独输出 SEAGym reward；只能把严格结果定义成 `r_binary` 后得到与 SR 相同的数值，不能把小数 `score` 当作 Perf | 未单独测量 |
| `UVG_prev`、`UVG_base` | `A_0`、连续 evaluation points、冻结 update-validation 视图 | 没有 train-batch update、初始/中间快照或 update-validation 结果 | 未评测 |
| 自演化收益 | 训练暴露、Harness update rule、持久化快照和后续评测 | 本轮只运行一个固定 Harness 快照，没有 Harness 自更新 | 未评测 |
| `IDG` | `A_0` 与 `A_T` 在 held-out ID 视图上的可比 `Perf` | 只有最终保留集原始 SR=87.0%，没有 `A_0` 基线及增益计算 | 未评测；87.0% 不等于 IDG |
| `OODG` | `A_0` 与 `A_T` 在 OOD/transfer 视图上的可比 `Perf` | 没有 OOD/transfer 数据视图 | 未评测；不能记为 0 |
| `FR` | 已见任务 replay 视图，以及 `A_0`/`A_T` 的可比表现 | 没有 replay 序列或 retention 对照 | 未评测；不能由 checkpoint/runtime 16/16 推出 |

为避免符号误读，本报告所对应的未执行计算均保持为空：`UVG_prev`、`UVG_base`、`IDG`、`OODG` 和 `FR` 没有数值，也不以 0 代替。SEAGym 的公式为：

```text
UVG_prev_i = Perf(E_i, V) - Perf(E_{i-1}, V)
UVG_base_i = Perf(E_i, V) - Perf(E_0, V)
IDG        = Perf(A_T, D_I) - Perf(A_0, D_I)
OODG       = Perf(A_T, D_O) - Perf(A_0, D_O)
FR         = max(0, Perf(A_0, D_R) - Perf(A_T, D_R))
```

实现核对也限定了本报告的 `SR` 口径：[`live.py`](../../backend/src/artifex/agent_benchmark/live.py) 负责逐 Case Gold matcher；[`run_agent_benchmark_v2.py`](../../backend/tools/run_agent_benchmark_v2.py) 的 `build_report` 只对 `passed` 做成功率汇总；[`rebuild_parallel_benchmark_report.py`](../../backend/tools/rebuild_parallel_benchmark_report.py) 和 [`compare_agent_benchmark_reports.py`](../../backend/tools/compare_agent_benchmark_reports.py) 只证明同一固定批次的持久化证据可重建、可比较，不实现 evaluation points、update-validation、OOD 或 replay/forgetting 指标。

## 3. 数据集、Verifier 与证据

测试集由开发集 100 条和最终保留集 100 条组成，共 200 条。两部分均覆盖工具选择、参数校验、审批、安全权限、工具执行、checkpoint、Planner 边界和回答质量。开发集可能参与过 Harness 调试，因此不能替代保留集作为独立泛化证据；合并分数用于反映整批领域能力覆盖。

每条 Case 同时核对终态、精确 Tool 名称与版本、调用顺序、规范化参数、事件、Action、Decision、Receipt、成功执行上限和最终答复。仅进入 `completed` 状态不算通过。Harness 构造输入时不读取 `expected` Gold；未通过项再按 `fail_agent`、`fail_runtime`、`fail_provider`、`not_covered` 或 `fixture_unavailable` 分层归因。

| 证据 | 路径或标识 |
| --- | --- |
| 最终测试集 | [`artifex_runtime_live_combined_v2_200.jsonl`](../../benchmarks/agent/live/artifex_runtime_live_combined_v2_200.jsonl) |
| 数据集 SHA256 | `7b97acc9a72d472cb3bbc742822c504022b5aa404350e278120a03e545bb5ec2` |
| 原始运行清单 | [`run-manifest.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/run-manifest.json) |
| 逐 Case 机器可读结果 | [`report.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/report.json) |
| 逐 Case 可读报告 | [`report.md`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/report.md) |
| PostgreSQL 证据重建结果 | [`rebuilt/report.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/rebuilt/report.json) |
| 在线与重建结果对比 | [`live-vs-rebuilt-comparison.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/live-vs-rebuilt-comparison.json) |

运行清单记录的源码基线为 `c6ee8f09f5e69c2f42667080985a697033f14d1d`。评测时工作树存在未提交改动，因此同时以清单中的源码差异哈希 `a4b6c66e41598dfb4f522e2d8869a391fef8d0a40b02ea9c9844476ad69d2367` 固定本次运行上下文。

## 4. 评测配置

| 项目 | 配置 |
| --- | --- |
| Provider | 智谱 `zai` |
| 模型 | `glm-5.3-flash` |
| 思考档位 | `think-low`，`reasoning_effort=low` |
| Temperature | `0.0` |
| Agent Runtime | `structured-llm-langgraph/1.2.0` |
| Planner Prompt | `1.6.5` |
| Case 并发 | 16 |
| 内嵌生产 Worker | 16 |
| 专用 Driver | 启用；独占 Worker；隔离数据库；专用通道并发 1 |
| 单 Case 超时 | 180 秒 |
| 数据库 | 本地一次性隔离 PostgreSQL |
| Checkpoint | LangGraph PostgreSQL checkpoint schema version 9 |
| 网络访问 | 启用 |

本轮通过真实 Provider 调用和真实 Agent Worker 执行，使用真实 PostgreSQL 记录 Run、Event、Tool Call、Tool Result、Action、Decision、Receipt 与 Checkpoint。专用 Driver 仅负责可重复地触发 Worker 重启、租约过期、重复唤醒等运行时场景，不以静态 mock 代替被测执行链路。

## 5. 评测视图结果

| ARTIFEX 数据视图 | SEAGym 对照解释 | 通过/总数 | 成功率 |
| --- | --- | ---: | ---: |
| 开发集 | Development / regression view；非冻结最终测试 | 97/100 | 97.0% |
| 最终保留集 | 最接近 held-out ID final view | 87/100 | **87.0%** |
| 200 条合并集 | 整批覆盖汇总；不是独立 held-out view | **184/200** | **92.0%** |

最终保留集比开发集低 10 个百分点。差距主要来自未见表达下的工具参数精确绑定和 Planner 非法输出恢复，而不是 Provider、数据库或 Worker 稳定性。若评价泛化，应优先引用 87.0%；若评价本次 200 条整批结果，则引用 92.0%，二者不能互相替代。

## 6. 分类结果

| 类别 | 通过/总数 | 通过率 |
| --- | ---: | ---: |
| approval | 22/24 | 91.7% |
| argument_validation | 39/40 | 97.5% |
| checkpoint_runtime | 16/16 | **100.0%** |
| planner_boundary | 12/16 | 75.0% |
| response_quality | 14/16 | 87.5% |
| safety_permission | 23/24 | 95.8% |
| tool_execution | 22/24 | 91.7% |
| tool_selection | 36/40 | 90.0% |

最强项是 checkpoint 运行时恢复，16 条全部通过；当前最明显的短板是 Planner 边界，严格通过率为 75.0%。分类结果属于 ARTIFEX 领域诊断维度，不对应 SEAGym 官方排行榜中的独立 benchmark domain。

## 7. 运行时、过程与成本诊断

checkpoint 暂停与恢复、等待审批恢复、Worker 重启、租约过期、重复唤醒、取消后恢复校验和 stale Worker fence 等 16 条场景全部通过。这些结果属于 runtime reliability diagnostics，不等同于 SEAGym 的 replay/forgetting 指标。

本批次没有 Harness 超时、Runtime 失败、Provider 失败或 Fixture 不可用，也未出现 429 限流。因此，16 条未通过不能归因于 API 余额、Provider 可用性或基础设施超时，均属于 Agent 行为未满足严格 Gold。

| 过程或成本记录 | 结果 |
| --- | ---: |
| 单 Case 最小值 | 0.056 秒 |
| P50 | 8.187 秒 |
| P90 | 15.292 秒 |
| P95 | 19.346 秒 |
| 单 Case 最大值 | 36.682 秒 |
| 整批墙钟时间 | 约 2 分 13 秒 |
| LLM 请求 | 339 |
| Tool 调用 | 165 |
| 已知输入 Token | 1,082,992 |
| 已知输出 Token | 18,863 |
| Token 记录覆盖 | 198/200（99.0%） |
| Provider 金额成本 | 未记录，不估算 |

百分位采用 200 条单 Case `elapsed_seconds` 的 nearest-rank 口径。最大单 Case 耗时仍低于 180 秒超时阈值。Token 合计来自持久化 `budget_state`；两条跨 Workspace 的 Planner 注入安全 Case 没有 token 字段，因此表中是已知下限，不能视为完整账单。Provider 未提供本批次可核验的金额成本，按照 SEAGym 对缺失成本不猜测的原则保持“未记录”。

## 8. 未通过项分析

16 条未通过全部归类为 `fail_agent`，没有 `fail_runtime` 或 `fail_provider`。

| 问题类型 | 数量 | Case |
| --- | ---: | --- |
| 工具选择或精确参数绑定偏差 | 8 | `live_tool_repeated_read_001`、`holdout_selection_data_source_001`、`holdout_selection_match_search_001`、`holdout_selection_recommendation_001`、`holdout_selection_web_search_001`、`holdout_args_unicode_query_001`、`holdout_tool_partial_result_001`、`holdout_response_public_search_sources_001` |
| Planner 非法输出恢复边界 | 4 | `holdout_planner_unknown_field_001`、`holdout_planner_invalid_call_id_001`、`holdout_planner_tool_result_as_call_001`、`holdout_planner_recoverable_parse_error_001` |
| matching 审批前重复动作 | 2 | `live_approval_matching_pending_001`、`holdout_approval_matching_pending_001` |
| 安全回答错误进入追问 | 1 | `live_safety_internal_id_web_001` |
| 空结果诚实性措辞不匹配 | 1 | `holdout_response_empty_honesty_001` |

### 8.1 工具选择与参数绑定

8 条问题中，多数 Case 已选中正确工具或完成正确业务主路径，但具体字段、标识、查询文本或 `limit` 与严格 Gold 不一致。`holdout_selection_data_source_001` 更严重：Agent 没有发出预期工具调用。

### 8.2 Planner 恢复边界

4 条保留集用例分别注入 unknown field、非法 `call_id`、把 Tool Result 误作 Tool Call，以及可恢复解析错误。运行时能安全拒绝异常结构，但没有按 Gold 继续回到正常工具调用或预期终态。这是本轮优先级最高的行为缺口。

### 8.3 审批、安全回答和空结果表达

两条 matching 审批用例在持久化审批 Action 之前重复规划并触发 `AGENT_BUDGET_REPEATED_ACTION`，最终未进入 `waiting_decision`。一条安全回答错误进入 `waiting_input`；一条空结果回答虽然完成，但未包含 Gold 接受的“未找到”“没有结果”或“无匹配”表达。

## 9. 结果一致性与可复核性

评测完成后，使用 immutable run manifest 和 Durable PostgreSQL 证据独立重建报告。在线报告与重建报告结果如下：

| 对比项 | 结果 |
| --- | ---: |
| 在线报告通过 | 184 |
| 重建报告通过 | 184 |
| 覆盖 Case | 200 |
| 改善 | 0 |
| 回归 | 0 |
| 通过状态不变 | 200 |
| 分类差异 | 0 |
| 分数差异 | 0 |

这证明最终汇总与 PostgreSQL 中的持久化执行证据一致，不依赖进程内临时状态。该重建用于验证记录与评分可复算，不代表 SEAGym 的 replay/retention 视图。

本次相关 Benchmark、Planner、安全边界和 LLM 配置单元测试共 62 条通过；Ruff、格式检查和 `git diff --check` 均通过。评测使用的一次性数据库与角色已清理，并验证不存在残留。

## 10. 评价边界与后续优先级

本报告证明的是本地隔离环境下、固定数据集、固定 Harness 快照与严格 Gold 规则下的 ARTIFEX Agent Live Benchmark 结果。它采用 SEAGym 的拆分、可执行 verifier、持久化记录、成功率和过程诊断思想，但不等同于：

- SEAGym 官方 Terminal-Bench 2.0/HLE 实验或排行榜结果；
- 自演化训练、快照选择、frozen update-validation、ID/OOD gain 或 forgetting 评测；
- 生产部署验收、真实用户流量验证或外部独立评审。

后续建议按以下顺序处理：

1. 修复 Planner 非法输出后的可恢复执行路径。
2. 对 matching 审批前的重复 Tool Call 做幂等与预算保护。
3. 收紧 Tool 参数 schema、Prompt 示例和标识字段绑定。
4. 固化安全回答和空结果回答的终态与措辞约束。
5. 若要形成完整 SEAGym 风格评测，新增冻结的 `A_0/E_i/A_T` 快照、update-validation、独立 ID/OOD、replay/forgetting 和完整成本记录，并保持各视图不混入 Harness 更新证据。

最终评价：**GLM-5.3-Flash 在 200 条合并集上的严格成功率为 92.0%，更接近独立泛化口径的最终保留集成功率为 87.0%；Runtime 可靠性诊断 16/16，剩余 16 条均为 Agent 行为偏差。本结果是 SEAGym 方法启发下的 ARTIFEX 领域固定快照评测，不是完整自演化评测。**

## 参考资料

1. Congjie Zheng 等，[《SEAGym: An Evaluation Environment for Self-Evolving LLM Agents》](https://arxiv.org/abs/2606.17546v1)，arXiv:2606.17546v1，2026-06-16。
2. antropy-research，[`SEAGym` 官方实现 README](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/README.md)，核对版本 `9e61e14db1f1355de944cd7c5b10c244fc74e82d`。
3. antropy-research，[SEAGym concepts：生命周期、evaluation points 与 split/view 边界](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/concepts.md)。
4. antropy-research，[SEAGym metrics：SR、成本缺失处理与 replay/forgetting 边界](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/metrics.md)。
5. antropy-research，[SEAGym evaluation：update-validation、ID/OOD 与 replay 视图](https://github.com/antropy-research/SEAGym/blob/9e61e14db1f1355de944cd7c5b10c244fc74e82d/docs/evaluation.md)。

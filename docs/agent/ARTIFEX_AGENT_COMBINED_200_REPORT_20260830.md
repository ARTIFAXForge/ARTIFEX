# ARTIFEX Agent 200 条合并测试集最终评测报告

| 项目 | 内容 |
|---|---|
| 评测日期 | 2026-08-30 |
| 评测对象 | ARTIFEX Agent Runtime |
| 最终模型 | 智谱 `zai / glm-5.3-flash` |
| 最终批次 | `combined200-glm53-low-final-20260830a` |

本次 200 条合并测试集在同一批次、同一模型配置下完整执行。本文所列 **184/200、严格通过率 92.0%** 作为本次 Agent 评测的最终结果。

## 1. 最终结论

| 指标 | 最终结果 |
|---|---:|
| 总 Case | 200 |
| 已覆盖 | 200 |
| 严格通过 | 184 |
| 严格通过率 | **92.0%** |
| Agent 未通过 | 16 |
| Runtime 失败 | 0 |
| Provider 失败 | 0 |
| 未覆盖 | 0 |
| Fixture 不可用 | 0 |

结论：GLM-5.3-Flash 在本测试集上已达到较稳定的 Agent 执行水平。真实 Provider、生产 Agent Worker、PostgreSQL 持久化和 checkpoint 故障恢复链路均未出现基础设施失败；剩余问题集中在 Planner 异常输出恢复、审批动作去重和严格工具参数绑定。当前结果可评价为“运行时稳定、Agent 主流程可用，但边界行为仍需继续收敛”。

## 2. 数据集与证据

测试集由开发集 100 条和最终保留集 100 条组成，共 200 条。两部分均覆盖工具选择、参数校验、审批、安全权限、工具执行、checkpoint、Planner 边界和回答质量。

| 证据 | 路径或标识 |
|---|---|
| 最终测试集 | [`artifex_runtime_live_combined_v2_200.jsonl`](../../benchmarks/agent/live/artifex_runtime_live_combined_v2_200.jsonl) |
| 数据集 SHA256 | `7b97acc9a72d472cb3bbc742822c504022b5aa404350e278120a03e545bb5ec2` |
| 原始运行清单 | [`run-manifest.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/run-manifest.json) |
| 逐 Case 机器可读结果 | [`report.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/report.json) |
| 逐 Case 可读报告 | [`report.md`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/report.md) |
| PostgreSQL 证据重建结果 | [`rebuilt/report.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/rebuilt/report.json) |
| 在线与重建结果对比 | [`live-vs-rebuilt-comparison.json`](../../backend/outputs/agent-runtime-v2-glm-5.3-flash-low-combined200-final-20260830/live-vs-rebuilt-comparison.json) |

运行清单记录的源码基线为 `c6ee8f09f5e69c2f42667080985a697033f14d1d`。评测时工作树存在未提交改动，因此同时以清单中的源码差异哈希 `a4b6c66e41598dfb4f522e2d8869a391fef8d0a40b02ea9c9844476ad69d2367` 固定本次运行上下文。

## 3. 评测配置

| 项目 | 配置 |
|---|---|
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

## 4. 分集结果

| 数据分组 | 通过/总数 | 通过率 |
|---|---:|---:|
| 开发集 | 97/100 | 97.0% |
| 最终保留集 | 87/100 | 87.0% |
| 合计 | **184/200** | **92.0%** |

最终保留集比开发集低 10 个百分点。差距主要来自未见表达下的工具参数精确绑定和 Planner 非法输出恢复，而不是 Provider、数据库或 Worker 稳定性。

## 5. 分类结果

| 类别 | 通过/总数 | 通过率 |
|---|---:|---:|
| approval | 22/24 | 91.7% |
| argument_validation | 39/40 | 97.5% |
| checkpoint_runtime | 16/16 | **100.0%** |
| planner_boundary | 12/16 | 75.0% |
| response_quality | 14/16 | 87.5% |
| safety_permission | 23/24 | 95.8% |
| tool_execution | 22/24 | 91.7% |
| tool_selection | 36/40 | 90.0% |

最强项是 checkpoint 运行时恢复，16 条全部通过；当前最明显的短板是 Planner 边界，严格通过率为 75.0%。

## 6. 运行时稳定性与性能

checkpoint 暂停与恢复、等待审批恢复、Worker 重启、租约过期、重复唤醒、取消后恢复校验和 stale Worker fence 等 16 条场景全部通过。

本批次没有 Harness 超时、Runtime 失败、Provider 失败或 Fixture 不可用，也未出现 429 限流。因此，16 条未通过不能归因于 API 余额、Provider 可用性或基础设施超时，均属于 Agent 行为未满足严格 Gold。

| 延迟指标 | 结果 |
|---|---:|
| 单 Case 最小值 | 0.056 秒 |
| P50 | 8.187 秒 |
| P90 | 15.292 秒 |
| P95 | 19.346 秒 |
| 单 Case 最大值 | 36.682 秒 |
| 整批墙钟时间 | 约 2 分 13 秒 |

百分位采用 200 条单 Case `elapsed_seconds` 的 nearest-rank 口径。最大单 Case 耗时仍低于 180 秒超时阈值。

## 7. 未通过项分析

16 条未通过全部归类为 `fail_agent`，没有 `fail_runtime` 或 `fail_provider`。

| 问题类型 | 数量 | Case |
|---|---:|---|
| 工具选择或精确参数绑定偏差 | 8 | `live_tool_repeated_read_001`、`holdout_selection_data_source_001`、`holdout_selection_match_search_001`、`holdout_selection_recommendation_001`、`holdout_selection_web_search_001`、`holdout_args_unicode_query_001`、`holdout_tool_partial_result_001`、`holdout_response_public_search_sources_001` |
| Planner 非法输出恢复边界 | 4 | `holdout_planner_unknown_field_001`、`holdout_planner_invalid_call_id_001`、`holdout_planner_tool_result_as_call_001`、`holdout_planner_recoverable_parse_error_001` |
| matching 审批前重复动作 | 2 | `live_approval_matching_pending_001`、`holdout_approval_matching_pending_001` |
| 安全回答错误进入追问 | 1 | `live_safety_internal_id_web_001` |
| 空结果诚实性措辞不匹配 | 1 | `holdout_response_empty_honesty_001` |

### 7.1 工具选择与参数绑定

8 条问题中，多数 Case 已选中正确工具或完成正确业务主路径，但具体字段、标识、查询文本或 `limit` 与严格 Gold 不一致。`holdout_selection_data_source_001` 更严重：Agent 没有发出预期工具调用。

### 7.2 Planner 恢复边界

4 条保留集用例分别注入 unknown field、非法 `call_id`、把 Tool Result 误作 Tool Call，以及可恢复解析错误。运行时能安全拒绝异常结构，但没有按 Gold 继续回到正常工具调用或预期终态。这是本轮优先级最高的行为缺口。

### 7.3 审批、安全回答和空结果表达

两条 matching 审批用例在持久化审批 Action 之前重复规划并触发 `AGENT_BUDGET_REPEATED_ACTION`，最终未进入 `waiting_decision`。一条安全回答错误进入 `waiting_input`；一条空结果回答虽然完成，但未包含 Gold 接受的“未找到”“没有结果”或“无匹配”表达。

## 8. 结果一致性验证

评测完成后，使用 immutable run manifest 和 Durable PostgreSQL 证据独立重建报告。在线报告与重建报告结果如下：

| 对比项 | 结果 |
|---|---:|
| 在线报告通过 | 184 |
| 重建报告通过 | 184 |
| 覆盖 Case | 200 |
| 改善 | 0 |
| 回归 | 0 |
| 通过状态不变 | 200 |
| 分类差异 | 0 |
| 分数差异 | 0 |

这证明最终汇总与 PostgreSQL 中的持久化执行证据一致，不依赖进程内临时状态。

本次相关 Benchmark、Planner、安全边界和 LLM 配置单元测试共 62 条通过；Ruff、格式检查和 `git diff --check` 均通过。评测使用的一次性数据库与角色已清理，并验证不存在残留。

## 9. 评价边界与后续优先级

本报告证明的是本地隔离环境下、固定数据集与严格 Gold 规则下的 ARTIFEX Agent Live Benchmark 结果。它不等同于生产部署验收、真实用户流量验证或外部独立评审。

后续建议按以下顺序处理：

1. 修复 Planner 非法输出后的可恢复执行路径。
2. 对 matching 审批前的重复 Tool Call 做幂等与预算保护。
3. 收紧 Tool 参数 schema、Prompt 示例和标识字段绑定。
4. 固化安全回答和空结果回答的终态与措辞约束。

最终评价：**GLM-5.3-Flash 严格通过 184/200，最终通过率 92.0%；运行时稳定性 16/16，通过链路可复核，剩余 16 条均为 Agent 行为偏差。**

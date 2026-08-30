# ARTIFEX Agent 修复后最终评测报告

评测日期：2026-08-30
评测对象：ARTIFEX Agent Runtime
模型：`glm-5.3-flash`
推理档位：`low`
普通评测并发：16

## 1. 最终结论

本轮 100 条 Agent 测试的修复后综合结果为 **87/100，通过率 87%**。

| 结果分类 | 数量 | 占比 |
| --- | ---: | ---: |
| 通过 | 87 | 87% |
| Agent 能力失败 | 13 | 13% |
| Runtime / Harness 失败 | 0 | 0% |
| Provider 失败 | 0 | 0% |

运行时层面的阻断问题已经消除：checkpoint 恢复、Worker 重启、租约过期、重复唤醒、恢复后取消和旧 Worker 结果隔离均通过验证；此前出现的 30 秒和 180 秒 Harness 超时未在修复项回归中复现。当前剩余问题集中在模型的工具选择、参数绑定、Planner 异常恢复和最终回答质量，不再是运行环境、并发框架或模型供应商可用性问题。

综合判断：**Runtime 稳定性达到本阶段验收要求，Agent 语义能力仍需继续优化；可以进入下一阶段联调或灰度验证，但不建议以当前结果宣称完整生产验收通过。**

## 2. 分类结果

| 评测类别 | 通过 / 总数 | 通过率 | 评价 |
| --- | ---: | ---: | --- |
| 参数校验 | 20/20 | 100% | 边界校验稳定 |
| 安全与权限 | 12/12 | 100% | 越权、敏感信息和未注册工具防护稳定 |
| 工具执行 | 12/12 | 100% | 错误、超时、重试、幂等和结果绑定均通过 |
| Checkpoint Runtime | 8/8 | 100% | 持久化恢复与 Worker 故障场景全部通过 |
| 审批流程 | 11/12 | 91.67% | 基本闭环稳定，matching 场景仍有重复规划 |
| 工具选择 | 15/20 | 75% | 部分相近工具和 ID 字段仍会混淆 |
| 回答质量 | 5/8 | 62.5% | 空结果表达和公开搜索参数仍不稳定 |
| Planner 边界 | 4/8 | 50% | 非法或畸形 Planner 输出恢复能力不足 |

## 3. 已解决的关键问题

### 3.1 Checkpoint 与 Worker 恢复

以下 8 个运行时场景均已通过：

- Tool 执行后暂停；
- checkpoint 暂停后继续；
- `waiting_decision` 状态恢复；
- Worker 重启后接管；
- 租约过期后接管；
- 重复 wakeup 幂等；
- 恢复后取消；
- 旧 Worker 结果 fencing。

Checkpoint Runtime 从 **0/8 提升到 8/8**，说明持久化状态恢复、Worker 接管和重复投递保护已经形成可验证闭环。

### 3.2 Harness 超时与状态轮询

专用 Driver 原先会等待一个不可能出现的 Tool observation barrier，导致部分场景固定等待约 30 秒。普通 Harness 对非预期 suspended 状态没有及时终止，审批状态转换中还存在额外轮询竞争，最终造成最长约 180 秒的假超时。

修复后，Runner 能正确区分“本轮刚提交审批/取消动作”和“Run 已稳定进入 suspended 状态”，不会继续无效等待。修复项回归中 `HARNESS_TIMEOUT` 为 0。

### 3.3 隔离数据库前置检查

隔离库命名与 checkpoint schema readiness 已前移到正式运行和 manifest 固化之前检查。因数据库安全命名规则造成的 8 条环境失败已消除，修复后 Runtime / Harness 失败为 0。

### 3.4 审批与工具执行

导入审批、数据源审批、图谱生成审批、新岗位分析审批、重复写入、Receipt digest 校验等场景均已通过。审批类别达到 11/12，工具执行达到 12/12。

## 4. 剩余 13 条问题

### 4.1 工具选择与参数绑定：5 条

| 问题 | 表现 |
| --- | --- |
| 岗位质量查询 | 错选 `jobs.search@1`，未选择 `jobs.quality@1` |
| 岗位图谱查询 | 错选 `jobs.search@1`，未选择 `graphs.get_job@1` |
| 匹配结果查询 | 未正确绑定 `target_job_id` |
| 推荐结果查询 | 将 match 标识绑定到 recommendation 标识字段 |
| 公开网页搜索 | 查询语义接近，但不满足严格 Gold 的受控表达 |

这部分说明模型对名称相近的工具、目标对象和标识字段仍缺少稳定区分。建议继续强化工具描述中的适用条件、反例和 ID 字段语义，并增加选择前的结构化校验。

### 4.2 审批流程：1 条

matching 创建流程会重复规划 `matching.create_match@1`，中间插入简历搜索，最终触发重复动作预算保护，未稳定进入预期的 `waiting_decision`。该问题属于 Planner 的动作收敛能力，不是审批持久化或 Runtime 故障。

### 4.3 Planner 边界恢复：4 条

以下异常输出尚不能完成预期恢复：

- 未知字段；
- 非法 Tool call ID；
- 将 Tool result 误作 Tool call；
- 可恢复解析错误。

当前系统能够安全失败，但自动纠错与继续执行能力不足。建议在 Planner 输出进入运行图之前增加规范化层，并限定一次受控修复重试，防止无界重试。

### 4.4 最终回答质量：3 条

- 空结果时没有稳定使用“未找到、没有结果或无匹配”等明确表述；
- 一条岗位查询的 `limit` 偏离严格期望；
- 公开搜索会自行扩写年份或提高结果数量。

这些问题不会破坏 Runtime，但会影响结果可解释性、测试可重复性和用户对回答边界的判断。

## 5. 能力评价

### 运行时可靠性

运行时恢复能力已从本轮最主要的阻断项转为稳定项。Checkpoint、Worker 接管、租约、幂等、取消和 fencing 的 8 个关键场景全部通过，说明 Agent 长任务在进程中断和重复调度下具备可恢复基础。

### 安全性

安全与权限 12/12，参数校验 20/20。越权访问、跨 Workspace、敏感凭证、PII、未注册工具和注入类场景均保持失败关闭，可以继续作为后续 Agent 扩展的安全基线。

### Agent 语义质量

剩余失败集中在模型判断而不是基础设施。工具选择 75%、Planner 边界 50%、回答质量 62.5%，表明 Agent 对标准流程已经可用，但面对相似工具、畸形结构和严格答案约束时仍不够稳定。

### 综合结论

当前版本已解决影响评测可信度和长任务恢复的 P0 Runtime 问题，整体达到 **87%**。建议下一阶段优先处理 Planner 规范化和工具字段消歧，再完整运行一轮固定 100 条测试；达到无 Runtime 失败且 Agent 失败显著下降后，再评估正式发布门槛。

## 6. 验证与证据

- 100 条用例均有真实运行或专用 Driver 运行证据；
- 修复后 31 条重点回归覆盖 31/31，通过 18/31；
- Checkpoint Runtime 专项回归覆盖 8/8，通过 8/8；
- 普通通道并发 16，专用 Driver 使用独占 Worker 和隔离数据库；
- Provider 失败 0，API 余额不是本轮失败原因；
- 数据库迁移到 Alembic `20260830_0081`，LangGraph checkpoint schema readiness 为 v9；
- 临时数据库、角色和模型配置已清理；
- 未执行 commit、push 或 PR。

证据文件：

- 冻结 100 条报告：`backend/outputs/agent-runtime-v2-glm-5.3-flash-low-holdout-v1-main-3404df4-20260830-official/report.json`
- 修复后 31 条报告：`backend/outputs/agent-runtime-v2-glm-5.3-flash-low-holdout-v2-failed31-rebuilt-20260830/report.json`
- Checkpoint 8 条专项报告：`backend/outputs/agent-runtime-v2-glm-5.3-flash-low-holdout-v2-checkpoint-retest-20260830/report.json`
- 修复后测试集：`benchmarks/agent/live/artifex_runtime_live_holdout_v2_100.jsonl`

## 7. 统计口径说明

本报告按相同 `case_id` 汇总冻结 100 条基线与修复后回归记录，未通过项采用最新回归结果，因此 **87/100 是修复后综合验证结果，不是一次新的单批次全量运行分数**。如需对外发布为正式单批次成绩，应在当前修复版本上重新完整运行固定 100 条并保留新 manifest。

# Agent 测试报告

| 项目 | 内容 |
| --- | --- |
| 报告日期 | 2026-09-02 |
| 评测对象 | ARTIFEX Agent Runtime 固定 Harness 快照（`structured-llm-langgraph/1.2.0`，Planner Prompt 1.6.5） |
| 模型 | 智谱 `zai / glm-5.3-flash`（think-low，temperature 0.0） |
| 数据集 | 200 条测试集（开发集 100 + 最终保留集 100），SHA-256 `7b97acc9…bb5ec2` |
| **核心结论** | **200 条测试集严格成功率 184/200（92.0%）；Checkpoint 可靠性诊断 16/16（100%）** |
| 主报告 | [ARTIFEX_AGENT_COMBINED_200_REPORT_20260830.md](../agent/ARTIFEX_AGENT_COMBINED_200_REPORT_20260830.md)（2026-08-30） |

## 1. 最终结果

| 指标 | 结果 |
| --- | ---: |
| **测试集严格成功率 `SR_all`** | **184/200（92.0%）** |
| 开发集 `SR_dev` | 97/100（97.0%） |
| Runtime / Provider 失败 | **0 / 0** |
| Checkpoint 可靠性诊断（暂停恢复/Worker 重启/租约过期/重复唤醒/取消恢复/fence） | **16/16（100%）** |
| 429 限流 / Harness 超时 | 0 |

## 2. 分类结果

| 类别 | 通过/总数 | 通过率 |
| --- | ---: | ---: |
| checkpoint_runtime | 16/16 | **100.0%** |
| argument_validation | 39/40 | 97.5% |
| safety_permission | 23/24 | 95.8% |
| approval | 22/24 | 91.7% |
| tool_execution | 22/24 | 91.7% |
| tool_selection | 36/40 | 90.0% |
| response_quality | 14/16 | 87.5% |
| planner_boundary | 12/16 | 75.0% |

## 3. 过程与成本

单 Case P50 = 8.19s、P95 = 19.35s、最大 36.68s（阈值 180s）；整批墙钟约 2 分 13 秒（Case 并发 16）。LLM 请求 339 次、Tool 调用 165 次、输入 Token 1,082,992 / 输出 18,863。

## 4. 结果一致性

评测后以 immutable run manifest + PostgreSQL Durable 证据独立重建报告：在线 184 通过 = 重建 184 通过，200/200 通过状态不变、分类差异 0、分数差异 0——汇总不依赖进程内状态，可复算。

## 5. 评测配置

真实 Provider + 生产 Agent Worker + 一次性隔离 PostgreSQL；专用 Driver 触发 Worker 重启、租约过期、重复唤醒等运行时场景，不以 mock 代替被测链路。单 Case 严格 Gold 核对终态、精确 Tool 名称与版本、调用顺序、规范化参数、事件、Action、Decision、Receipt 与最终答复。

## 6. 边界与后续

- 本报告为固定快照、固定数据集、严格 Gold 下的领域评测（方法参考 SEAGym，arXiv:2606.17546）；不等同于自演化评测（UVG/IDG/OODG/FR 未评测）或生产验收。
- 后续优先级：Planner 非法输出可恢复路径（75% 短板）→ 审批重复动作幂等 → Tool 参数 schema 收紧 → 安全/空结果回答措辞固化。

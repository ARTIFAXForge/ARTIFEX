# ARTIFEX Agent Benchmark V1：第二阶段工作报告

## 1. 交付结论

第二阶段已完成。基准入口绑定 ARTIFEX 当前生产实现的 Worker、Run Lease、Checkpoint、取消/栅栏和 Action 完整性测试，没有新增第二套 Agent Runtime、Worker、Registry 或 Checkpoint 存储。

最终结果：6/6 场景通过，`task_success_rate=1.0000`。

## 2. 覆盖范围

| 场景 | 生产边界 | 结果 |
|---|---|---:|
| `phase2_worker_restart` | Recovery sweep 在图执行前提交 Run Lease claim | PASS |
| `phase2_checkpoint_recovery` | 使用精确 authoritative checkpoint 恢复 | PASS |
| `phase2_lease_expired` | 心跳失效触发取消并释放精确租约 | PASS |
| `phase2_cancelled_run` | 图执行期间取消竞态最终落为 cancelled | PASS |
| `phase2_duplicate_event` | 过期/重复 wakeup 不阻塞队列 | PASS |
| `phase2_duplicate_action` | Action 重放前重新计算并校验完整绑定 | PASS |

每个场景由 `Phase2PytestAdapter` 调用一个现有 ARTIFEX 生产边界测试，并将 node id、pytest exit code、耗时和结果写入标准 benchmark artifacts。适配器只负责编排和采集，不承载业务状态机。

## 3. 新增文件

- `backend/src/artifex/agent_benchmark/phase2.py`
- `backend/tools/run_agent_benchmark_phase2.py`
- `backend/tests/unit/test_agent_benchmark_phase2.py`
- `docs/evaluation/agent-benchmark-v1-phase2-work-report.md`

## 4. 运行命令与实际结果

在 `D:\827\ARTIFEX\backend` 执行：

```powershell
$env:UV_CACHE_DIR='D:\827\ARTIFEX\.uv-cache'
uv run python tools/run_agent_benchmark_phase2.py --output ../outputs/agent-runtime-phase2
```

实际输出：

```text
output_dir=D:\827\ARTIFEX\outputs\agent-runtime-phase2
passed=6/6
task_success_rate=1.0000
```

产物位于 `outputs/agent-runtime-phase2/`，包括 `report.md`、`task_results.jsonl`、`metrics.json` 和 `config.json`。

## 5. 验证与边界

已通过 Ruff、`git diff --check` 和第二阶段 CLI 回归。没有执行会改变共享远程数据库状态的操作；`.env` 未被改写，密钥未读取或输出。

本报告是生产代码边界的确定性 E2E 回归报告，不声称已经在远程 PostgreSQL/Neo4j/Qdrant 上完成新的写入型长链路运行。若后续进行共享环境数据库协调压测，需要先确认隔离数据库、迁移状态、测试 Run/Workspace 范围和清理策略。

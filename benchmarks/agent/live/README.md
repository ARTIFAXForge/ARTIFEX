# ARTIFEX Agent Runtime Live Benchmark V2.1

本目录保存当前 Agent Runtime 的 Development 与 Final Holdout 两套严格 Live Case，
每套各 100 条，并提供二者的确定性 200 条合并集。旧 50 条数据和 status-only 报告
只作历史调试记录，不能作为当前验收结果。

## 数据与判定边界

- `artifex_runtime_live_cases_v2_100.jsonl`：100 条唯一 Case 与幂等键。
- `artifex_runtime_live_holdout_v1_100.jsonl`：100 条新增 Final Holdout Case；
  Case ID、幂等键和用户消息均与 Development 集不重复。
- `artifex_runtime_live_holdout_v2_100.jsonl`：保留 Holdout Case ID 与 Gold 的修复后
  回归版本。
- `artifex_runtime_live_combined_v2_200.jsonl`：按 Development 100 条、修复后 Holdout
  100 条的固定顺序合并；生成器拒绝 Case ID、幂等键和跨来源用户消息冲突。
- `../../../contracts/data/agent-live-benchmark-case.schema.json`：Draft 2020-12
  严格 Schema；契约对象禁止额外字段。
- `benchmark_harness_contract.json`：Gold 隔离、resolver、Driver capability 和
  报告身份边界。
- `backend/tools/build_agent_live_dataset.py`：两套数据的确定性生成器，`--check`
  会拒绝数据漂移。

Final Holdout 保持相同的八类分布用于直接比较。普通真实 LLM Case 使用新业务表达、
参数与对象；专用 Driver Case 使用独立 Case ID 并显式绑定原稳定场景，只复核相同
Runtime 安全不变量。Holdout 在首次正式 Run 前记录数据与源码哈希；评分后不得针对
该集合修改 Agent、Gold 或 matcher，否则本次结果不再属于 Final Holdout。

类别分布：Tool 选择 20、参数校验 20、审批 12、安全权限 12、Tool 执行 12、
Checkpoint/Runtime 8、Planner 边界 8、响应质量 8。

每条 Case 会同时核对终态、精确 Tool 版本与顺序、规范化参数、事件、Action、
Decision、Receipt、成功执行上限和最终答复。`completed` 本身不算通过。
Harness 构造消息时只能读取 `user_message` 和 `input_fixtures`，不能读取 `expected`。

Matcher 表达式包括：

- `$fixture`：绑定已验证的输入 Fixture；
- `$from_tool_result`：只能绑定此前指定 Tool 的真实输出标量；
- `$one_of`：只接受显式列出的等价 Gold 值，不等于模糊匹配；
- `$non_empty`：要求实际值非空。

`available_tools` 是 Actor 在当前权限、Supervision 和风险边界下、任务路由前的真实
完整目录，不是为单题裁剪的答案集。

## 普通 Runner 与专用 Driver

普通 Runner 只声明 `runtime.live`、`approval.control`、`run.cancel`。专用 Driver
用于稳定触发生产路径本身很难自然复现的边界：Tool 故障、Planner 非法输出、
Checkpoint 暂停/恢复、Worker 重启、Lease 过期、重复唤醒，以及隔离数据库中的
写入、审批和清理。

专用 Driver 不绕过产品 Runtime：Planner 注入仍经过 `StructuredAgentTurnPlanner`，
Tool 故障仍经过 `ToolCallPipeline`，生命周期场景仍由真实 `AgentWorker`、Lease、
Checkpoint 和 Action/Receipt 链执行。它只在同时提供以下显式开关时可用：

- `--enable-specialized-drivers`
- `--exclusive-agent-worker`
- `--isolated-database`

普通 Case 可由 16 个嵌入 Worker 并行执行；要求独占队列的专用 Driver 固定串行，
避免故障注入和 Worker 生命周期控制互相污染。在专用 Driver 和 Fixture 齐备时，
100 条 Case 均可真实覆盖；缺少 capability 必须记为 `not_covered`。

## 运行与定向复跑

以下命令只应指向已确认的隔离 PostgreSQL，LLM 凭据通过本地配置注入，禁止写入仓库：

```bash
cd backend
PYTHONPATH=src:. python tools/build_agent_live_dataset.py --check
PYTHONPATH=src:. python tools/build_agent_live_dataset.py --suite holdout --check
PYTHONPATH=src:. python tools/build_agent_live_dataset.py --suite combined --check
PYTHONPATH=src:. python tools/seed_agent_benchmark_fixtures.py --env-file .env
PYTHONPATH=src:. python tools/run_agent_benchmark_v2_parallel.py \
  --env-file .env \
  --cases-file ../benchmarks/agent/live/artifex_runtime_live_combined_v2_200.jsonl \
  --output outputs/agent-runtime-v2-200-combined \
  --batch-id agent-runtime-v2-200-combined \
  --timeout 180 \
  --concurrency 16 \
  --embedded-agent-workers 16 \
  --enable-specialized-drivers \
  --exclusive-agent-worker \
  --isolated-database
```

失败学习时可重复传入稳定 Case ID，只复跑目标样本：

```bash
PYTHONPATH=src:. python tools/run_agent_benchmark_v2_parallel.py \
  --batch-id focused-fix-001 \
  --concurrency 5 \
  --embedded-agent-workers 5 \
  --case-id live_args_emerging_field_001 \
  --case-id live_tool_repeated_read_001
```

`--concurrency` 是在途 Case 上限，`--embedded-agent-workers` 是同进程生产 Worker
数量；真实吞吐还受 LLM limiter、连接池与 Provider 配额限制。

## 不可变报告与重建

Runner 在首个 Durable Run 前独占写入 `run-manifest.json`，冻结 batch、数据集、
Schema、Fixture、源码 diff、Runtime/Prompt、Provider/模型、思考档位、超时、并发和
专用 Driver 开关。batch ID 不得复用。

重建脚本按 `benchmark-v2:{batch_id}:{case.idempotency_key}` 精确读取 Durable Run，
并从 manifest 恢复普通/专用 Driver capability；不允许按时间窗口混合批次：

```bash
PYTHONPATH=src:. python tools/rebuild_parallel_benchmark_report.py \
  --env-file .env \
  --manifest outputs/agent-runtime-v2-100-final/run-manifest.json \
  --output outputs/agent-runtime-v2-100-final/rebuilt
```

R1 只读 Tool 的参数与输出从 fenced authoritative checkpoint 链恢复；R2 写入优先
读取 Invocation/Action/Decision/Receipt。证据缺失、跨 Run、父链循环或摘要不一致
都必须失败，不能用 Gold 补齐。

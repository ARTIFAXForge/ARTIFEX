# ARTIFEX Agent Runtime：1 条严格 Live Benchmark 报告

批次：`qwen38-import-status-regression-20260829T2225`；数据集：`86769c327daf548667899e94fce13150f8d89e9f4bbca6ac09926daf7533237b`；代码：`4cf255ac8fc576f4b2bbe3268190b95f696b6916`（dirty=True）。

覆盖 1/1；通过 0/1；覆盖内通过率：0.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_selection_import_status_001` | tool_selection | `failed` | 0.706 | 否 | fail_agent | status expected one of ['completed'], got failed；Tool sequence expected ['imports.status@1'], got ['imports.status@1', 'imports.status@1']；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |

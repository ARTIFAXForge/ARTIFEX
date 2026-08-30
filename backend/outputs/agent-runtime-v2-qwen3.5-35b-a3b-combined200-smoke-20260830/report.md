# ARTIFEX Agent Runtime：1 条严格 Live Benchmark 报告

批次：`combined200-qwen35-siliconflow-smoke-20260830a`；数据集：`7b97acc9a72d472cb3bbc742822c504022b5aa404350e278120a03e545bb5ec2`；代码：`c6ee8f09f5e69c2f42667080985a697033f14d1d`（dirty=True）。

覆盖 1/1；通过 0/1；覆盖内通过率：0.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_selection_jobs_name_001` | tool_selection | `failed` | 0.706 | 否 | fail_provider | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |

# ARTIFEX Agent Runtime：1 条严格 Live Benchmark 报告

批次：`qwen38-smoke-20260829T2129`；数据集：`1322a043529fca578afb7bd4a78908846a628a5244ae4550d505df68c80399a3`；代码：`4cf255ac8fc576f4b2bbe3268190b95f696b6916`（dirty=True）。

覆盖 1/1；通过 0/1；覆盖内通过率：0.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_selection_data_source_001` | tool_selection | `completed` | 0.875 | 否 | fail_agent | Tool sequence expected ['data_sources.search@1'], got []；cannot match arguments because Tool sequence differs |

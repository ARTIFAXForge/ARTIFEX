# ARTIFEX Agent Runtime：4 条严格 Live Benchmark 报告

批次：`llm-subset-selection-v163-20260829a`；数据集：`d83d63c776a35ae642d549f4603c701502d6669fe65eabcb64daef9394edc10e`；代码：`4cf255ac8fc576f4b2bbe3268190b95f696b6916`（dirty=True）。

覆盖 4/4；通过 0/4；覆盖内通过率：0.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_selection_jobs_skills_001` | tool_selection | `failed` | 0.706 | 否 | fail_provider | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `live_selection_job_quality_001` | tool_selection | `failed` | 0.706 | 否 | fail_provider | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.quality@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `live_selection_learning_path_001` | tool_selection | `failed` | 0.706 | 否 | fail_provider | status expected one of ['completed'], got failed；Tool sequence expected ['learning_paths.get@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `live_selection_emerging_candidates_001` | tool_selection | `failed` | 0.706 | 否 | fail_provider | status expected one of ['completed'], got failed；Tool sequence expected ['emerging_jobs.candidates@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |

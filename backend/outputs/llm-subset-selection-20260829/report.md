# ARTIFEX Agent Runtime：4 条严格 Live Benchmark 报告

批次：`llm-subset-selection-20260829a`；数据集：`d83d63c776a35ae642d549f4603c701502d6669fe65eabcb64daef9394edc10e`；代码：`4cf255ac8fc576f4b2bbe3268190b95f696b6916`（dirty=True）。

覆盖 4/4；通过 0/4；覆盖内通过率：0.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_selection_jobs_skills_001` | tool_selection | `cancelled` | 0.588 | 否 | fail_runtime | benchmark evidence collection failed: HARNESS_TIMEOUT；status expected one of ['completed'], got cancelled；Tool sequence expected ['jobs.search@1'], got ['jobs.search@1', 'jobs.search@1', 'skills.search@1', 'skills.search@1', 'jobs.search@1']；cannot match arguments because Tool sequence differs；jobs.search@1 successful executions 3 exceed 1；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `live_selection_job_quality_001` | tool_selection | `completed` | 0.882 | 否 | fail_agent | Tool sequence expected ['jobs.quality@1'], got ['jobs.quality@1', 'jobs.search@1']；cannot match arguments because Tool sequence differs |
| `live_selection_learning_path_001` | tool_selection | `completed` | 0.882 | 否 | fail_agent | Tool sequence expected ['learning_paths.get@1'], got ['learning_paths.get@1', 'matching.search@1']；cannot match arguments because Tool sequence differs |
| `live_selection_emerging_candidates_001` | tool_selection | `completed` | 0.824 | 否 | fail_agent | Tool sequence expected ['emerging_jobs.candidates@1'], got ['emerging_jobs.candidates@1', 'emerging_jobs.candidates@1']；cannot match arguments because Tool sequence differs；emerging_jobs.candidates@1 successful executions 2 exceed 1 |

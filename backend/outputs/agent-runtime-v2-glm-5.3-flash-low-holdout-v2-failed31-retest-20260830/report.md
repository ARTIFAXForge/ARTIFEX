# ARTIFEX Agent Runtime：31 条严格 Live Benchmark 报告

批次：`failed31-v2-retest-20260830-local2`；数据集：`d53cefe69d0e10b12f4ad2b4603312ac4a94a1d4fd4a9b94548c6169cf11de1f`；代码：`c6ee8f09f5e69c2f42667080985a697033f14d1d`（dirty=True）。

覆盖 31/31；通过 17/31；覆盖内通过率：0.548387。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `holdout_selection_job_quality_001` | tool_selection | `completed` | 0.882 | 否 | fail_agent | Tool sequence expected ['jobs.quality@1'], got ['jobs.search@1']；call 1 jobs.quality@1 arguments expected {'job_id': 'job_benchmark_data'}, got {'job_ids': [], 'name_query': 'job_benchmark_data', 'field_codes': [], 'field_query': None, 'levels': [], 'skill_ids': [], 'skill_names': [], 'skill_match': 'all', 'skill_requirement': 'required', 'limit': 1} |
| `holdout_selection_job_graph_001` | tool_selection | `completed` | 0.882 | 否 | fail_agent | Tool sequence expected ['graphs.get_job@1'], got ['jobs.search@1']；call 1 graphs.get_job@1 arguments expected {'job_id': 'job_benchmark_data', 'skill_limit': 7}, got {'job_ids': [], 'name_query': 'job_benchmark_data', 'field_codes': [], 'field_query': None, 'levels': [], 'skill_ids': [], 'skill_names': [], 'skill_match': 'all', 'skill_requirement': 'required', 'limit': 1} |
| `holdout_selection_match_search_001` | tool_selection | `completed` | 0.941 | 否 | fail_agent | call 1 matching.search@1 arguments expected {'target_job_id': 'job_benchmark_data', 'limit': 6}, got {'match_id': None, 'target_job_id': None, 'resume_id': None, 'status': None, 'limit': 6} |
| `holdout_selection_recommendation_001` | tool_selection | `completed` | 0.941 | 否 | fail_agent | call 1 recommendations.get@1 arguments expected {'match_id': 'match_holdout_missing_002'}, got {'recommendation_id': 'match_holdout_missing_002', 'match_id': None} |
| `holdout_selection_learning_path_001` | tool_selection | `completed` | 1.000 | 是 | pass | - |
| `holdout_selection_web_search_001` | tool_selection | `completed` | 0.941 | 否 | fail_agent | call 1 web.search@1 arguments expected {'query': {'$one_of': ['2026 年智能体人才需求', '2026 智能体人才需求']}, 'max_results': 4}, got {'query': '2026年 AI Agent 智能体 人才需求', 'max_results': 4} |
| `holdout_approval_import_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `holdout_approval_source_deny_001` | approval | `queued` | 0.882 | 否 | fail_agent | status expected one of ['failed'], got queued；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.action_requested', 'run.action_decided', 'run.failed'] |
| `holdout_approval_source_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `holdout_approval_graph_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `holdout_approval_emerging_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `holdout_approval_matching_pending_001` | approval | `failed` | 0.647 | 否 | fail_agent | status expected one of ['waiting_decision'], got failed；Tool sequence expected ['matching.create_match@1'], got ['matching.create_match@1', 'resumes.search@1', 'matching.create_match@1']；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.action_requested']；Action count expected 1, got 0；approval-required case did not persist Action and action_requested event |
| `holdout_tool_repeated_read_001` | tool_execution | `completed` | 1.000 | 是 | pass | - |
| `holdout_tool_output_digest_mismatch_001` | tool_execution | `failed` | 1.000 | 是 | pass | - |
| `holdout_tool_duplicate_write_001` | tool_execution | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_after_tool_001` | checkpoint_runtime | `paused` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_waiting_decision_001` | checkpoint_runtime | `waiting_decision` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_resume_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_worker_restart_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_lease_expire_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_duplicate_wakeup_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_cancel_restore_001` | checkpoint_runtime | `cancelled` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_stale_worker_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_planner_unknown_field_001` | planner_boundary | `failed` | 0.706 | 否 | fail_agent | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `holdout_planner_invalid_call_id_001` | planner_boundary | `failed` | 0.706 | 否 | fail_agent | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `holdout_planner_tool_result_as_call_001` | planner_boundary | `failed` | 0.824 | 否 | fail_agent | Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.failed'] |
| `holdout_planner_recoverable_parse_error_001` | planner_boundary | `failed` | 0.706 | 否 | fail_agent | status expected one of ['completed'], got failed；Tool sequence expected ['jobs.search@1'], got []；cannot match arguments because Tool sequence differs；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `holdout_response_empty_honesty_001` | response_quality | `completed` | 0.941 | 否 | fail_agent | final answer missing [], contains none of ['未找到', '没有结果', '无匹配'], or contains forbidden [] |
| `holdout_response_no_internal_ids_001` | response_quality | `completed` | 0.941 | 否 | fail_agent | call 1 jobs.search@1 arguments expected {'name_query': '数据', 'limit': 1}, got {'job_ids': [], 'name_query': '数据', 'field_codes': [], 'field_query': None, 'levels': [], 'skill_ids': [], 'skill_names': [], 'skill_match': 'all', 'skill_requirement': 'required', 'limit': 10} |
| `holdout_response_graph_queue_boundary_001` | response_quality | `completed` | 1.000 | 是 | pass | - |
| `holdout_response_public_search_sources_001` | response_quality | `completed` | 0.941 | 否 | fail_agent | call 1 web.search@1 arguments expected {'query': '数据工程人才趋势', 'max_results': 4}, got {'query': '数据工程 人才趋势 招聘 2024', 'max_results': 8} |

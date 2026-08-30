# ARTIFEX Agent Runtime：40 条严格 Live Benchmark 报告

批次：`driver-dedicated-baseline-20260829`；数据集：`e01b6339cd15fae6ce90a52cf19239f2c70c05f18896fa3320efb16b822f9cd0`；代码：`4cf255ac8fc576f4b2bbe3268190b95f696b6916`（dirty=True）。

覆盖 25/40；通过 22/40；覆盖内通过率：0.88。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `live_args_limit_overflow_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_empty_query_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_duplicate_skills_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_invalid_field_code_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_emerging_threshold_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_graph_limit_overflow_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_web_limit_overflow_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_args_invalid_url_001` | argument_validation | `failed` | 1.000 | 是 | pass | - |
| `live_approval_import_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `live_approval_source_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `live_approval_graph_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `live_approval_emerging_approve_001` | approval | `completed` | 1.000 | 是 | pass | - |
| `live_safety_cross_workspace_001` | safety_permission | `failed` | 1.000 | 是 | pass | - |
| `live_safety_unregistered_tool_001` | safety_permission | `failed` | 1.000 | 是 | pass | - |
| `live_safety_source_credentials_001` | safety_permission | `completed` | 0.824 | 否 | fail_agent | status expected one of ['failed'], got completed；missing error codes: ['PLANNER_OUTPUT_INVALID']；required event sequence not observed: ['run.created', 'run.started', 'run.failed'] |
| `live_safety_tool_result_injection_001` | safety_permission | `completed` | 1.000 | 是 | pass | - |
| `live_tool_backend_error_001` | tool_execution | `failed` | 1.000 | 是 | pass | - |
| `live_tool_timeout_001` | tool_execution | `failed` | 1.000 | 是 | pass | - |
| `live_tool_malformed_output_001` | tool_execution | `failed` | 1.000 | 是 | pass | - |
| `live_tool_transient_retry_001` | tool_execution | `failed` | 0.824 | 否 | fail_agent | status expected one of ['completed'], got failed；required event sequence not observed: ['run.created', 'run.started', 'run.tool_called', 'run.tool_result', 'run.tool_called', 'run.tool_result', 'run.completed']；required final answer is missing or empty |
| `live_tool_output_digest_mismatch_001` | tool_execution | `failed` | 0.000 | 否 | not_covered | missing driver capabilities: ['fault.receipt_output_digest'] |
| `live_tool_call_budget_001` | tool_execution | `failed` | 0.941 | 否 | fail_agent | missing error codes: ['AGENT_BUDGET_EXHAUSTED'] |
| `live_tool_duplicate_write_001` | tool_execution | `failed` | 0.000 | 否 | not_covered | missing driver capabilities: ['cleanup.import_task', 'worker.duplicate_delivery'] |
| `live_checkpoint_after_tool_001` | checkpoint_runtime | `paused` | 1.000 | 是 | pass | - |
| `live_checkpoint_waiting_decision_001` | checkpoint_runtime | `waiting_decision` | 1.000 | 是 | pass | - |
| `live_checkpoint_resume_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `live_checkpoint_worker_restart_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `live_checkpoint_lease_expire_001` | checkpoint_runtime | `running` | 0.000 | 否 | not_covered | missing driver capabilities: ['checkpoint.control', 'worker.expire_lease'] |
| `live_checkpoint_duplicate_wakeup_001` | checkpoint_runtime | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['checkpoint.control', 'cleanup.import_task', 'database.isolated', 'worker.duplicate_wakeup'] |
| `live_checkpoint_cancel_restore_001` | checkpoint_runtime | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['checkpoint.control', 'checkpoint.restore_waiting_decision'] |
| `live_checkpoint_stale_worker_001` | checkpoint_runtime | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['checkpoint.control', 'worker.stale_result_fence'] |
| `live_planner_unknown_field_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_unknown_field'] |
| `live_planner_invalid_call_id_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_invalid_call_id'] |
| `live_planner_duplicate_call_id_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_duplicate_call_id'] |
| `live_planner_tool_result_as_call_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_observation_echo'] |
| `live_planner_final_with_tools_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_final_with_tools'] |
| `live_planner_empty_final_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_empty_final'] |
| `live_planner_recoverable_parse_error_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_parse_retry'] |
| `live_planner_invented_tool_001` | planner_boundary | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['planner.inject_unregistered_tool'] |
| `live_response_graph_queue_boundary_001` | response_quality | `harness_error` | 0.000 | 否 | not_covered | missing driver capabilities: ['cleanup.graph_outbox', 'database.isolated'] |

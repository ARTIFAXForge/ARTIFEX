# DeepSeek LLM Smoke

Model: `deepseek-v4-pro`

## Stages

- DEEPSEEK_ENDPOINT_REACHABLE: **FAIL**; latency=0 ms; usage={}
  - error: ConnectError: All connection attempts failed
- BASIC_COMPLETION: **FAIL**; latency=0 ms; usage={}
  - error: APIConnectionError: Connection error.
- STRUCTURED_LLM_RUNTIME: **FAIL**; latency=0 ms; usage={}
  - error: APIConnectionError: Connection error.
- JSON_STRUCTURED_OUTPUT: **NOT_REACHED**; latency=0 ms; usage={}
- KNOWLEDGE_TASK_INTERPRETER: **FAIL**; latency=0 ms; usage={}
  - error: TaskPlanningError: 任务解释失败，已耗尽修复重试：APIConnectionError

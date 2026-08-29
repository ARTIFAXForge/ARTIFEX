# DeepSeek LLM Smoke

> 历史 smoke 输出：本文的连接失败只表示当次环境与时点，不是当前 Provider 健康状态。
> 它也不能反向证明后续任意 E2E 已通过。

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

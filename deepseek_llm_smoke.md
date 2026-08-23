# DeepSeek LLM Smoke

Model: `deepseek-v4-pro`

## Stages

- DEEPSEEK_ENDPOINT_REACHABLE: **PASS**; latency=268 ms; usage={}
- BASIC_COMPLETION: **PASS**; latency=1511 ms; usage={'requests': 1, 'input_tokens': 88, 'output_tokens': 24, 'cache_read_tokens': 0, 'cache_write_tokens': 0, 'details': {'reasoning_tokens': 22, 'prompt_tokens_details.cached_tokens': 0, 'prompt_cache_hit_tokens': 0, 'prompt_cache_miss_tokens': 88}}
- STRUCTURED_LLM_RUNTIME: **PASS**; latency=1933 ms; usage={'requests': 1, 'input_tokens': 204, 'output_tokens': 70, 'cache_read_tokens': 128, 'cache_write_tokens': 0, 'details': {'reasoning_tokens': 60, 'prompt_tokens_details.cached_tokens': 128, 'prompt_cache_hit_tokens': 128, 'prompt_cache_miss_tokens': 76}}
- JSON_STRUCTURED_OUTPUT: **PASS**; latency=1933 ms; usage={'requests': 1, 'input_tokens': 204, 'output_tokens': 70, 'cache_read_tokens': 128, 'cache_write_tokens': 0, 'details': {'reasoning_tokens': 60, 'prompt_tokens_details.cached_tokens': 128, 'prompt_cache_hit_tokens': 128, 'prompt_cache_miss_tokens': 76}}
- KNOWLEDGE_TASK_INTERPRETER: **PASS**; latency=30716 ms; usage={'requests': 1, 'input_tokens': 1287, 'output_tokens': 2028, 'cache_read_tokens': 1280, 'cache_write_tokens': 0, 'details': {'reasoning_tokens': 1631, 'prompt_tokens_details.cached_tokens': 1280, 'prompt_cache_hit_tokens': 1280, 'prompt_cache_miss_tokens': 7}}

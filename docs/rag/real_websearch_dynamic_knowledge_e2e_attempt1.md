# Real WebSearch -> Dynamic Knowledge E2E

> 历史失败尝试 1：下列状态只用于还原当次运行，不表示当前服务状态。

任务：查最近90天 AI Agent Engineer 新增了哪些技术技能，优先企业招聘官网和招聘平台，只保留多个独立来源支持的结果。

## 阶段结果

- TASK_UNDERSTANDING: **PASS** (531138 ms)
- SEARCH_PLANNING: **PASS** (531138 ms)
- IQS_SEARCH: **PASS** (531139 ms)
- FETCH: **PASS** (531139 ms)
- EVIDENCE: **PASS** (531139 ms)
- LLM_EXTRACTION: **FAIL** (531139 ms)
- VALIDATION: **FAIL** (531139 ms)
- KNOWLEDGE_GATE: **PASS** (531139 ms)
- POSTGRES_PERSISTENCE: **NOT_REACHED** (531139 ms)
- KNOWLEDGE_VERSION: **NOT_REACHED** (531139 ms)
- OUTBOX: **NOT_REACHED** (531139 ms)

## 真实 Search URLs

- https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html
- https://www.nowcoder.com/jobs/detail/451768?channel=contentDetail&contentID_var=1240840&contentType_var=%E5%B8%96%E5%AD%90&pageSource=5012
- https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA
- https://yuancheng.work/5632.html
- https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074
- https://blog.csdn.net/Z987421/article/details/163299963
- https://blog.csdn.net/m0_57081622/article/details/163128700
- https://m.blog.csdn.net/weixin_72959097/article/details/162232469
- https://www.randstad.cn/jobs/ai-agent-engineer_suzhou_90M0150964_18987_EN/
- https://opc.csdn.net/6a49b5cb662f9a54cb89e518.html

## Fetched Documents

- 前端工程师收藏！2026年大模型风口，你的进阶与转型生存指南: https://blog.csdn.net/Z987421/article/details/163299963
- Agent 研发工程师: https://www.nowcoder.com/jobs/detail/451768?channel=contentDetail&contentID_var=1240840&contentType_var=%E5%B8%96%E5%AD%90&pageSource=5012
- ai agent engineer.: https://www.randstad.cn/jobs/ai-agent-engineer_suzhou_90M0150964_18987_EN/
- AI Agent开发工程师 - Commercial AI: https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA
- 收藏！AI Agent工程师：月入30K起步，资深年薪百万+的“新全栈“技能学习指南: https://blog.csdn.net/m0_57081622/article/details/163128700
- 收藏！揭秘高薪AI Agent工程师：2026年最值钱的“新全栈”技能栈: https://m.blog.csdn.net/weixin_72959097/article/details/162232469
- AI/Agent 研发工程师: https://yuancheng.work/5632.html
- AI院-Agent开发工程师: https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074

## Evidence

- ev_e57f7fe5219448208b40dea42d1ec485: AI院-Agent开发工程师 - 加入北京智谱华章科技有限公司 --> --> --> (https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074)

## Claims

- AI院-Agent开发工程师 --OBSERVED_IN--> 北京智谱华章科技有限公司; evidence=('ev_e57f7fe5219448208b40dea42d1ec485',)

## Accepted / Review Required / Rejected

- Accepted: 0
- Review Required: 0
- Rejected: 0

## LLM Usage / Latency

- {"task_interpreter": {"requests": 1, "input_tokens": 1476, "output_tokens": 3129, "cache_read_tokens": 1408, "cache_write_tokens": 0, "details": {"reasoning_tokens": 2678, "prompt_tokens_details.cached_tokens": 1408, "prompt_cache_hit_tokens": 1408, "prompt_cache_miss_tokens": 68}}, "planner": {"requests": 2, "input_tokens": 1551, "output_tokens": 2976, "cache_read_tokens": 640, "cache_write_tokens": 0, "details": {}}, "extractor": {"requests": 1, "input_tokens": 1101, "output_tokens": 1659, "cache_read_tokens": 0, "cache_write_tokens": 0, "details": {}}}
- total_latency_ms: 532257

## Errors

- 抓取失败: https://opc.csdn.net/6a49b5cb662f9a54cb89e518.html: HTTP 500: https://opc.csdn.net/6a49b5cb662f9a54cb89e518.html
- https://blog.csdn.net/Z987421/article/details/163299963: DynamicKnowledgeError
- https://www.nowcoder.com/jobs/detail/451768?channel=contentDetail&contentID_var=1240840&contentType_var=%E5%B8%96%E5%AD%90&pageSource=5012: DynamicKnowledgeError
- https://www.randstad.cn/jobs/ai-agent-engineer_suzhou_90M0150964_18987_EN/: DynamicKnowledgeError
- https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA: DynamicKnowledgeError
- https://blog.csdn.net/m0_57081622/article/details/163128700: DynamicKnowledgeError
- https://m.blog.csdn.net/weixin_72959097/article/details/162232469: DynamicKnowledgeError
- https://yuancheng.work/5632.html: DynamicKnowledgeError

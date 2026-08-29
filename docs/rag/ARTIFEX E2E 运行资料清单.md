# ARTIFEX E2E 运行资料清单

> 历史 Windows 运行资料索引：下列 `D:\\888\\ARTIFEX` 路径只对当时主机有效，
> 不是当前 macOS checkout 的可用路径，“最新”也只是当时命名。当前验收输入和证据状态见
> `docs/evaluation/xh-202621-acceptance-test-plan.md` 与各带日期运行报告。

## 一、最新真实动态知识 E2E

- `D:\\888\\ARTIFEX\\real_websearch_dynamic_knowledge_e2e.md`
  - 人类可读阶段报告
  - 包含阶段状态、错误、耗时和完整 traceback
- `D:\\888\\ARTIFEX\\real_websearch_dynamic_knowledge_e2e.json`
  - 结构化运行结果
  - 包含 `fatal_error.stage`、错误类型、错误消息和 traceback

查看命令：

```powershell
Get-Content D:\\888\\ARTIFEX\\real_websearch_dynamic_knowledge_e2e.md
Get-Content D:\\888\\ARTIFEX\\real_websearch_dynamic_knowledge_e2e.md -Tail 120
```

## 二、DeepSeek 连通性资料

- `D:\\888\\ARTIFEX\\deepseek_llm_smoke.md`
- `D:\\888\\ARTIFEX\\deepseek_llm_smoke.json`

该资料记录了 LLM Endpoint、基础请求、结构化请求和任务解释请求的连通性结果。文件中没有重新打印 API Key。

## 三、GraphRAG 全链路资料

- `D:\\888\\ARTIFEX\\graphrag_full_e2e.json`
- `D:\\888\\ARTIFEX\\backend\\tools\\graphrag_full_e2e.py`

GraphRAG 报告未生成 Markdown 版本；JSON 是当前已有的结构化资料。

## 四、Smoke Knowledge Gate 设计与工作报告

- `D:\\888\\ARTIFEX\\docs\\ARTIFEX Smoke Knowledge Gate 测试报告.md`
- `D:\\888\\ARTIFEX\\docs\\ARTIFEX Smoke Knowledge Gate 最新运行报告.md`
- `D:\\888\\ARTIFEX\\docs\\ARTIFEX Smoke Knowledge Gate 测试方案.md`

## 五、本次相关代码

- `D:\\888\\ARTIFEX\\backend\\tools\\real_websearch_dynamic_knowledge_e2e.py`
- `D:\\888\\ARTIFEX\\backend\\tools\\graphrag_full_e2e.py`
- `D:\\888\\ARTIFEX\\backend\\src\\artifex\\rag\\discovery.py`
- `D:\\888\\ARTIFEX\\backend\\src\\artifex\\rag\\production.py`
- `D:\\888\\ARTIFEX\\backend\\src\\artifex\\rag\\knowledge_gate.py`
- `D:\\888\\ARTIFEX\\backend\\src\\artifex\\storage\\postgres\\knowledge_store.py`
- `D:\\888\\ARTIFEX\\backend\\tests\\unit\\test_knowledge_discovery.py`

## 六、复现命令

```powershell
Set-Location D:\\888\\ARTIFEX\\backend
$env:UV_CACHE_DIR = "D:\\888\\ARTIFEX\\.uv-cache"
$env:ARTIFEX_KNOWLEDGE_GATE_PROFILE = "smoke"
uv run python -u tools\\real_websearch_dynamic_knowledge_e2e.py
```

## 七、已验证命令

```powershell
uv run ruff check src/artifex/storage/postgres/knowledge_store.py tools/real_websearch_dynamic_knowledge_e2e.py
uv run pytest -q tests/unit/test_dynamic_rag_production.py tests/unit/test_knowledge_discovery.py tests/unit/test_knowledge_gate_profile.py
uv run python -m py_compile tools/real_websearch_dynamic_knowledge_e2e.py tools/graphrag_full_e2e.py
```

## 八、已观察到的错误顺序

1. Windows ProactorEventLoop 与 Psycopg async 不兼容。
2. DeepSeek HTTP 请求出现 `APIConnectionError`。
3. `KnowledgeStoreRepository` 缺少 `add_entity()`。
4. `KnowledgeStoreRepository` 缺少 `get_current_relation()`。

第 1、3、4 项已在代码中修复；第 2 项属于外部 LLM 网络、Endpoint、代理或凭据连通性问题。

注意：`.env` 中的密钥属于敏感信息，不应作为运行资料提交或转发；此前已暴露的密钥应立即轮换。

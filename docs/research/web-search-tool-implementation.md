# Web 搜索 Agent Tool 实现说明（`web.search@1`）

## 背景与目标

在既有人岗匹配、新兴岗位发现、岗位能力动态更新等确定性算法之外，Agent 需要一种
"面向公开市场信息"的**只读**检索入口，用于在分析中补充外部佐证（如某技能/岗位的
市场热度、技术栈演进、行业趋势）。为符合本项目一贯的"离线可复现、强安全边界、
契约优先"风格，本次交付为 R0 只读 Agent Tool：

- **不落库**：检索结果只作为 Agent 单次调用的一次性观测进入既有 run 事件流，可随
  聊天回放，但不单独持久化到业务表，也不写入证据表。
- **默认离线**：数据通道采用可插拔 Provider 接口，默认 `offline` 确定性数据源，
  不触网、无外部密钥，保证单测、演示与竞赛评审离线可复现。
- **实时可选**：显式切换 `duckduckgo` 才发起真实外网检索，并内置 SSRF 防护。

## 拓扑与分层

```
AgentQueryGraph -> ToolCallPipeline -> web.search@1 (R0, EXECUTE_NOW)
                                        -> WebSearchHandler
                                            -> WebSearchProvider (接口)
                                                 |-- OfflineWebSearchProvider (默认, 确定性)
                                                 `-- DuckDuckGoWebSearchProvider (可选, SSRF 防护)
产物: WebSearchToolOutput {results[], provider, result_count, truncated, notice}
```

- 输入 `WebSearchToolInput`：`query`（2–300），`max_results`（1–10，服务端封顶）。
- 输出 `WebSearchResult`：有界 `title/url/snippet/source/rank` 安全投影；`url` 仅允许
  http/https 且不得内嵌凭据。不下发页正文、抓取缓存或 Workspace 私有数据。

## 与既有 Agent 体系的适配

- 契约冻结：`WEB_SEARCH_TOOL` 使用 `build_tool_spec` 生成精确 `(name, version)`
  契约与 Schema hash，注册进 `F1B_TOOL_REGISTRY`（`agent/runtime.py`），运行时
  `DurableAgentGraphRunner` 通过 `bind_web_search_tool(build_web_search_provider(settings))`
  注入服务端 Provider。
- 风险与准入：`RiskLevel.R0`、`SideEffectKind.NONE`、无 Decision source、无幂等，
  命中 `R0/R1 → EXECUTE_NOW` 分支；必需权限 `data.read`（`data.read` 对全部角色开放），
  满足用户"低权限摩擦"的要求。
- 不修改 `openapi.yaml` / REST 路由：websearch 是 Agent Tool，不暴露 REST 端点，
  因此不与在途的"全景图谱"变更（router/openapi/provider）冲突。
- 聊天记录持久化复用现有机制：用户消息存 `agent_messages`，助手/工具调用与结果存
  `agent_run_events`，事件按 `message_id` 关联可回放。`web.search@1` 的调用入参与
  返回观测自然进入该事件流，无需新增表或重构。

## 安全边界（SSRF）

参考多来源调研（httpx-secure、safe-outbound、OWASP 常见 SSRF 缓解），实现：

- 仅允许 http/https scheme。
- 请求前解析一次（`resolve_all_public_ips`），任一 A/AAAA 命中受限段即整体拒绝
  （fail-closed），防 DNS rebinding。
- 拦截：私网（RFC1918 与 IPv6 `fc00::/7`）、环回（含 `::1`）、链路本地（`169.254.x.x`、
  `fe80::/10`）、组播（`224.0.0.0/4`、`ff00::/8`）、保留与未指定。
- 实时 Provider 禁止跟随 30x 重定向（`follow_redirects=False`），避免跳转到内网或云
  元数据地址。
- URL 项目不内嵌凭据/userinfo。

在线下用例（DuckDuckGo）中，`fetch` 与 `resolver` 可注入以便单测离线验证，不改真实行为。

## 配置（`core/settings.py`）

| 环境变量 | 默认 | 含义 |
| --- | --- | --- |
| `ARTIFEX_AGENT_WEBSEARCH_ENABLED` | `true` | 总开关；关闭时强制回退离线数据源。 |
| `ARTIFEX_AGENT_WEBSEARCH_PROVIDER` | `offline` | `offline` / `duckduckgo`。 |
| `ARTIFEX_AGENT_WEBSEARCH_TIMEOUT_SECONDS` | `8.0` | 实时源超时（1–30s）。 |
| `ARTIFEX_AGENT_WEBSEARCH_DUCKDUCKGO_BASE_URL` | `https://html.duckduckgo.com/` | 实时源端点（仅允许 https）。 |

接入 DuckDuckGo：将 `ARTIFEX_AGENT_WEBSEARCH_PROVIDER=duckduckgo` 后重启后端即切换，
无需新增依赖或密钥。

## 测试与验证

- `backend/tests/unit/test_agent_web_search_tool.py`：契约冻结、输入/URL 校验、离线
  确定性、Provider 装配、R0 直接执行与无 `data.read` 拒止、SSRF 防护（拦截私网，允许
  公网）、DuckDuckGo 注入解析与故障降级。
- `backend/tests/unit/test_agent_runtime.py`：`F1B_TOOL_REGISTRY` 计数 7→8，并对
  `web.search@1` 做 resolve 断言。
- `backend/tests/unit/test_config.py`：新增 websearch 离线默认配置断言。
- 本项目不因此改动引入新的数据库迁移、OpenAPI 或共享枚举。

## 未接入项与后续

- 实时 Provider（DuckDuckGo）属 best-effort：HTML 结构变化可能导致解析结果为空并返回
  `notice`，不影响离线默认返回。
- 未来可在 `WebSearchProvider` 协议下接入 SearXNG / Brave / Serper 等，无需改动
  Tool 契约与安全边界。
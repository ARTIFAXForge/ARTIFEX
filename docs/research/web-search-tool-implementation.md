# Web 搜索 Service 与 Agent Tool 实现说明

## 背景与分层

公开网页能力分为两层：

- `artifex.websearch.WebSearchService`：后端代码可直接调用的搜索、HTML 抓取和清洗服务；
- `web.search@1`：Agent 的 R1 外部网络只读元数据适配层，不暴露网页正文。

两层都不落库，默认使用离线 Provider，只有显式切换到 `duckduckgo` 才发起真实外网搜索。
这样既能补充公开市场信息，又保持单测、演示和竞赛评审的离线可复现性。

## 拓扑与代码契约

```
调用方 -> WebSearchService
             |-- search(query, domain filters)
             |     `-> WebSearchProvider (offline / DuckDuckGo)
             |-- fetch_html(url)
             |     `-> bounded HTTP client + DNS/redirect/size policy
             `-- fetch_and_clean(url)
                   `-> JobPostingCleaner -> JobCleaningResult

AgentQueryGraph -> ToolCallPipeline -> web.search@1 (R0, EXECUTE_NOW)
                                        `-> WebSearchHandler -> WebSearchService.search()
```

Service 的主要代码契约位于 `backend/src/artifex/websearch/`：

- `await service.search(query, max_results=8, allowed_domains=..., blocked_domains=...)` 返回
  `SearchResponse`，结果为有界 `SearchHit` 元数据；两个域名过滤参数互斥，匹配支持子域名。
- `await service.fetch_html(url)` 返回 `WebPage`，包括规范化 URL、状态码、媒体类型、有界
  HTML 文本和字节数。URL 只允许 HTTP(S)，不允许 userinfo，最大 2048 字符。
- `await service.fetch_and_clean(url)` 返回 `CleanedWebPage`，其中 `cleaned` 直接是现有
  `JobCleaningResult`，复用标题/正文归一化、重复段清理、证据 segment 和 content hash。
- Service 内置每 URL TTL/LRU 缓存、并发抓取上限、响应字节上限和连接复用；可用
  `await service.clear_cache()` 主动清空。

Agent 输入 `WebSearchToolInput` 仍为 `query`（2–300）和 `max_results`（1–10，服务端封顶），
输出 `WebSearchResult` 为有界 `title/url/snippet/source/rank` 安全投影；不下发页正文、抓取
缓存或 Workspace 私有数据。

## 与 Agent 体系的适配

- `WEB_SEARCH_TOOL` 使用 `build_tool_spec` 生成精确 `(name, version)` 契约与 Schema hash，
  注册进 `F1B_TOOL_REGISTRY`（`agent/runtime.py`）。运行时由 Dishka App scope 创建一个共享
  `WebSearchService`，`DurableAgentGraphRunner` 只绑定该 Service，因此 HTTP 连接池和抓取缓存
  不会按 Agent 调用重复创建。
- 风险与准入保持不变：`RiskLevel.R0`、`SideEffectKind.NONE`、无 Decision source、无幂等，
  命中 `R0/R1 -> EXECUTE_NOW` 分支；必需权限 `data.read`。
- 不修改 `openapi.yaml` / REST 路由：当前 Service 是代码调用接口，websearch 不暴露 REST 端点。
- 聊天记录持久化复用现有机制：工具调用与结果仍进入 `agent_run_events`，无需新增表。

## 安全与性能边界

- 仅允许 HTTP(S)，URL 不允许 userinfo；请求前在工作线程解析全部 A/AAAA 记录，任一记录命中
  私网、环回、链路本地、组播、保留或未指定地址即 fail-closed。
- 透明代理使用 fake-IP 时，可显式开启 `ARTIFEX_AGENT_WEBSEARCH_ALLOW_FAKE_IP_PROXY=true`，
  并通过 `ARTIFEX_AGENT_WEBSEARCH_FAKE_IP_CIDRS` 配置代理实际使用的 CIDR；未开启时仍拒绝
  `198.18.0.0/15` 等保留地址，避免把 SSRF 防护变成无条件放行。
- DDG 搜索 Provider 禁止跟随 30x。页面抓取只自动跟随同源（允许 `www.` 对应域名）的
  HTTP(S) 重定向，并对每一跳重新做域名、DNS 和最大跳数校验；跨域跳转通过
  `WebFetchError.redirect_url` 返回给调用方，要求调用方显式发起新请求。
- 页面抓取使用流式读取并限制 `Content-Length` 和实际读取字节数，HTML 响应超限直接失败；
  单 Service 通过 `AsyncClient` 连接池、Semaphore 并发上限和 TTL/LRU 缓存控制资源占用。
- Service 不把原始页面或缓存写入数据库；调用方可以只取 `SearchResponse`，也可以显式请求
  `WebPage`/`CleanedWebPage`。

## 配置（`core/settings.py`）

| 环境变量 | 默认 | 含义 |
| --- | --- | --- |
| `ARTIFEX_AGENT_WEBSEARCH_ENABLED` | `true` | 总开关；关闭时强制回退离线 Provider。 |
| `ARTIFEX_AGENT_WEBSEARCH_PROVIDER` | `offline` | `offline` / `duckduckgo`。 |
| `ARTIFEX_AGENT_WEBSEARCH_TIMEOUT_SECONDS` | `8.0` | 搜索 Provider 超时（1–30s）。 |
| `ARTIFEX_AGENT_WEBSEARCH_DUCKDUCKGO_BASE_URL` | `https://html.duckduckgo.com/` | 实时源端点（仅允许 HTTPS）。 |
| `ARTIFEX_AGENT_WEBSEARCH_FETCH_TIMEOUT_SECONDS` | `20.0` | 页面抓取超时（1–60s）。 |
| `ARTIFEX_AGENT_WEBSEARCH_MAX_RESPONSE_BYTES` | `10MiB` | 单页 HTML 最大响应大小。 |
| `ARTIFEX_AGENT_WEBSEARCH_MAX_REDIRECTS` | `5` | 同源页面重定向最大跳数。 |
| `ARTIFEX_AGENT_WEBSEARCH_CACHE_TTL_SECONDS` | `900` | 单 URL 内存缓存 TTL；设为 0 关闭。 |
| `ARTIFEX_AGENT_WEBSEARCH_CACHE_MAX_BYTES` | `50MiB` | Service 内存缓存上限。 |
| `ARTIFEX_AGENT_WEBSEARCH_MAX_CONCURRENT_FETCHES` | `8` | 同一 Service 的并发抓取上限。 |
| `ARTIFEX_AGENT_WEBSEARCH_ALLOW_FAKE_IP_PROXY` | `false` | 是否信任配置的代理 fake-IP 映射。 |
| `ARTIFEX_AGENT_WEBSEARCH_FAKE_IP_CIDRS` | `198.18.0.0/15,fdfe:dcba:9876::/48` | 代理 fake-IP 网段，逗号分隔。 |

接入真实搜索：设置 `ARTIFEX_AGENT_WEBSEARCH_PROVIDER=duckduckgo` 后重启后端即可，无需新增
依赖或密钥。关闭总开关仍只影响搜索 Provider；代码调用的 `fetch_html` 依然受同一套安全限制。

## 测试与验证

- `backend/tests/unit/test_websearch_service.py`：HTML 抓取、现有清洗结果复用、缓存、跨域重定向、
  流式大小限制和域名过滤。
- `backend/tests/integration/test_websearch_external.py`：显式开启后访问 `example.com` 和指定的
  Bilibili 视频页，验证原始 HTML、`JobCleaningResult`、实时 DuckDuckGo 搜索、搜索结果访问、
  清洗、缓存和域名过滤；普通测试默认跳过，运行命令为 `ARTIFEX_RUN_EXTERNAL_WEBSEARCH_TESTS=1 uv run pytest
  tests/integration/test_websearch_external.py -q`。
- `backend/tests/unit/test_agent_web_search_tool.py`：Agent 契约、输入/URL 校验、离线确定性、
  Provider 装配、R0 直接执行、权限拒绝、SSRF 防护和 DuckDuckGo 注入解析。
- `backend/tests/unit/test_agent_runtime.py`：运行时 Tool Registry 仍包含 `web.search@1`。
- `backend/tests/unit/test_config.py`：websearch 离线默认配置断言。
- 本次不新增数据库迁移、OpenAPI 路由或共享枚举。

## 未接入项与后续

- DuckDuckGo HTML Provider 属 best-effort：上游 HTML 结构变化可能导致结果为空并返回
  `notice`，不影响离线默认返回。
- Service 与 Provider 已解耦，未来可在 `WebSearchProvider` 协议下接入 SearXNG、Brave 或
  Serper，而无需改变抓取、清洗和 Agent Tool 边界。

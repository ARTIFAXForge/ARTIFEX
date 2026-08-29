# 开放世界技术趋势发现：完整采样真实运行

> 历史快照说明：本文只描述 2026-08-26 的单次扫描
> `ecoscan_a1b0ede78b65446590654ba5`。1107 条证据、228 个主题、88 次模型请求、
> 235515 tokens 和 349 秒均是该次运行产物，不是实时监控或长期市场指标。
> `publishable` 只是当时候选门槛，不表示岗位版本已发布。当前业务流程见
> `docs/evaluation/current-implementation-status.md`。

运行时间：2026-08-26T00:28:17+08:00。

本轮扫描 ID：ecoscan_a1b0ede78b65446590654ba5。

## 为什么上一轮只有七个主题

1. 演示命令把系统默认的每接口 50 条证据人为压缩到了 3 条。
2. GitHub 实际返回 period_stars，但旧晋升规则只检查其他增长字段。
3. crates、npm、Homebrew 和 Hugging Face 的真实下载、安装或热度指标未进入强单例判断。
4. scoped package、模型变体和 Stack Overflow 记录标识的实体归并规则不完整。

修复后，本轮按全部 17 个来源和默认 Top-50 采样运行，并使用真实 Qwen 模型对有界候选批次进行复核。

## 修复前后对照

| 指标 | 上一轮 | 本轮 |
| --- | ---: | ---: |
| 每接口采样上限 | 3 | 50 |
| 公开开发者生态证据 | 99 | 1107 |
| 最终主题 | 7 | 228 |
| 实际模型确认的动态主题 | 2 | 220 |
| 真实模型请求 | 4 | 88 |
| 未确认候选 | 86 | 630 |

确定性预扫描产生 274 个候选主题，其中 266 个为动态候选；上表只统计正式扫描中经过真实模型复核并成功持久化的主题。

扫描来源：17 个，其中成功 14 个、失败 3 个。

跨来源、跨角色支撑充分的主题：16 个。

生命周期分布：discovered 199、emerging 16、established 10、rising 3。

主题领域分布：系统 / Rust / C++ 42、AI / 大模型 35、安全 27、data engineering 24、developer tooling 11、Rust 系统工程 10、Agent / 编排 9、跨领域 / 暂未归类 9、cloud infrastructure 8、前端 / JavaScript 4、云原生 / 基础设施 4、前端架构 4。

## 已超出早期观察的主题

下表只展示已经达到 emerging、rising 或 established 的主题；其余 discovered 项目是值得跟踪的具体实体，不应解释为已经成熟的技术趋势。

| 主题 | 生命周期 | 独立来源 | 证据 | 置信度 |
| --- | --- | ---: | ---: | ---: |
| Agent Interoperability and Orchestration | established | 9 | 79 | 100.00% |
| Frontend Application Architecture | established | 7 | 47 | 99.94% |
| Large Language Models | established | 7 | 27 | 99.17% |
| AI-Assisted Software Development | established | 7 | 14 | 92.77% |
| LLM Inference Infrastructure | established | 7 | 12 | 85.74% |
| Relational Databases | established | 6 | 18 | 89.37% |
| Model Context Protocol (MCP) | established | 5 | 32 | 96.95% |
| Container Deployment | established | 4 | 11 | 75.32% |
| Rust Systems Engineering | established | 3 | 12 | 87.44% |
| Shell Automation | established | 3 | 8 | 84.38% |
| Retrieval-Augmented Systems | rising | 3 | 10 | 75.01% |
| OpenAI Agents SDK | rising | 3 | 4 | 70.67% |
| Modern Observability | rising | 3 | 5 | 70.03% |
| GPU Acceleration | emerging | 3 | 3 | 50.27% |
| omlx | emerging | 2 | 2 | 41.33% |
| once_cell | emerging | 2 | 2 | 34.88% |
| TanStack Devtools | emerging | 1 | 5 | 71.21% |
| Qwen3.8-27B | emerging | 1 | 7 | 68.40% |
| DeepSeek Harness | emerging | 1 | 4 | 65.88% |
| Platform Engineering and GitOps | emerging | 1 | 8 | 65.61% |
| Cloud Infrastructure | emerging | 1 | 8 | 65.61% |
| Qwen3.8-27B-DFlash2-GGUF | emerging | 1 | 5 | 62.82% |
| MiniMax-H3 | emerging | 1 | 6 | 56.58% |
| Ornith-1.5 | emerging | 1 | 5 | 51.17% |
| @ai-sdk/provider | emerging | 1 | 2 | 50.13% |
| Qwen3.8-27B-DFlash2 | emerging | 1 | 3 | 49.17% |
| libnghttp3 | emerging | 1 | 2 | 41.27% |
| Qwen3.8-27B-Uncensored-MLX | emerging | 1 | 2 | 40.47% |
| MISRA | emerging | 1 | 2 | 24.67% |

## 来源覆盖

| 来源 | 状态 | 证据 | 请求 | 缓存命中 | 说明 |
| --- | --- | ---: | ---: | ---: | --- |
| cnblogs | 成功 | 20 | 1 | 1 | — |
| crates | 成功 | 50 | 1 | 1 | — |
| csdn | 失败 | 0 | 2 | 0 | RuntimeError: source request returned HTTP 521 |
| devto | 成功 | 150 | 3 | 3 | — |
| gitee | 失败 | 0 | 1 | 0 | RuntimeError: source request returned HTTP 405 |
| github | 成功 | 50 | 3 | 3 | — |
| gitlab | 成功 | 150 | 3 | 3 | — |
| hackernews | 成功 | 50 | 52 | 52 | — |
| homebrew | 成功 | 50 | 1 | 1 | — |
| huggingface | 成功 | 100 | 2 | 2 | — |
| juejin | 成功 | 60 | 3 | 0 | — |
| lobsters | 成功 | 37 | 2 | 2 | — |
| npm | 成功 | 250 | 5 | 5 | — |
| pypi | 成功 | 50 | 1 | 1 | Release novelty only; down-weighted until independent adoption evidence exists |
| reddit | 失败 | 0 | 4 | 0 | RuntimeError: source request returned HTTP 403 |
| stackoverflow | 成功 | 50 | 1 | 1 | — |
| v2ex | 成功 | 40 | 4 | 4 | — |

## 全部实际确认主题

| 主题 | 领域 | 来源 | 生命周期 | 置信度 | 证据 | 独立事件 | 发现方式 |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| Agent Interoperability and Orchestration | AI / 大模型 | cnblogs, devto, github, hackernews, huggingface, juejin, npm, pypi, v2ex | established | 100.00% | 79 | 76 | 既有主题 |
| Frontend Application Architecture | 前端 / JavaScript | devto, gitlab, huggingface, juejin, lobsters, npm, v2ex | established | 99.94% | 47 | 40 | 既有主题 |
| Large Language Models | AI / 大模型 | devto, github, hackernews, huggingface, juejin, npm, v2ex | established | 99.17% | 27 | 25 | 模型动态确认 |
| Model Context Protocol (MCP) | Agent / 编排 | devto, github, huggingface, npm, pypi | established | 96.95% | 32 | 29 | 模型动态确认 |
| AI-Assisted Software Development | 跨领域 / 暂未归类 | devto, github, homebrew, juejin, npm, pypi, v2ex | established | 92.77% | 14 | 13 | 既有主题 |
| Relational Databases | data engineering | devto, hackernews, juejin, npm, stackoverflow, v2ex | established | 89.37% | 18 | 18 | 模型动态确认 |
| Rust Systems Engineering | 系统 / Rust / C++ | crates, github, lobsters | established | 87.44% | 12 | 11 | 既有主题 |
| LLM Inference Infrastructure | AI / 大模型 | cnblogs, devto, github, hackernews, huggingface, npm, pypi | established | 85.74% | 12 | 12 | 既有主题 |
| Shell Automation | developer tooling | github, juejin, stackoverflow | established | 84.38% | 8 | 6 | 模型动态确认 |
| Container Deployment | 云原生 / 基础设施 | gitlab, hackernews, huggingface, npm | established | 75.32% | 11 | 10 | 模型动态确认 |
| Retrieval-Augmented Systems | AI / 大模型 | devto, juejin, npm | rising | 75.01% | 10 | 10 | 既有主题 |
| TanStack Devtools | 前端架构 | npm | emerging | 71.21% | 5 | 5 | 模型动态确认 |
| OpenAI Agents SDK | Agent / 编排 | juejin, npm, v2ex | rising | 70.67% | 4 | 4 | 模型动态确认 |
| Modern Observability | 云原生 / 基础设施 | github, npm, pypi | rising | 70.03% | 5 | 5 | 既有主题 |
| thiserror | 系统 / Rust / C++ | crates | discovered | 68.60% | 1 | 1 | 模型动态确认 |
| Qwen3.8-27B | AI / 大模型 | huggingface | emerging | 68.40% | 7 | 7 | 模型动态确认 |
| ai-job-search | AI Tools | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/amazon-bedrock | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/anthropic | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/azure | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/gateway | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/google | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/google-vertex | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/groq | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/openai | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/openai-compatible | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/react | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @ai-sdk/xai | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @anthropic-ai/claude-agent-sdk | AI 编程 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| awesome-gpt-image-2 | JavaScript | github | discovered | 66.50% | 2 | 1 | 模型动态确认 |
| better-auth | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| better-sqlite3 | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| bitflags | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| block-buffer | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Stagehand | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| bytes | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| cfg-if | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| CMake | Build System | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Convex | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| cpufeatures | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| crypto-common | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| csprng | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Dexie.js | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| digest (Rust crate) | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| DOMPurify | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Drizzle Kit | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| pi-ai | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @earendil-works/pi-coding-agent | AI 编程 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @electric-sql/pglite-socket | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @electric-sql/pglite-tools | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| eslint-plugin-security | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| FFmpeg | Multimedia | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Firebase Admin SDK for Node.js | cybersecurity | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Firebase JavaScript Library | cybersecurity | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Fontconfig | System Utilities | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| gcc | 跨领域 / 暂未归类 | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| getrandom | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| gettext | 跨领域 / 暂未归类 | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| gh | 跨领域 / 暂未归类 | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| git | 跨领域 / 暂未归类 | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| go | Programming Language | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @hapi/mimos | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| HarfBuzz | System Libraries | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| hashbrown | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| indexmap | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| itoa | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| jpeg-turbo | 跨领域 / 暂未归类 | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| json-c | system programming | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Kimi-K3 | AI / 大模型 | huggingface | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @langchain/core | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @langchain/openai | AI / 大模型 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| libc | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| libngtcp2 | Networking | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| libpng | Graphics | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @libsql/client | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @libsql/core | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @libsql/hrana-client | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Lighthouse | 云原生 / 基础设施 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| linux-raw-sys | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| LMDB | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| log | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| lowdb | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| memchr | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| mio | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Model Context Protocol (MCP) | AI agents | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Modular Platform | Mojo | github | discovered | 66.50% | 2 | 1 | 模型动态确认 |
| MoneyPrinterTurbo | AI / 大模型 | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Mongoose | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| mssql | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @neondatabase/serverless | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @noble/hashes | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @nodable/entities | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Node.js | JavaScript | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| openhuman | Agent / 编排 | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| OpenLogi | Rust 系统工程 | github | discovered | 66.50% | 2 | 1 | 模型动态确认 |
| otplib | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| pg | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| pg-pool | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| ponytail | Agent / 编排 | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| postgres.js | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Prisma CLI | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Prisma Client | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| proc-macro2 | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| public-apis | Python | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| quote | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF | AI / 大模型 | huggingface | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rand | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rand_chacha | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rand_core | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rate-limiter-flexible | cybersecurity | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| react-inspector | 前端 / JavaScript | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| redis-parser | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| regex-automata | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| regex | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| regex-syntax | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rehype-harden | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| reverse-skill | 安全 | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rrweb | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rrweb-snapshot | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @rrweb/types | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @rrweb/utils | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| rustix | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| safe-buffer | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| secure-json-parse | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| Sequelize | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| serde | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| serde_core | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| serde_derive | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| serde_json | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| sha2 | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| smallvec | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| sql.js | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| SQLite | database | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| sqlite3 | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| SSRI | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| syn | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @tanstack/devtools-bundler-core | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @tanstack/devtools-event-client | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @tanstack/devtools-ui | developer tooling | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @tanstack/react-devtools | 前端 / JavaScript | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| tedious | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| TencentDB Agent Memory | Agent / 编排 | github | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| thiserror-impl | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| tuf-js | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @tufjs/models | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| umzug | data engineering | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| unicode-ident | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @upstash/redis | cloud infrastructure | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @vercel/detect-agent | Agent / 编排 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| vite-plugin-vue-inspector | 前端架构 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| vite-plugin-vue-tracer | 前端架构 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| windows_i686_msvc | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| windows-sys | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| windows-targets | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| winnow | Rust 系统工程 | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| xss | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| zerocopy | 系统 / Rust / C++ | crates | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| zstd | compression | homebrew | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| zxcvbn | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| @zxcvbn-ts/core | 安全 | npm | discovered | 66.50% | 1 | 1 | 模型动态确认 |
| DeepSeek Harness | 前端架构 | juejin | emerging | 65.88% | 4 | 4 | 模型动态确认 |
| Platform Engineering and GitOps | 云原生 / 基础设施 | npm | emerging | 65.61% | 8 | 8 | 既有主题 |
| Cloud Infrastructure | cloud infrastructure | npm | emerging | 65.61% | 8 | 8 | 模型动态确认 |
| tokenx | AI / 大模型 | npm | discovered | 64.40% | 1 | 1 | 模型动态确认 |
| ai-agent-book | Agent / 编排 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| ai-engineering-from-scratch | Python | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| AI-For-Beginners | Jupyter Notebook | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @ai-sdk/ui-utils | AI / 大模型 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @assistant-ui/core | AI / 大模型 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| autocfg | 系统 / Rust / C++ | crates | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| awesome-llm-apps | Agent / 编排 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| awscli | 跨领域 / 暂未归类 | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| base64 | 系统 / Rust / C++ | crates | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| Buzz | Rust 系统工程 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| claude-obsidian | AI / 大模型 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| DeepSeek-V4-Flash-0731 | AI / 大模型 | huggingface | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| ego-lite | JavaScript | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| expat | Homebrew | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @expo/devtools | 前端 / JavaScript | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| express-rate-limit | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| fake-indexeddb | data engineering | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @fastify/helmet | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| glib | C Library | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| gmp | Mathematics | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| heck | 系统 / Rust / C++ | crates | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| hister | Go | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| i-have-adhd | Agent / 编排 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| icu4c@78 | 跨领域 / 暂未归类 | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @inngest/ai | AI / 大模型 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @intlify/devtools-types | developer tooling | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| is-safe-filename | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| is-unsafe | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| isomorphic-dompurify | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| itertools | 系统 / Rust / C++ | crates | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| jcode | Rust 系统工程 | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @json-render/core | AI / 大模型 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| level-supports | data engineering | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| LTX-2.5 | Generative AI | huggingface | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| lz4 | Compression | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| marin | Machine Learning | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @microsoft/teams.api | AI / 大模型 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| mime-db | data engineering | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| Needle | AI/ML | github | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| @openclaw/fs-safe | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| OpenZeppelin Contracts | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| oxlint-plugin-react-doctor | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| pkgconf | build-tools | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| poppler | document-processing | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| Python 3.14 | Python | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| Qwen-Fixed-Chat-Templates | 系统 / Rust / C++ | huggingface | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| ripgrep | developer tooling | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| simdjson | 跨领域 / 暂未归类 | homebrew | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| speedline-core | developer tooling | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| strict-url-sanitise | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| super-regex | 安全 | npm | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| windows_aarch64_msvc | 系统 / Rust / C++ | crates | discovered | 63.00% | 1 | 1 | 模型动态确认 |
| Qwen3.8-27B-DFlash2-GGUF | 系统 / Rust / C++ | huggingface | emerging | 62.82% | 5 | 5 | 模型动态确认 |
| t3code | JavaScript | github | discovered | 59.50% | 1 | 1 | 模型动态确认 |
| MiniMax-H3 | Multimodal Generation | huggingface | emerging | 56.58% | 6 | 5 | 模型动态确认 |
| Ornith-1.5 | Multimodal LLM | huggingface | emerging | 51.17% | 5 | 3 | 模型动态确认 |
| GPU Acceleration | AI / 大模型 | cnblogs, huggingface, v2ex | emerging | 50.27% | 3 | 3 | 模型动态确认 |
| @ai-sdk/provider | AI / 大模型 | npm | emerging | 50.13% | 2 | 2 | 模型动态确认 |
| Qwen3.8-27B-DFlash2 | AI / 大模型 | huggingface | emerging | 49.17% | 3 | 3 | 模型动态确认 |
| omlx | AI infrastructure | devto, github | emerging | 41.33% | 2 | 2 | 模型动态确认 |
| libnghttp3 | Networking | homebrew | emerging | 41.27% | 2 | 2 | 模型动态确认 |
| Qwen3.8-27B-Uncensored-MLX | AI / 大模型 | huggingface | emerging | 40.47% | 2 | 2 | 模型动态确认 |
| once_cell | Rust 系统工程 | crates, lobsters | emerging | 34.88% | 2 | 2 | 模型动态确认 |
| MISRA | coding standards | stackoverflow | emerging | 24.67% | 2 | 2 | 模型动态确认 |

## 代表主题与可复核来源


### Agent Interoperability and Orchestration

Agent 系统工程

- cnblogs：[学习 Agent Harness，强烈推荐读这个开源项目：腾讯 WorkBuddy 的开源复刻版 OpenWorkBuddy - 大道无形1998](https://www.cnblogs.com/catuncle/p/22681240)
- devto：[I Stopped Trusting AI Agents With Tools. So I Built a Gatekeeper.](https://dev.to/debashish_ghosal/i-stopped-trusting-ai-agents-with-tools-so-i-built-a-gatekeeper-26fb)
- devto：[Dev Opportunity Radar #13: a16z Alpha, a $740K Hackathon, and an AI Agent Competition](https://dev.to/devengers/dev-opportunity-radar-13-a16z-alpha-a-740k-hackathon-and-an-ai-agent-competition-1l1i)
- devto：[Mix and Match: One Agent, Three Clouds, One Protocol](https://dev.to/gde/mix-and-match-one-agent-three-clouds-one-protocol-4e5l)

### Frontend Application Architecture

现代前端应用架构

- devto：[State Management in Front-end Web Development: Mutators](https://dev.to/abbeyperini/state-management-in-front-end-web-development-mutators-24gp)
- devto：[HTML is getting cool again: Meet the Invoker Commands API](https://dev.to/ale3oula/html-is-getting-cool-again-meet-the-invoker-commands-api-1367)
- devto：[Join our latest Frontend Challenge: Comfort Food Edition 🍲](https://dev.to/devteam/join-our-latest-frontend-challenge-comfort-food-edition-28a0)
- devto：[Ichiraku Ramen — A Cozy Japanese Restaurant Landing Page 🍜🌸](https://dev.to/gamya_m/ichiraku-ramen-a-cozy-japanese-restaurant-landing-page-3pb8)

### Large Language Models

A broad technology category encompassing large-scale neural network models for natural language processing, including specific model families like Qwen and DeepSeek, as well as associated tools and frameworks.

- devto：[The Model Scored 30%. The Harness Scored 100%. Which One Did You Benchmark?](https://dev.to/p0rt/the-model-scored-30-the-harness-scored-100-which-one-did-you-benchmark-3mp4)
- devto：[The "AI" Badge Doesn't Measure What You Think It Does](https://dev.to/pascal_cescato_692b7a8a20/the-ai-badge-doesnt-measure-what-you-think-it-does-3ne9)
- devto：[The End of Undetectable AI Text? Claude’s New Watermark Explained](https://dev.to/sylwia-lask/the-end-of-undetectable-ai-text-claudes-new-watermark-explained-45g2)
- devto：[What's Next for AI?](https://dev.to/sylwia-lask/whats-next-for-ai-219i)

### Model Context Protocol (MCP)

A protocol for connecting AI agents to external tools and data sources, enabling interoperability between LLMs and various infrastructure components like HTTP services, caches, and logging systems.

- devto：[Mix and Match: One Agent, Three Clouds, One Protocol](https://dev.to/gde/mix-and-match-one-agent-three-clouds-one-protocol-4e5l)
- devto：[Skills vs MCP: How AI tools have evolved](https://dev.to/googleai/skills-vs-mcp-how-ai-tools-have-evolved-3pmk)
- devto：[I built an MCP memory server for one user (me, for six weeks)](https://dev.to/heinrichneb/i-built-an-mcp-memory-server-for-one-user-me-for-six-weeks-30fh)
- devto：[Is This How We'll Build Websites Soon? (webMCP Live Demo 🚀)](https://dev.to/sylwia-lask/is-this-how-well-build-websites-soon-webmcp-live-demo--2e33)

### AI-Assisted Software Development

AI 辅助软件开发

- devto：[my ai coding session burns more power than the average nigerian gets all day.](https://dev.to/dannwaneri/my-ai-coding-session-burns-more-power-than-the-average-nigerian-gets-all-day-3l87)
- devto：[Your agent isn't reckless. It just can't see the blast radius.](https://dev.to/rabih_jabr_29/your-agent-isnt-reckless-it-just-cant-see-the-blast-radius-1lkj)
- github：[openai/codex](https://github.com/openai/codex)
- homebrew：[anomalyco/tap/opencode](https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api/formula/anomalyco%2Ftap%2Fopencode.json)

### Relational Databases

A technology domain encompassing relational database systems, query builders, and related tooling such as PostgreSQL parsers, in-memory mocks, and ORM integrations.

- devto：[How ChatGPT Serves 900 Million Users at a Time](https://dev.to/lovestaco/how-chatgpt-serves-900-million-users-at-a-time-64h)
- hackernews：[MySQL CDC to BigQuery: what periodic syncs miss, and how binlog avoids it](https://www.erathos.com/en/blog/mysql-cdc-to-bigquery)
- juejin：[备份完不算完，先还原到临时库验一遍](https://juejin.cn/post/7676421042796412968)
- npm：[@electric-sql/pglite](https://www.npmjs.com/package/@electric-sql/pglite)

### Rust Systems Engineering

Rust 系统工程

- crates：[hashbrown](https://crates.io/crates/hashbrown)
- crates：[indexmap](https://crates.io/crates/indexmap)
- crates：[once_cell](https://crates.io/crates/once_cell)
- crates：[proc-macro2](https://crates.io/crates/proc-macro2)

### LLM Inference Infrastructure

LLM 推理服务

- cnblogs：[Python 原生封装 Llama.cpp 大模型推理接口 - lyshark](https://www.cnblogs.com/LyShark/p/22674531)
- cnblogs：[61 亿次请求背后：LLM Serving 的 Cache 与调度难题 - 小七-七牛开发者](https://www.cnblogs.com/Qiniu-developer/p/22676127)
- devto：[A Wider Computer, Not a Bigger One: Modeling AI Inference Across Millions of Homes](https://dev.to/copyleftdev/a-wider-computer-not-a-bigger-one-modeling-ai-inference-across-millions-of-homes-5cmo)
- github：[jundot/omlx](https://github.com/jundot/omlx)

### Shell Automation

A technology topic covering shell scripting, automation tools, and Unix/Linux command-line utilities. Evidence includes specific projects like basecamp/omarchy (a modern Linux configuration) and mattpocock/skills, as well as technical discussions on Shell arrays, mapfile, and text processing with bash, awk, and sed.

- github：[basecamp/omarchy](https://github.com/basecamp/omarchy)
- github：[mattpocock/skills](https://github.com/mattpocock/skills)
- juejin：[「速通Shell」Shell 数组、关联数组与 mapfile](https://juejin.cn/post/7675181079705649206)
- juejin：[「速通Shell」Shell编程的错误处理与日志](https://juejin.cn/post/7675540232994783251)

### Container Deployment

A technology theme encompassing the deployment, management, and runtime of containers. Evidence includes self-hosted data center solutions using Docker and Ansible (HomelabOS), container security scanning tools (Snyk), and lightweight container runtimes (Kern).

- gitlab：[NickBusey/HomelabOS](https://gitlab.com/NickBusey/HomelabOS)
- hackernews：[Show HN: Kern – container and resource runtime in a 1.5 MB binary, no daemon](https://github.com/getkern/kern)
- huggingface：[DontPlanToEnd/UGI-Leaderboard](https://huggingface.co/spaces/DontPlanToEnd/UGI-Leaderboard)
- huggingface：[FINAL-Bench/leadboard](https://huggingface.co/spaces/FINAL-Bench/leadboard)

### Retrieval-Augmented Systems

检索增强系统

- devto：[I Almost Shipped a RAG Assistant That Lied About APIs That Don't Exist](https://dev.to/dannwaneri/i-almost-shipped-a-rag-assistant-that-lied-about-apis-that-dont-exist-3426)
- devto：[The Retrieval Checklist I Wish I'd Had Before Shipping RAG](https://dev.to/james_anderson_h/the-retrieval-checklist-i-wish-id-had-before-shipping-rag-2j5a)
- devto：[Designing a Reasoning Ledger Record](https://dev.to/kenwalger/designing-a-reasoning-ledger-record-22eo)
- devto：[The Reasoning Ledger: Remembering Decisions, Not Just Data](https://dev.to/kenwalger/the-reasoning-ledger-remembering-decisions-not-just-data-56gm)

### TanStack Devtools

A set of tools and packages for building advanced developer tools for frontend applications, including utilities, event bus, client, and Vite plugin integration.

- npm：[@tanstack/devtools](https://www.npmjs.com/package/@tanstack/devtools)
- npm：[@tanstack/devtools-client](https://www.npmjs.com/package/@tanstack/devtools-client)
- npm：[@tanstack/devtools-event-bus](https://www.npmjs.com/package/@tanstack/devtools-event-bus)
- npm：[@tanstack/devtools-utils](https://www.npmjs.com/package/@tanstack/devtools-utils)

当前仍是单来源或早期观察，不代表独立市场需求。

### OpenAI Agents SDK

A lightweight yet powerful framework for building multi-agent workflows, including core packages like @openai/agents-core.

- juejin：[智谱GLM-5.3+ZCode Agent，真实项目第一手实测！](https://juejin.cn/post/7675615031892656174)
- npm：[@openai/agents](https://www.npmjs.com/package/@openai/agents)
- npm：[@openai/agents-core](https://www.npmjs.com/package/@openai/agents-core)
- v2ex：[那种电商客服智能体，设计师智能体，是如何实现的](https://www.v2ex.com/t/1237141)

### Modern Observability

现代可观测性

- github：[PostHog/posthog](https://github.com/PostHog/posthog)
- npm：[@ai-sdk/otel](https://www.npmjs.com/package/@ai-sdk/otel)
- npm：[@posthog/ai](https://www.npmjs.com/package/@posthog/ai)
- npm：[@tanstack/ai-event-client](https://www.npmjs.com/package/@tanstack/ai-event-client)

### Qwen3.8-27B

A 27-billion parameter multimodal large language model from the Qwen series, supporting image-text-to-text tasks, reasoning, and function calling. It is available in various formats including safetensors, GGUF, and quantized versions (NVFP4), with Apache-2.0 licensing.

- huggingface：[orcarouter/Qwen3.8-27B-Uncensored](https://huggingface.co/orcarouter/Qwen3.8-27B-Uncensored)
- huggingface：[Qwen/Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B)
- huggingface：[Qwen/Qwen3.8-27B-FP8](https://huggingface.co/Qwen/Qwen3.8-27B-FP8)
- huggingface：[apathy-exe/Qwen3.8-27B](https://huggingface.co/spaces/apathy-exe/Qwen3.8-27B)

当前仍是单来源或早期观察，不代表独立市场需求。

### @anthropic-ai/claude-agent-sdk

An SDK for building AI agents with Claude Code's capabilities, allowing programmatic interaction with Claude to build autonomous agents that can understand codebases, edit files, and execute workflows.

- npm：[@anthropic-ai/claude-agent-sdk](https://www.npmjs.com/package/@anthropic-ai/claude-agent-sdk)

当前仍是单来源或早期观察，不代表独立市场需求。

### digest (Rust crate)

A Rust crate providing traits for cryptographic hash functions and message authentication codes.

- crates：[digest](https://crates.io/crates/digest)

当前仍是单来源或早期观察，不代表独立市场需求。

### @earendil-works/pi-coding-agent

A coding agent CLI with read, bash, edit, write tools and session management for AI-assisted development.

- npm：[@earendil-works/pi-coding-agent](https://www.npmjs.com/package/@earendil-works/pi-coding-agent)

当前仍是单来源或早期观察，不代表独立市场需求。

### eslint-plugin-security

An ESLint plugin providing security rules for Node.js applications to detect potential vulnerabilities during static analysis.

- npm：[eslint-plugin-security](https://www.npmjs.com/package/eslint-plugin-security)

当前仍是单来源或早期观察，不代表独立市场需求。

### hashbrown

A Rust crate that is a port of Google's SwissTable hash map, used for high-performance data structures.

- crates：[hashbrown](https://crates.io/crates/hashbrown)

当前仍是单来源或早期观察，不代表独立市场需求。

### @neondatabase/serverless

A Node.js package providing node-postgres compatibility for serverless environments, specifically designed to work with Neon's serverless Postgres database.

- npm：[@neondatabase/serverless](https://www.npmjs.com/package/@neondatabase/serverless)

当前仍是单来源或早期观察，不代表独立市场需求。

### OpenLogi

A native, local-first alternative to Logitech Options+ written in Rust, allowing users to remap buttons, DPI, and SmartShift over HID++ without accounts or telemetry.

- github：[AprilNEA/OpenLogi](https://github.com/AprilNEA/OpenLogi)

当前仍是单来源或早期观察，不代表独立市场需求。

### Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF

A specific GGUF quantized variant of the Qwen3.8-27B model, modified by HauhauCS to be uncensored and optimized for Aggressive MTP (Multi-Token Prediction) speculative decoding.

- huggingface：[HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF](https://huggingface.co/HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF)

当前仍是单来源或早期观察，不代表独立市场需求。

### regex-syntax

A Rust crate that provides a parser for regular expression syntax.

- crates：[regex-syntax](https://crates.io/crates/regex-syntax)

当前仍是单来源或早期观察，不代表独立市场需求。

### rustix

Safe Rust bindings to POSIX/Unix/Linux/Winsock-like syscalls for systems programming.

- crates：[rustix](https://crates.io/crates/rustix)

当前仍是单来源或早期观察，不代表独立市场需求。

### syn

A Rust crate that serves as a parser for Rust source code, commonly used in procedural macro development.

- crates：[syn](https://crates.io/crates/syn)

当前仍是单来源或早期观察，不代表独立市场需求。

### @tanstack/devtools-bundler-core

Framework-agnostic core shared by TanStack devtools bundler plugins.

- npm：[@tanstack/devtools-bundler-core](https://www.npmjs.com/package/@tanstack/devtools-bundler-core)

当前仍是单来源或早期观察，不代表独立市场需求。

### @tanstack/devtools-event-client

Lightweight event client for the TanStack Devtools event bus.

- npm：[@tanstack/devtools-event-client](https://www.npmjs.com/package/@tanstack/devtools-event-client)

当前仍是单来源或早期观察，不代表独立市场需求。

## 六个真实岗位的影响

岗位来自现有开发数据库，并通过只读事务查询；本轮没有写入、覆盖或发布岗位画像。

| 实际岗位 | 命中数 | 能力与相关度 | 通过候选门槛 |
| --- | ---: | --- | --- |
| AI Agent 研发工程师(视频创作方向) | 2 | Agent 系统工程 97.40%；AI 辅助软件开发 63.33% | Agent 系统工程 |
| Java开发工程师：Agent / RAG | 5 | 服务可观测性 89.20%；Agent 工具与服务集成 88.95%；Agent 工具与服务集成 88.64%；LLM 服务集成 82.97%；向量检索服务集成 82.80% | Agent 工具与服务集成；服务可观测性；向量检索服务集成 |
| Java开发工程师：ERP / CRUD | 0 | 无 | 无 |
| 前端开发工程师 | 1 | 现代前端应用架构 94.14% | 现代前端应用架构 |
| 大模型Infra工程师 | 1 | 模型服务与推理运维 91.62% | 模型服务与推理运维 |
| 运维研发工程师 | 2 | 平台工程与 GitOps 93.31%；平台工程与 GitOps 93.31% | 无 |

## 模型、性能与结果边界

- 模型：qwen3.8-27b；真实请求 88 次，总用量 235515 tokens；归纳耗时 341.247 秒，总耗时 349.000 秒。
- 公开来源首先通过真实网络采集 83 次；正式模型扫描复用刚采集的真实响应缓存 79 次，并额外发起 10 次网络请求。
- 已观察但未确认的候选保留状态：{'noise': 60, 'pending': 630, 'promoted': 402}。
- discovered 生命周期仅表示可信项目、软件包或模型值得持续观察，不表示成熟趋势，也不会自动发布岗位能力。
- publishable 仅表示候选门槛通过，不代表岗位画像已经实际写入或发布。
- 没有独立招聘网站、跨公司岗位或市场需求证据，不能把开发者生态热度解释为真实招聘增长。
- 失败来源：csdn, gitee, reddit；真实扫描状态为 partial。
- 模型降级错误：无。
- 后端完整测试：2343 passed, 35 skipped, 7 warnings。
- 本地隔离 PostgreSQL 集成测试：3 passed。

## 完整可复核产物

- 扫描结果、全部主题与来源证据：/tmp/artifex-open-world-wide-final-scan-20260826.json
- 六个真实岗位的技能、职责、场景与候选影响：/tmp/artifex-open-world-wide-final-job-effects-20260826.json

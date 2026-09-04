# ARTIFEX 日志持久化设计

## 1. 目标

ARTIFEX 后端使用 Loguru 作为统一日志出口，并通过 `InterceptHandler`
接管 Uvicorn、SQLAlchemy 和其他使用 Python 标准 `logging` 的第三方库。
本方案在保持原有控制台格式和调用方式不变的前提下，增加可配置的滚动文件
持久化。

本次设计解决以下问题：

- 本地或单机运行时，终端关闭后仍能查询历史日志。
- 限制单个日志文件和历史日志占用的磁盘空间。
- 保留控制台输出，兼容 `docker logs` 和后续集中式日志采集。
- 应用正常退出前刷新异步日志队列。
- 使用环境变量切换日志级别和文件策略，不在业务代码中硬编码部署差异。

业务审计日志仍由 PostgreSQL `audit_logs` 表负责。运行日志文件不能替代业务
审计记录。

## 2. 设计依据

- [Loguru 官方文档](https://loguru.readthedocs.io/en/stable/api/logger.html)
  提供文件 sink、`rotation`、`retention`、`compression` 和 `enqueue`。
- [Uvicorn 官方日志配置](https://www.uvicorn.org/settings/#logging)
  将访问日志和服务日志建立在 Python `logging` 之上，现有
  `InterceptHandler` 可以继续统一接管。
- [Docker 官方日志文档](https://docs.docker.com/engine/logging/)
  建议容器应用保留标准输出，由 logging driver 或日志平台采集。
- [Twelve-Factor App 日志原则](https://www.12factor.net/logs)
  将标准输出视为事件流，由执行环境负责集中路由和长期归档。
- [Python Logging Cookbook](https://docs.python.org/3/howto/logging-cookbook.html#logging-to-a-single-file-from-multiple-processes)
  指出多个进程直接写同一个日志文件存在竞争风险。

因此 ARTIFEX 不把日志改成“只写文件”，而是采用控制台与可选文件双 sink。

## 3. 数据流

```text
应用 Loguru 日志 ───────────────┐
Uvicorn / 标准 logging 日志 ────┼─> Loguru
第三方库 logging 日志 ──────────┘     │
                                      ├─> stderr
                                      └─> runtime/logs/artifex.log
```

两个 sink 使用相同的时间、级别、模块、函数、行号和消息格式。文件 sink
显式关闭 ANSI 颜色，编码固定为 UTF-8。

## 4. 默认策略

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| `ARTIFEX_LOG_LEVEL` | `INFO` | 控制台、文件和标准 logging 的最低级别 |
| `ARTIFEX_LOG_FILE_ENABLED` | `true` | 是否启用文件持久化 |
| `ARTIFEX_LOG_FILE_PATH` | `runtime/logs/artifex.log` | 当前日志文件 |
| `ARTIFEX_LOG_ROTATION` | `100 MB` | 单文件达到该大小后轮转 |
| `ARTIFEX_LOG_RETENTION` | `30 days` | 历史文件保留时间 |
| `ARTIFEX_LOG_COMPRESSION` | `zip` | 轮转文件压缩格式 |
| `ARTIFEX_LOG_ENQUEUE` | `true` | 使用队列降低日志 I/O 对业务协程的阻塞 |

支持的日志级别为 `DEBUG`、`INFO`、`WARNING`、`ERROR` 和 `CRITICAL`。
支持的压缩格式为 Loguru 原生支持的 `gz`、`bz2`、`xz`、`lzma`、`tar`、
`tar.gz`、`tar.bz2`、`tar.xz` 和 `zip`。

日志目录在启动时自动创建。目录无法创建或文件 sink 配置无效时，应用启动
失败，使“已经启用持久化但实际没有落盘”的问题能够被部署系统及时发现。

## 5. 部署建议

### 本地开发和单机服务

保持默认配置即可。日志写入相对于后端工作目录的
`runtime/logs/artifex.log`，历史日志自动轮转、压缩和清理。

### Docker 单实例

控制台和文件可以同时启用。仓库根目录的 `compose.yaml` 已把
`artifex-runtime` 卷挂载在 `/opt/artifex/runtime`，因此 `runtime/logs/`
中的日志文件在容器重建后继续存在。自行另起容器时若要求日志文件持久化，
也必须把 `/opt/artifex/runtime/logs` 挂载为宿主机目录或持久卷，否则文件
只存在于容器可写层。

### Docker、Kubernetes 或多进程部署

推荐设置：

```dotenv
ARTIFEX_LOG_FILE_ENABLED=false
```

让所有进程只写 `stderr`，再由 Docker logging driver、Fluent Bit、Promtail
或其他采集器统一完成轮转和长期存储。不要让多个 Uvicorn worker 直接轮转
同一个文件。

## 6. 安全与运维约束

- `diagnose=False`，异常日志不展开局部变量，降低凭据泄露风险。
- 不记录 API Key、数据库密码、Authorization Header、Cookie 和完整请求体。
- `runtime/logs/` 已加入 Git 忽略规则，日志文件不得提交。
- 需要根据实际磁盘容量调整轮转和保留策略，并监控磁盘使用率。
- `logger.complete()` 在应用关闭阶段刷新启用了 `enqueue` 的日志。
- 文件持久化只提供节点级排障能力；跨节点检索、告警和长期归档仍需要集中式
  日志平台。

## 7. 后续演进

本次范围不改变 API 契约。后续可独立实现：

1. 请求中间件统一生成或接收 `request_id`。
2. 将 `request_id` 同时绑定到访问日志、业务日志、API 响应和审计日志。
3. 增加 JSON 格式 sink，供 Loki、Elasticsearch 或 OpenTelemetry 采集。
4. 增加敏感字段过滤器和错误日志告警。

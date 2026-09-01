# ARTIFEX 三机 Docker 部署

本目录把单机 `compose.yaml` 拆成三个彼此独立的 Compose 项目，不依赖 Swarm：

| 节点 | 示例内网地址 | Compose | 服务 |
| --- | --- | --- | --- |
| 应用节点 | `10.0.0.11` | `app/compose.yaml` | Migration、Backend、Frontend、唯一一套内嵌 Worker |
| 数据节点 | `10.0.0.12` | `data/compose.yaml` | PostgreSQL、Neo4j、Qdrant |
| 模型节点 | `10.0.0.13` | `model/compose.yaml` | BGE-M3 Embedding；可选 Reranker |

示例地址必须替换为三台服务器的真实固定内网 IP 或私有 DNS。三个 Compose 项目各自
管理本机网络和命名卷；跨主机调用使用显式内网地址，因此没有伪造跨主机
`depends_on`。单机开发仍使用仓库根目录的 `compose.yaml`。

## 部署前提

- 三台机器时间同步，Docker Engine 与 Docker Compose v2 可用；
- 默认模型镜像面向 Linux x86_64，ARM64/GPU 必须换成匹配镜像；
- 应用节点能访问数据节点 `5432/7687/6333/6334` 和模型节点 `8080`；
- 数据、模型端口仅在内网绑定，并通过主机防火墙只允许应用节点访问；
- 只有应用入口的 TLS 反向代理对公网开放 `443`；
- `configs/llm.json` 使用真实远程 LLM 配置，禁止提交；
- 数据节点准备 SSD 和异机备份位置。

环境文件中的三组凭据必须成对一致：

| 数据节点 | 应用节点 |
| --- | --- |
| `ARTIFEX_POSTGRES_PASSWORD` | `ARTIFEX_POSTGRES_PASSWORD` |
| `ARTIFEX_NEO4J_PASSWORD` | `ARTIFEX_NEO4J_PASSWORD` |
| `ARTIFEX_QDRANT_API_KEY` | `ARTIFEX_QDRANT_API_KEY` |

| 模型节点 | 应用节点 |
| --- | --- |
| `ARTIFEX_EMBEDDING_API_KEY` | `ARTIFEX_EMBEDDING_API_KEY` |
| `ARTIFEX_RERANK_API_KEY` | `ARTIFEX_EVIDENCE_RERANK_API_KEY` |

运行时 `.env` 已由仓库 `.gitignore` 排除。使用长随机值并设置文件权限：

```bash
chmod 600 .env
```

Qdrant 和 TEI 都启用了请求 API Key，但当前模板仍使用内网明文协议。它们只能运行在
可信私网和严格防火墙内；跨不可信网络时应在服务前增加 TLS/mTLS 或 WireGuard。

## 1. 启动数据节点

在数据节点的仓库中执行：

```bash
cd deployments/docker/multi-host/data
cp .env.example .env
# 修改本机内网 IP、三个随机凭据和资源参数
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d
docker compose --env-file .env ps
```

只发布 PostgreSQL、Bolt 和 Qdrant API；Neo4j Browser 不对内网发布。生产备份至少包括
`pg_dump`、Neo4j dump、Qdrant snapshot，并保存到另一台机器或对象存储。该节点仍是
单点，三机拆分本身不等于高可用。

## 2. 启动模型节点

```bash
cd deployments/docker/multi-host/model
cp .env.example .env
# 修改本机内网 IP 和模型 API Key
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d embedding
docker compose --env-file .env ps embedding
```

首次启动需要下载固定 revision 的 BGE-M3 权重。2 核 4 GiB 模板将批 Token 上限限制
为 2048、并发请求限制为 8，并会截断更长输入；它只适合低并发试运行。模型节点升级
至至少 4 核 8 GiB 并压测后，可把 `ARTIFEX_EMBEDDING_MAX_BATCH_TOKENS` 调回 4096。

不要在同一台 2 核 4 GiB 机器启动 Reranker。资源升级并压测后才使用：

```bash
docker compose --env-file .env --profile rerank up -d reranker
```

## 3. 迁移并启动应用节点

应用节点需要完整仓库，因为它负责构建应用镜像和执行迁移：

```bash
cp configs/llm.example.json configs/llm.json
# 填写真实 LLM API Key
# Linux 主机上 backend/migration 以 UID/GID 10001 运行；保持 Secret 为 600，
# 但必须让容器用户成为文件属主。
sudo chown 10001:10001 configs/llm.json
sudo chmod 600 configs/llm.json
cd deployments/docker/multi-host/app
cp .env.example .env
# 修改数据/模型节点地址，并填入完全一致的凭据
docker compose --env-file .env config --quiet
docker compose --env-file .env build backend frontend
```

如果默认 PyPI 下载较慢，可把 `.env` 中的 `ARTIFEX_PYPI_INDEX_URL` 和
`ARTIFEX_PYPI_PACKAGE_BASE_URL` 成对改为同一个可信区域镜像；构建仍按锁文件哈希校验。

先确认数据和 Embedding 健康，再显式执行一次迁移。迁移同时覆盖 PostgreSQL Alembic、
LangGraph Checkpoint 和 Neo4j revision；失败时不得启动应用：

```bash
docker compose --env-file .env --profile migrate run --rm migration
```

迁移成功后启动应用：

```bash
docker compose --env-file .env up -d backend frontend
docker compose --env-file .env ps
curl --fail http://127.0.0.1:8080/api/v1/health
```

当前 2 核 4 GiB 模板只运行一个 Backend，并在其中启用唯一一套内嵌 Worker；默认把
任务/LLM/数据库操作并发分别限制为 `20/4/4`，PostgreSQL 连接池为 `10+5`，以覆盖
Dashboard 首屏请求和 Worker 短事务的并发。如果以后横向扩容 API，新增副本必须设置
`ARTIFEX_EMBEDDED_WORKERS_ENABLED=false`，否则会重复放大 Worker、数据库和外部 LLM
并发。Agent Worker 默认关闭。

首次空库启动会把 Owner 一次性引导凭据写入 `artifex-runtime` 卷，并向 backend 日志
打印一次。该文件和日志都属于敏感信息，应限制访问并尽快领取凭据。

## Rerank 切换

模型节点 Reranker 健康后，在应用节点 `.env` 中设置：

```dotenv
ARTIFEX_EVIDENCE_RERANK_ENABLED=true
```

然后只重建 Backend 和 Frontend：

```bash
docker compose --env-file .env up -d --force-recreate backend frontend
```

如果使用 SiliconFlow 的远程 Rerank，应用节点只填写 API 的版本根地址，协议和模型单独配置；
客户端会自动请求 `/rerank`：

```dotenv
ARTIFEX_EVIDENCE_RERANK_ENABLED=true
ARTIFEX_EVIDENCE_RERANK_PROTOCOL=siliconflow
ARTIFEX_EVIDENCE_RERANK_BASE_URL=https://api.siliconflow.cn/v1
ARTIFEX_EVIDENCE_RERANK_API_KEY=replace-with-siliconflow-key
ARTIFEX_RERANK_MODEL_ID=BAAI/bge-reranker-v2-m3
```

远程 Embedding 同理，`ARTIFEX_EMBEDDING_BASE_URL` 填 `https://api.siliconflow.cn/v1`，
模型填 `BAAI/bge-m3`；客户端会自动请求 `/embeddings`。开启远程 Embedding 后，若要让
人岗匹配使用语义召回，还需将 `ARTIFEX_MATCHING_SEMANTIC_RETRIEVAL_MODE` 设为 `active`。

## 停止与恢复

正常停止顺序为应用、模型、数据节点，且不删除命名卷：

```bash
docker compose --env-file .env down
```

不要在未完成并验证备份时使用 `down -v`。镜像归档也不包含 PostgreSQL、Neo4j、
Qdrant、上传文件或模型卷；恢复时必须分别恢复这些持久化资产，然后再执行 Migration
检查。

## 当前边界

- 这是三台固定节点的容量拆分，不提供 PostgreSQL、Neo4j、Qdrant 或模型服务 HA；
- Compose 不跨主机编排启动顺序，运维必须按“数据 → 模型 → 迁移 → 应用”执行；
- 2 核 4 GiB 模型节点属于受限试运行配置，不是 BGE-M3 的稳妥生产规格；
- 当前 Backend 同时承载 API 与唯一一套内嵌 Worker，尚无轻量独立 Worker 入口；
- Qdrant API Key 通过环境变量传入，TEI API Key 同理；Docker 管理权限即敏感权限。

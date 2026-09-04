# ARTIFEX Docker 打包与运行

> 第一次部署请按 [部署教程](tutorial.md) 逐步操作；本文是参数与原理的参考手册。

仓库根目录的 `compose.yaml` 打包并编排以下独立服务：

- `frontend`：Vite 构建产物与 Nginx，同源代理 `/api/` 到后端；
- `backend`：FastAPI、内嵌 Worker、Chromium 和业务运行时，不包含
  `FlagEmbedding`、Torch 或 CUDA；
- `embedding`：独立 Hugging Face Text Embeddings Inference（TEI）实例，加载
  `BAAI/bge-m3` 并向后端提供 OpenAI-compatible `/v1/embeddings`；
- `reranker`：可选的第二个 TEI 实例，通过 `rerank` profile 提供 `/rerank`；
- `lora-model`：可选的 vLLM 实例，通过 `compose.lora.yaml` 加载
  Qwen3.5-0.8B LoRA checkpoint-1600；
- `migration`：一次性执行 PostgreSQL Alembic、LangGraph Checkpoint 和 Neo4j migration；
- `postgres`：业务事实数据库；
- `neo4j`：由 PostgreSQL 重建的图谱投影；
- `qdrant`：向量检索存储。

数据库数据不进入应用镜像。PostgreSQL、Neo4j、Qdrant 和后端上传文件分别保存在
Docker 命名卷中；BGE-M3 与可选 Reranker 模型缓存在各自模型卷中；
`configs/llm.json` 作为只读 Secret 挂载。

模型运行时与 API 镜像相互隔离：默认 backend 安装不会解析或下载本地 ML extra。
只有显式执行 `uv sync --extra local-ml` 的非默认进程内部署才会安装
`FlagEmbedding/Torch/CUDA`。

LoRA 权重同样不进入应用镜像或 Git。需要本地岗位抽取时，使用独立的 vLLM 容器、
宿主机只读 adapter 挂载和专用 LLM profile；完整步骤见
[`local-lora-docker.md`](local-lora-docker.md)。

## 首次启动

从仓库根目录执行：

```bash
cp deployments/docker/.env.example deployments/docker/.env
cp configs/llm.example.json configs/llm.json
```

修改 `deployments/docker/.env` 中的 PostgreSQL、Neo4j 密码，并在
`configs/llm.json` 中填写真实的字面量 API Key。不要提交这两个文件。
Linux 主机上的 backend 和 migration 容器以 UID/GID `10001` 运行；若该 Secret
权限设为 `600`，还需执行 `sudo chown 10001:10001 configs/llm.json`，否则容器无法读取。
示例 LLM Key 只用于展示配置结构；未替换时后端会以 LLM 降级模式启动，基础
`/api/v1/health` 可用不代表各 LLM profile 已通过启动依赖检查，应同时查看 backend
启动日志中的 dependency health report。
如果目标网络访问 Debian 官方源很慢，可在 `.env` 中将两个 `ARTIFEX_DEBIAN_*_MIRROR`
构建参数改为可信的区域镜像；它们只影响 Chromium 系统依赖的镜像构建。
`ARTIFEX_PYPI_INDEX_URL` 与 `ARTIFEX_PYPI_PACKAGE_BASE_URL` 则控制 Python 依赖的索引
和包文件来源。锁文件中的哈希仍会校验下载内容；两个地址必须属于同一个可信镜像，
并保留与 PyPI 相同的 `/simple`、`/packages` 路径结构。

先检查最终 Compose 配置，再构建并启动：

```bash
docker compose --env-file deployments/docker/.env config --quiet
docker compose --env-file deployments/docker/.env build
docker compose --env-file deployments/docker/.env up -d
docker compose --env-file deployments/docker/.env ps
```

首次启动会下载固定 revision 的 BGE-M3 模型权重，模型服务健康后 backend 才会启动。
模型权重保存在 `embedding-models` 命名卷，后续重启不会重复下载。
默认把 TEI 的单批 Token 总量限制为 4096，并自动截断更长的单条输入；这是模型服务的
显式资源边界，可通过 `ARTIFEX_EMBEDDING_MAX_BATCH_TOKENS` 调整。Apple Silicon/CPU
实测 4096 上限的稳态内存约 3.5 GiB；TEI 默认 16384 会在 10 GiB Docker VM 中把
BGE-M3 warmup 推到约 9.2 GiB 并触发 OOM。提高上限前应先在目标硬件压测。

访问：

```text
http://127.0.0.1:8080
http://127.0.0.1:8080/api/v1/health
```

首次空库启动还会生成首个 Owner 的一次性引导凭据：凭据保存在 `artifex-runtime`
命名卷的 `bootstrap/owner-credentials.json`，并在 backend 启动完成后向容器日志打印
一次。该日志和文件都属于敏感信息；应限制 Docker/日志平台访问、尽快领取凭据，且
不得把日志上传到工单或公共存储。凭据是运行时生成的，不会写入应用镜像。

启动顺序由 Compose 保证：PostgreSQL 和 Neo4j 健康后执行 `migration`；迁移成功后启动
后端；后端健康后再启动前端。排查时使用：

```bash
docker compose --env-file deployments/docker/.env logs migration
docker compose --env-file deployments/docker/.env logs -f embedding
docker compose --env-file deployments/docker/.env logs -f backend
```

## 可选远程 Rerank

默认不启动 Reranker，也不执行精排。需要时在 `deployments/docker/.env` 中设置：

```dotenv
ARTIFEX_EVIDENCE_RERANK_ENABLED=true
```

然后先启动独立服务并等待其健康，再重建 backend 容器读取配置：

```bash
docker compose --env-file deployments/docker/.env --profile rerank up -d reranker
docker compose --env-file deployments/docker/.env --profile rerank ps reranker
docker compose --env-file deployments/docker/.env --profile rerank up -d --force-recreate backend frontend
```

backend 只调用 `http://reranker:80/rerank`；Reranker 的模型、计算资源和故障不会把
Torch/CUDA 带回 API 进程。关闭精排时恢复 `false`，停止 `reranker`，再用
`--force-recreate backend frontend` 让后端重新读取配置。

## 停止与清理

停止服务但保留所有数据：

```bash
docker compose --env-file deployments/docker/.env down
```

`down -v` 会删除 PostgreSQL、Neo4j、Qdrant、简历、运行日志和已下载模型等持久化
数据。只有在确认目标环境并完成备份后才能执行：

```bash
docker compose --env-file deployments/docker/.env down -v
```

## 打包镜像供其他机器导入

构建完成后执行：

```bash
docker compose --env-file deployments/docker/.env --profile rerank config --images \
  | sort -u > /tmp/artifex-images.txt
docker save $(cat /tmp/artifex-images.txt) | gzip > artifex-images-local.tar.gz
```

目标机器导入：

```bash
gzip -dc artifex-images-local.tar.gz | docker load
```

镜像归档不包含数据库数据，也不包含启动后下载到命名卷的模型权重。离线环境应先按
TEI 的 air-gapped 方式下载固定 revision 的模型目录并挂载到 `/data`；迁移现有环境时，
还应另行生成并校验 `pg_dump`、Neo4j dump 和 Qdrant snapshot。

## 生产环境边界

生产环境至少修改：

```dotenv
ARTIFEX_ENV=production
ARTIFEX_AUTH_MODE=required
ARTIFEX_AUTH_COOKIE_SECURE=true
ARTIFEX_EMBEDDED_WORKERS_ENABLED=false
ARTIFEX_EMBEDDING_IMAGE=<与目标硬件匹配并固定 digest 的 TEI 镜像>
```

`.env.example` 默认打开 `ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED=true`（17 源生态趋势扫描，
新技能/新岗位发现的数据来源）并把 `ARTIFEX_MATCHING_SEMANTIC_RETRIEVAL_MODE` 设为 `active`
（语义召回参与匹配；`shadow` 只算分不参与结果）。容器不允许访问公网时把前者改为 `false`。
backend 镜像的 HEALTHCHECK `start-period` 为 240s：启动依赖检查会真实调用每个 LLM profile，
单个 profile 最长 `timeout × (max_retries + 1)`（出厂 180s），这段时间内 `/api/v1/health` 尚未应答。

生产 API 可以横向扩容，但只能保留一个显式启用 `ARTIFEX_EMBEDDED_WORKERS_ENABLED=true`
的 Worker-bearing 后端实例，避免每个 API 副本重复放大 LLM 并发。启用
`ARTIFEX_AGENT_WORKER_ENABLED=true` 前，必须确认 `migration` 已完成 Checkpoint schema。

单机栈（仓库根的 `compose.yaml`）默认 `ARTIFEX_AGENT_WORKER_ENABLED=true`：它的
`migration` 服务会跑 `python tools/setup_agent_checkpoints.py`，而 `backend`
`depends_on` 它 `service_completed_successfully`，Checkpoint schema 在 backend 启动前
必定就绪。多主机栈（`deployments/docker/multi-host/app/`）仍默认 `false`——那里的
`migration` 挂在 `migrate` profile 下、由人工触发，`backend` 不等它。

前端生产入口应放在 TLS 反向代理后。数据库服务默认不映射宿主机端口；如果使用云数据库，
应通过受控的 Compose override 替换连接地址，而不是把数据库密码写入镜像。

## 模型服务架构与跨架构构建

`.env.example` 默认固定 TEI 的 CPU/x86_64 镜像。Apple Silicon 本地运行可在
`deployments/docker/.env` 同时覆盖 Embedding 与 Reranker 镜像：

```dotenv
ARTIFEX_EMBEDDING_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest@sha256:35c50d7494de22deecdb783b8f5b7e1d05765709bd90071b03469b9440d28656
ARTIFEX_RERANK_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest@sha256:35c50d7494de22deecdb783b8f5b7e1d05765709bd90071b03469b9440d28656
```

GPU 服务器则按 TEI 支持矩阵选择与显卡计算能力匹配的镜像，不能把 CPU、ARM64 与
CUDA tag 混用。应用镜像仍可通过 Buildx 跨架构构建：

Apple Silicon 为 Linux x86_64 服务器构建时，需要 Docker Buildx/QEMU：

```bash
DOCKER_DEFAULT_PLATFORM=linux/amd64 \
  docker compose --env-file deployments/docker/.env build
```

后端包含 Chromium、OCR 和 GraphRAG，但不包含本地 Embedding/Rerank 模型运行时。
Dockerfile 将依赖安装与源码复制分层，并使用 BuildKit cache mount；后续只改源码时
不会重新下载全部依赖。BGE-M3 模型由独立 TEI 容器按固定 revision 管理。

## 三台服务器拆分

仓库根目录的 `compose.yaml` 只负责单机部署，Docker Compose 的服务名和
`depends_on` 不跨物理主机。三台固定内网服务器应使用
[`deployments/docker/multi-host/README.md`](../../deployments/docker/multi-host/README.md)
中的应用、数据、模型三套独立 Compose，并按“数据 → 模型 → Migration → 应用”顺序
启动。该方案通过显式内网地址连接，不要求 Swarm，但仍是单实例容量拆分而非高可用。

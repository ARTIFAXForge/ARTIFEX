# ARTIFEX Docker 部署教程

> 这是一篇手把手的首次部署教程，按顺序执行即可得到一套能访问的 ARTIFEX。
> 想查参数细节（镜像、模型缓存、环境变量全集）请看参考手册
> [`docker.md`](docker.md)；三台服务器拆分部署见
> [`deployments/docker/multi-host/README.md`](../../deployments/docker/multi-host/README.md)。
> 使用 Qwen3.5-0.8B LoRA checkpoint-1600 做本地岗位抽取时，改按
> [`local-lora-docker.md`](local-lora-docker.md) 启用 vLLM 叠加配置。
>
> 全程只需要在一台装了 Docker 的机器上操作，预计总耗时 30–60 分钟，
> 其中大头是首次构建镜像和下载 BGE-M3 模型（取决于网络，各 10–20 分钟）。

## 0. 你将部署什么

```text
浏览器 ──8080──▶ frontend (nginx) ──/api/──▶ backend (FastAPI + 内嵌 Worker)
                                              │
              ┌───────────────────────────────┼──────────────────────────┐
              ▼                ▼              ▼                          ▼
         postgres          neo4j          qdrant              embedding (TEI)
        （业务库）       （图谱投影）     （向量检索）        （BGE-M3 向量服务）
              ▲                ▲
              └── migration（一次性：Alembic / Checkpoint / Neo4j 迁移）
```

全部服务由仓库根目录的 `compose.yaml` 编排。数据（简历、图谱、向量、模型权重）
都保存在 Docker 命名卷里，不进镜像；LLM 的 API Key 通过只读 Secret 挂载。
数据库不向宿主机发布任何端口，只有 frontend 暴露 `127.0.0.1:8080`。

## 1. 部署前准备

### 1.1 硬件要求

| 项目 | 最低建议 | 说明 |
| --- | --- | --- |
| 内存 | 8 GiB 可用（推荐 16 GiB） | embedding 稳态约 3.5 GiB，Neo4j 堆 512 MiB，backend 含 Chromium |
| 磁盘 | 20 GiB 空闲 | 镜像约 3 GiB + BGE-M3 权重约 2.3 GiB + 业务数据增长 |
| 架构 | x86_64 或 Apple Silicon | ARM64 需按 §9.1 覆盖模型镜像 |

### 1.2 软件检查

```bash
docker compose version   # 需要 Docker Compose v2，例如 v2.20+
```

### 1.3 网络要求

- 部署机需要能访问：镜像仓库（`ghcr.io`）、`pypi.org`、`deb.debian.org`、
  `huggingface.co`（下载模型权重）；
- 访问 Debian/PyPI 官方源很慢时，可改用区域镜像，见 §3.3；
- 容器默认**允许**访问公网（生态趋势扫描会抓 17 个技术社区源）；不希望出网时
  在 `.env` 里把 `ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED` 改为 `false`。

## 2. 获取代码

```bash
git clone https://github.com/ARTIFAXForge/ARTIFEX.git
cd ARTIFEX
```

下文所有命令都在**仓库根目录**执行（`--env-file` 的相对路径从这里算起）。

## 3. 写两份配置

### 3.1 环境变量 `deployments/docker/.env`

```bash
cp deployments/docker/.env.example deployments/docker/.env
chmod 600 deployments/docker/.env
```

然后编辑 `.env`，**必须**把两个占位密码改成真实随机值，否则 `up` 会直接报错退出：

```dotenv
ARTIFEX_POSTGRES_PASSWORD=replace-with-a-long-random-postgres-password
ARTIFEX_NEO4J_PASSWORD=replace-with-a-long-random-neo4j-password
```

生成随机密码：

```bash
openssl rand -hex 24
```

其余变量用模板默认值即可跑通。常用的几项：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `ARTIFEX_HTTP_PORT` | `8080` | frontend 对外端口，冲突时改这里 |
| `ARTIFEX_HTTP_BIND` | `127.0.0.1` | 只允许本机访问；放到 TLS 反代后面且做好防火墙后才改 `0.0.0.0` |
| `ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED` | `true` | 出网扫描新技能/新岗位趋势；离线环境设 `false` |

### 3.2 LLM 配置 `configs/llm.json`

```bash
cp configs/llm.example.json configs/llm.json
chmod 600 configs/llm.json
```

编辑 `configs/llm.json`，把示例 Key 替换为真实的字面量 API Key。各 profile 的
字段含义见 [`llm-configuration.md`](llm-configuration.md)。两个注意点：

- 这份文件会以只读 Secret 挂载进 backend，**不要提交到 git**（已在 `.gitignore`）；
- **Linux 主机**上如果文件权限是 `600`，还要让容器内的非 root 用户（UID 10001）能读：

  ```bash
  sudo chown 10001:10001 configs/llm.json
  ```

不填真实 Key 也能启动：backend 会以 LLM 降级模式运行，页面可用但涉及 LLM 的
功能不可用。生产环境必须填全。

如果要让 `job-extraction` 使用另行交付的 Qwen3.5-0.8B LoRA checkpoint-1600，
不要复制本节的默认模板，改按 [`local-lora-docker.md`](local-lora-docker.md) 使用
`configs/llm.local-lora.example.json` 和 `deployments/docker/compose.lora.yaml`。

### 3.3 可选：构建加速镜像源

境外网络环境下构建慢时，在 `.env` 里同时覆盖（两者必须指向同一个可信镜像源，
锁文件哈希仍会校验下载内容）：

```dotenv
ARTIFEX_DEBIAN_MIRROR=https://mirrors.example.com/debian
ARTIFEX_DEBIAN_SECURITY_MIRROR=https://mirrors.example.com/debian-security
ARTIFEX_PYPI_INDEX_URL=https://mirrors.example.com/pypi/simple
ARTIFEX_PYPI_PACKAGE_BASE_URL=https://mirrors.example.com/pypi
```

## 4. 构建与启动

### 4.1 配置预检

```bash
docker compose --env-file deployments/docker/.env config --quiet
```

没有任何输出即通过。报 `required variable ... is missing` 就是 §3.1 的密码没改。

### 4.2 构建镜像

```bash
docker compose --env-file deployments/docker/.env build
```

首次构建要安装 Python 依赖和 Chromium 系统依赖，10–20 分钟。BuildKit cache
mount 已就位：之后只改源码重建时不会重新下载依赖。

### 4.3 启动

```bash
docker compose --env-file deployments/docker/.env up -d
```

Compose 会自动按依赖顺序拉起：

1. `postgres`、`neo4j` 健康后 → `migration` 执行数据库迁移（一次性，成功即退出）；
2. `qdrant`、`embedding` 健康后，且 migration 成功 → `backend` 启动；
3. `backend` 健康后 → `frontend` 启动。

**首次启动要耐心**：`embedding` 容器会下载固定 revision 的 BGE-M3 权重到
`embedding-models` 卷（权重只下载一次，之后重启复用）；`backend` 启动时会真实
调用每个 LLM profile 做依赖检查，这段时间它还不会应答健康检查，属正常现象。

## 5. 验证部署

### 5.1 容器状态

```bash
docker compose --env-file deployments/docker/.env ps
```

预期：`postgres / neo4j / qdrant / embedding / backend / frontend` 全部
`Up (healthy)`，`migration` 显示 `Exited (0)`。`embedding` 长时间
`starting` 通常是在下载模型，看日志确认：

```bash
docker compose --env-file deployments/docker/.env logs -f embedding
```

### 5.2 健康检查

```bash
curl http://127.0.0.1:8080/api/v1/health
curl http://127.0.0.1:8080/api/v1/health/dependencies   # LLM 与各依赖的真实状态
```

然后浏览器打开 `http://127.0.0.1:8080`。

### 5.3 领取 Owner 初始凭据（重要，2 小时内有效）

空库首次启动会自动生成首个 Owner 账号，凭据在 backend 启动完成后**向日志打印
一次**（之后重启也不会再打印），同时在 runtime 卷里留了一份文件：

```bash
docker compose --env-file deployments/docker/.env logs backend | grep -A 5 "owner 初始化凭证"
```

输出形如：

```text
ARTIFEX owner 初始化凭证（仅可成功登录一次，生成 2 小时后失效；重启后端不会失效）
email: owner+xxxxxx@example.com
password: ...
expires_at: 2026-09-03T12:34:56+00:00
file: /opt/artifex/runtime/bootstrap/owner-credentials.json
```

**看到后立即登录并改密。** 凭据只能成功登录一次、生成 2 小时后失效；如果错过
打印又超过了 2 小时，日志里已找不回，只能从卷里读文件补救：

```bash
docker compose --env-file deployments/docker/.env exec backend \
  cat /opt/artifex/runtime/bootstrap/owner-credentials.json
```

这份日志和文件都是敏感信息，不要贴到工单或公共存储。

## 6. 日常运维

以下到 §10 的命令都省略了 `--env-file deployments/docker/.env`，执行时记得带上
（`exec`/`logs` 等所有 compose 子命令都要能读到这份 env 文件）。

**日志**

```bash
docker compose logs -f backend
docker compose logs migration      # 迁移失败先看这里
```

**升级版本**（数据在命名卷里，升级不受影响；migration 会自动重跑，幂等）：

```bash
git pull
docker compose build
docker compose up -d
```

**备份**：至少定期备份 PostgreSQL 与 `artifex-runtime` 卷（简历等上传文件）：

```bash
docker compose --env-file deployments/docker/.env exec postgres \
  pg_dump -U artifex artifex > backup-$(date +%F).sql
```

更完整的备份策略（Neo4j dump、Qdrant snapshot、异机存放）见
[`docker.md`](docker.md) 与 `deployments/docker/multi-host/README.md`。

**停止与清理**

```bash
docker compose down       # 停止，保留全部数据
docker compose down -v    # ⚠️ 删除所有卷：数据库、简历、运行日志、模型权重
```

`down -v` 前务必确认已完成备份。

## 7. 可选：启用 Reranker（精排）

默认不启动。需要时在 `.env` 中设置 `ARTIFEX_EVIDENCE_RERANK_ENABLED=true`，然后：

```bash
docker compose --profile rerank up -d reranker        # 先启动并等它健康
docker compose --profile rerank up -d --force-recreate backend frontend
```

关闭时把变量改回 `false`，`docker compose --profile rerank down` 停掉 reranker，
再 `--force-recreate backend frontend` 让后端重新读取配置。

## 8. 生产环境加固清单

至少完成以下各项再对外开放：

```dotenv
ARTIFEX_ENV=production
ARTIFEX_AUTH_MODE=required
ARTIFEX_AUTH_COOKIE_SECURE=true
ARTIFEX_EMBEDDED_WORKERS_ENABLED=false
ARTIFEX_EMBEDDING_IMAGE=<与目标硬件匹配并固定 digest 的 TEI 镜像>
```

- frontend 默认只监听 HTTP，公网入口必须放在 TLS 反向代理之后
  （`X-Forwarded-*` 头已在 nginx.conf 里正确透传）；
- 只保留**一个** `ARTIFEX_EMBEDDED_WORKERS_ENABLED=true` 的 Worker 实例，
  其余 API 副本设为 `false`，避免重复放大 LLM 并发；
- 启用 `ARTIFEX_AGENT_WORKER_ENABLED=true` 前，确认 `migration` 已执行过；
- 数据库端口保持不发布，改用云数据库时通过 Compose override 注入地址，
  不要把密码写进镜像；
- 配置容器日志轮转（如 json-file 的 `max-size` / `max-file`）。

## 9. 特殊环境

### 9.1 Apple Silicon / ARM64

模板固定的是 x86_64 的 TEI 镜像。ARM64 上运行需在 `.env` 中同时覆盖
Embedding 与 Reranker 镜像（digest 见 [`docker.md`](docker.md) §模型服务）：

```dotenv
ARTIFEX_EMBEDDING_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest@sha256:...
ARTIFEX_RERANK_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest@sha256:...
```

在 Apple Silicon 上为 x86_64 服务器构建应用镜像：

```bash
DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose --env-file deployments/docker/.env build
```

### 9.2 GPU

按 TEI 官方支持矩阵选择与显卡计算能力匹配的镜像并固定 digest，不能把 CPU、
ARM64 与 CUDA tag 混用。应用镜像本身不包含 Torch/CUDA。

### 9.3 离线部署（镜像导出导入）

在联网机器上导出：

```bash
docker compose --env-file deployments/docker/.env --profile rerank config --images \
  | sort -u > /tmp/artifex-images.txt
docker save $(cat /tmp/artifex-images.txt) | gzip > artifex-images-local.tar.gz
```

目标机导入后按 §4.3 启动；模型权重需按 TEI air-gapped 方式预下载并挂载到
`/data` 卷。

## 10. 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| `config` 报 `required variable ARTIFEX_POSTGRES_PASSWORD is missing` | `.env` 里两个密码还是占位符，见 §3.1 |
| `up` 报 secret 文件不存在 | 没有执行 `cp configs/llm.example.json configs/llm.json`，见 §3.2 |
| `backend` 一直 `starting` 超过几分钟 | 启动期在做 LLM 依赖检查（健康检查宽限期 240 s）。`logs backend` 看依赖报告；Key 无效会以降级模式继续，真实状态看 `/api/v1/health/dependencies` |
| `embedding` 长时间 `starting` 或反复重启 | 首次在下载约 2.3 GB 模型，属正常；若内存不足被 OOM，调低 `ARTIFEX_EMBEDDING_MAX_BATCH_TOKENS`（默认 4096，约 3.5 GiB 稳态） |
| `frontend` 起不来 | 它等 `backend` 健康；先按上一条排查 backend |
| 端口 8080 被占用 | `.env` 里改 `ARTIFEX_HTTP_PORT` 后 `up -d` |
| `migration` 失败 | `logs migration` 看具体报错；常见原因是 Neo4j/Postgres 密码与 `.env` 不一致 |
| 登录不了 Owner 账号 | 凭据 2 小时失效且只能用一次，见 §5.3 补救方式 |
| 修改了 `.env` 不生效 | 环境变量在容器创建时注入，需要 `docker compose up -d --force-recreate backend frontend` |

## 下一步

- 配置 LLM profile：[`llm-configuration.md`](llm-configuration.md)
- 日志与运行时排障：[`logging.md`](logging.md)
- 参数全集与原理说明：[`docker.md`](docker.md)
- 三台服务器拆分部署：[`deployments/docker/multi-host/README.md`](../../deployments/docker/multi-host/README.md)

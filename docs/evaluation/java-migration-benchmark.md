# ARTIFEX MySQL 8.4 + Canal Adapter + Kafka 增量聚合与故障恢复演进压测报告

> **架构演进**：
> 1. **事实库迁移（PostgreSQL 17 → MySQL 8.4 InnoDB）**：全面切换至 MySQL 8.4（开启 `binlog_format=ROW`、`binlog_row_image=FULL`、`gtid_mode=ON`），建立复合与覆盖索引（`Using index` 零回表）。
> 2. **彻底删除 Transactional Outbox**：移除 `outbox_events` / `outbox_dlq_events`、Java `OutboxRelayScheduler` 与 Python `GraphSyncWorker`，全面迁移至 **Alibaba Canal Server + Canal Adapter + Apache Kafka** 零侵入 Binlog CDC 流水线。
> 3. **增量聚合与故障恢复**：基于 Canal FlatMessage 消费流维护 O(1) 增量聚合读模型（`agg_workspace_summary`、`agg_field_job_stats`、`agg_skill_demand_stats`），配套 `cdc_consumed_events` 幂等去重、`cdc_consumer_checkpoints` Kafka+Binlog 双位点持久化、`cdc_dlq_events` 死信重放与 `/api/v1/admin/cdc/reconcile` 漂移检测自愈。
> 4. **Qdrant 升级至 `v1.21.0`（原生稀疏 BM25）**：升级服务端与 `qdrant-client==1.21.0`，为集合同时配置稠密向量 `"dense"` 与稀疏 BM25 向量 `"bm25"`（`Modifier.IDF` + `Document(model="Qdrant/bm25")`）及 Qdrant 原生 RRF 混合检索，完全取代原 PostgreSQL `TSVECTOR`。

---

## 1. 目标架构拓扑

```mermaid
flowchart LR
    FE["React 19 Frontend"] --> GW["Nginx Gateway (frontend/nginx.conf)"]
    GW -->|"jobs/skills/fields/graphs/dashboard<br/>panorama/audit/imports/evaluation/matches/admin/cdc"| JAVA["backend-java<br/>Java 21 Virtual Threads + Spring Boot 3.4"]
    GW -->|"agent/resumes/extractions<br/>source_discovery/trends/evolution"| PY["backend-python<br/>FastAPI (aiomysql) + LangGraph + LLM Worker"]

    JAVA --> MYSQL[("MySQL 8.4 InnoDB 事实源<br/>ROW Binlog + GTID<br/>agg_* 增量聚合表 + cdc_* 检查点/幂等/DLQ")]
    PY --> MYSQL
    JAVA <--> REDIS[("Redis 7 + Redisson<br/>缓存 / RLock / RSemaphore / PubSub")]

    MYSQL -->|"ROW Binlog"| CS["Canal Server (v1.1.8 · TCP :11111)<br/>纯 Binlog 解析与位点跟踪"]
    CS -->|"TCP"| CA["Canal Adapter (v1.1.8 · mode=tcp · 自定义 Kafka Output Plugin)<br/>表过滤 / 实体 PK 分片 → Kafka"]
    CA -->|"FlatMessage (acks=all) · Kafka Output Plugin"| KAFKA[["Apache Kafka (KRaft)<br/>artifex.canal.binlog (3 partitions)"]]
    KAFKA -->|"Group 1: artifex-cdc-aggregator"| CONS["Java CanalKafkaCdcConsumer<br/>MANUAL_IMMEDIATE + 原子增量聚合 + 故障恢复"]
    KAFKA -->|"Group 2: artifex-qdrant-indexer"| QIDX["Python Qdrant Indexer (aiokafka)<br/>微批削峰 + TEI bge-m3 + 独立 DLQ"]
    CONS --> MYSQL
    CONS --> NEO[("Neo4j 5.26 图谱")]
    QIDX --> QDRANT[("Qdrant v1.21.0<br/>Dense + 原生 Sparse BM25 (Modifier.IDF) + RRF")]
    PY -->|"Hybrid 检索"| QDRANT
    JAVA -->|"RestClient + Resilience4j"| PY
```

---

## 2. 迁移交付清单

| 领域 | 核心交付物 | 关键实现路径 |
| :--- | :--- | :--- |
| **MySQL 8.4 事实库** | `my.cnf`（ROW Binlog + GTID）、Canal 复制账号、全量建表与复合/覆盖索引基线（无 Outbox 表）、Python `aiomysql` 适配与健康检查 | `database/mysql/`, `backend/src/artifex/storage/postgres/database.py`, `backend/src/artifex/core/health.py` |
| **删除 Outbox** | 彻底删除 Java `com.artifex.outbox.*`、Python `GraphSyncWorker` 及 `outbox_events` 读写 | 已删 `backend-java/src/main/java/com/artifex/outbox/`, `backend/src/artifex/graph/sync_worker.py` |
| **Canal Server → Canal Adapter → Kafka** | Canal Server（TCP :11111）→ Canal Adapter（`mode=tcp` + `kafka-plugin` 输出插件，PK 分片/幂等确认）→ Apache Kafka `artifex.canal.binlog`（扇出 `artifex-cdc-aggregator` 与 `artifex-qdrant-indexer`） | `deployments/canal/`, `deployments/canal-adapter/`, `backend-java/src/main/java/com/artifex/cdc/`, `backend/src/artifex/rag/evidence_projection_worker.py` |
| **增量聚合与故障恢复** | 增量聚合读模型（`agg_workspace_summary` / `agg_field_job_stats` / `agg_skill_demand_stats`）、Dashboard/Panorama O(1) 读加速、`cdc_dlq_events` 死信重放（`/api/v1/admin/cdc/dlq/replay`）、漂移检测与原子自愈（`/api/v1/admin/cdc/reconcile`） | `IncrementalAggregationService.java`, `IncrementalAggregationRepository.java`, `CdcRecoveryService.java`, `CdcAdminController.java` |
| **Qdrant v1.21.0 稀疏 BM25** | 镜像与客户端升级至 `v1.21.0`；命名 `"dense"` + `"bm25"`（`Modifier.IDF` + `Document(model="Qdrant/bm25")`）与 Qdrant 原生 `Prefetch + Fusion.RRF` | `compose.yaml`, `backend/pyproject.toml`, `backend/src/artifex/storage/qdrant/evidence.py`, `backend/src/artifex/storage/qdrant/catalog.py` |
| **自动化验证与实机压测** | 9/9 Java 单元测试 + MySQL 8.4 集成测试 + Kafka 闭环测试；3/3 Qdrant BM25 单元测试；全量重建 `results.json` 与 `gc.log` | `backend-java/src/test/java/com/artifex/`, `backend/tests/unit/test_qdrant_bm25_upgrade.py`, `benchmarks/java-migration/` |

---

## 3. 测试环境与可复现命令

- **主机硬件 / OS**：Apple Silicon (`aarch64`), macOS
- **Java 运行时**：OpenJDK `21.0.11` (`-Xms256m -Xmx512m -XX:+UseG1GC -XX:MaxGCPauseMillis=100 -Xlog:gc*`)
- **事实数据库**：MySQL `8.4.13`（本地实机实例，`binlog_format=ROW`、`binlog_row_image=FULL`、`gtid_mode=ON`、`log_bin=1`）
- **消息队列**：Apache Kafka `4.4.0`（本地 KRaft 单节点，Topic `artifex.canal.binlog` 3 分区 + `artifex.canal.binlog.DLQ`）
- **压测隔离数据**：独立租户 `ws_bench`（500 岗位、500 岗位版本、200 技能、4,000 条 `job_version_skills` 关联边、10 个职业领域、1 套评测数据集），不污染 `ws_default`。

### 复现步骤

```bash
# 1. 初始化 MySQL 8.4 Schema（基线 + Python 异步任务运行时迁移）并导入 ws_bench 压测数据
mysql -u root < database/mysql/schema.sql
mysql -u root artifex < database/mysql/02_async_tasks.sql
mysql -u root artifex < benchmarks/java-migration/seed_benchmark_data.sql
cd backend && uv run python tools/setup_agent_checkpoints.py && cd ..

# 2. 运行 Java 21 单元测试 + 真实 MySQL 8.4 集成测试 + Kafka Canal CDC 闭环测试并打包
cd backend-java && mvn -s settings.aliyun.xml -B package && cd ..

# 3. 启动本地 Kafka KRaft、Java 21 (18081) 与 Python FastAPI (18000) 执行全量同机对比压测
JAVA_BASE_URL=http://127.0.0.1:18081 \
PYTHON_BASE_URL=http://127.0.0.1:18000 \
KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:9092 \
BENCH_CONCURRENCY=100 BENCH_REQUESTS=2000 \
python3 benchmarks/java-migration/run_local_benchmark.py
```

---

## 4. MySQL 8.4 复合与覆盖索引验证（`EXPLAIN FORMAT=JSON` + `EXPLAIN ANALYZE`）

| 查询场景 | 执行计划关键指标 | 命中索引 | `Using index` (覆盖零回表) | `Using filesort` | Execution Time |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **岗位技能明细按权重降序** (`job_version_skills`) | `Covering index lookup`, `rows=5` | `ix_job_version_skills_ws_jv_req_weight` | **true** | **false** | **0.033 ms** |
| **岗位分页列表按更新时间倒序** (`jobs`) | `Limit: 20` on `ref` index scan | `ix_jobs_workspace_status_updated_desc` | **true** | **false** | **0.058 ms** |

---

## 5. 压测结果对比（全量重建实机数据）

> 来源：[results.json](../../benchmarks/java-migration/results.json)（2026-12-27 实机重建，**未开启 Redis 缓存，纯 MySQL 8.4 + 真实 Kafka 直连**）。

### 5.1 场景 A：高频只读与增量聚合读压测（100 并发，同库 MySQL 8.4 直连）

| 服务 / 场景 | 并发 | 总请求 | 成功率 | QPS | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Python FastAPI**（MySQL 8.4，`GET /api/v1/jobs/{jobId}`） | 100 | 600 | 100% (0 err) | **220.5** | 431.11 | 476.81 | 489.46 | 531.62 |
| **Java 21 虚拟线程**（MySQL 8.4 无缓存，`GET /api/v1/jobs/{jobId}`） | 100 | 2,000 | 100% (0 err) | **2,934.7** | **33.01** | **24.05** | **92.59** | **140.81** |
| **相对 Python 提升倍率** | — | — | — | **13.31×** | **-92.3%** | **-95.0%** | **-81.1%** | **-73.5%** |
| **Java 21 混合读**（岗位列表/领域/全景/Dashboard，接入增量聚合） | 100 | 2,000 | 100% (0 err) | **2,479.8** | **39.11** | **33.13** | **91.08** | **146.19** |
| **Java 21 O(1) 增量聚合读**（`/dashboard/summary` + `/panorama/overview`） | 100 | 2,000 | 100% (0 err) | **4,293.0** | **18.80** | **17.25** | **35.73** | **50.60** |

> 对比迁移前未引入增量聚合的混合读（581.3 QPS / P99 634.98 ms），引入 **Canal + Kafka 增量聚合读模型**后混合读 QPS 跃升至 **2,479.8 QPS（4.27× 加速）**，纯聚合查询达 **4,293.0 QPS（P99 50.60 ms）**。

### 5.2 场景 B：Canal → Kafka 1,000 事件增量聚合与故障恢复实测

| 指标 | 实测值 | 说明 |
| :--- | :---: | :--- |
| Canal FlatMessage 流式投递（20 批 × 50 行） | **1,000 events** | 真实写入本地 Kafka `artifex.canal.binlog` |
| 端到端链路耗时（含 `kafka-console-producer` 投递 + Java 消费聚合落库） | **1,751.16 ms**（纯消费追平 **16.95 ms**） | 端到端吞吐 **571.1 events/s**（Kafka Producer 投递完成后 17 ms 内 1,000 条全部完成聚合落库） |
| 零丢数校验 (`agg_workspace_summary` & `cdc_consumed_events`) | **1,000 / 1,000 (`zero_loss=true`)** | 增量聚合计数器与幂等表严格对齐 |
| 重复投递幂等校验（重发前 2 批共 100 条重复 Binlog 事件） | **1,000（严格不变，`strict_idempotency_verified=true`）** | `cdc_consumed_events` 主键 `INSERT IGNORE` 100% 拦截重复投递 |
| 死信队列告警与重放 (`/api/v1/admin/cdc/dlq/replay`) | **PASS** | 集成测试验证故障入 `cdc_dlq_events`，重放后状态流转 `replayed` 并精准回补计数 |
| 故障恢复：人为注入聚合漂移 (`500 → 111`) 并触发 `/api/v1/admin/cdc/reconcile` | **57.48 ms** (`drift_detected=true`, 修复后 `500`) | 原子重建 `agg_workspace_summary` / `agg_field_job_stats` / `agg_skill_demand_stats` 并清空缓存 |

### 5.3 场景 C：50 并发评测限流、防重提交与秒级取消（MySQL 8.4）

| 验收项 | 实测结果 | 达标判定 |
| :--- | :---: | :---: |
| 50 并发突发提交 `POST /api/v1/evaluation/runs`（租户配额 = 4） | **4 个 `202 Accepted` + 46 个 `429 Too Many Requests`**（0 个 5xx，总耗时 **21.21 ms**） | PASS |
| 运行中取消全部 4 个任务并释放信号量 (`POST /runs/{runId}/cancel`) | 总耗时 **3.56 ms**（远低于 `< 2s` 验收红线） | PASS |
| 10 并发相同 `Idempotency-Key` 防重提交 | 仅创建 **1 个 `run_id`**，其余 9 次命中幂等重放 (`idempotent_replay=true`) | PASS |

---

## 6. JVM G1GC 停顿日志摘要

压测期间 JVM 启动参数：`-Xms256m -Xmx512m -XX:+UseG1GC -XX:MaxGCPauseMillis=100 -Xlog:gc*:file=benchmarks/java-migration/gc.log:time,uptime,level,tags`。

| GC 指标 | 实测值 |
| :--- | :---: |
| 总 GC 停顿次数 | 24 次（含启动期元空间整理与压测期 Young/Mixed GC） |
| Full GC 次数 | **0** |
| 最大单次停顿（Max Pause） | **5.954 ms**（目标 `< 100 ms`） |
| 平均停顿（Avg Pause） | **2.239 ms** |
| 最小停顿（Min Pause） | **0.030 ms** |

```text
GC(0) Pause Young (Normal) (G1 Evacuation Pause) 13M->1M(258M) 0.732ms
GC(1) Pause Young (Normal) (G1 Evacuation Pause) 29M->3M(258M) 1.015ms
GC(2) Pause Young (Normal) (G1 Evacuation Pause) 67M->5M(258M) 1.275ms
GC(3) Pause Young (Concurrent Start) (Metadata GC Threshold) 143M->10M(258M) 2.740ms
GC(4) Pause Remark 12M->12M(256M) 0.788ms
GC(4) Pause Cleanup 13M->13M(256M) 0.030ms
GC(5) Pause Young (Prepare Mixed) (G1 Evacuation Pause) 153M->13M(256M) 3.139ms
GC(6) Pause Young (Mixed) (G1 Evacuation Pause) 153M->16M(256M) 4.534ms
```

---

## 7. 自动化测试与契约验收

- **Java 单元测试 + MySQL 8.4 集成测试 + Kafka Canal CDC 闭环测试**（`mvn -s settings.aliyun.xml test`）：**9 / 9 全部通过**，覆盖多租户隔离、全部 17 个迁移只读与运维路由、MySQL ROW Binlog 健康探测、Canal FlatMessage 经 Kafka 消费与双位点持久化、3 次重复投递幂等、DLQ 落库与重放、聚合漂移注入与 `/reconcile` 故障自愈、50 虚拟线程并发限流与匹配编排。
- **Python Qdrant v1.21.0 稀疏 BM25 单元测试**（`pytest tests/unit/test_qdrant_bm25_upgrade.py`）：**3 / 3 全部通过**，验证集合命名 `"dense"` + `"bm25"` (`Modifier.IDF`)、`SparseBm25EvidenceRetriever` (`Document(model="Qdrant/bm25")`) 与 `CatalogSemanticIndex.search_bm25` / `search_hybrid` (`Prefetch + Fusion.RRF`)。
- **前端部署契约校验**（`node frontend/scripts/check-deployment-contracts.mjs`）：**OK**（Nginx CSP / 安全头 / 上传上限 / `/api/v1/admin/cdc` 分流全部保持合规）。

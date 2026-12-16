# ARTIFEX Java 21 业务中台演进与迁移压测报告

> **架构策略**：Strangler Fig（绞杀者模式）—— Java 21 业务中台（`backend-java`）承接高频只读目录、图谱查询、Outbox→Kafka 异步投影与高并发任务调度；Python AI 推理服务（`backend`）专注 LangGraph、LLM 结构化抽取、简历解析与本地 TEI 向量模型。

---

## 1. 目标架构拓扑

```mermaid
flowchart LR
    FE["React 19 Frontend"] --> GW["Nginx Gateway (frontend/nginx.conf)"]
    GW -->|"jobs/skills/fields/graphs/dashboard<br/>panorama/audit/imports/evaluation/matches"| JAVA["backend-java<br/>Java 21 Virtual Threads + Spring Boot 3.4"]
    GW -->|"agent/resumes/extractions<br/>source_discovery/trends/evolution"| PY["backend-python<br/>FastAPI + LangGraph + LLM Worker"]

    JAVA --> PG[("PostgreSQL 17 事实源<br/>outbox_events + consumed_events + outbox_dlq_events")]
    PY --> PG
    JAVA <--> REDIS[("Redis 7 + Redisson<br/>缓存 / RLock / RSemaphore / PubSub")]

    PG -->|"FOR UPDATE SKIP LOCKED"| RELAY["Java OutboxRelayScheduler"]
    RELAY -->|"Key = aggregate_id"| KAFKA[["Apache Kafka 3.8 (KRaft)"]]
    KAFKA --> CONS["Java KafkaProjectionConsumer<br/>(MANUAL_IMMEDIATE + consumed_events 幂等 + DLQ)"]
    CONS --> NEO[("Neo4j 5.26 图谱")]
    JAVA -->|"RestClient + Resilience4j<br/>CircuitBreaker/Retry"| PY
```

---

## 2. 迁移交付清单（Phase 0 – Phase 4）

| Phase | 核心交付物 | 关键实现路径 |
| :--- | :--- | :--- |
| **Phase 0** | Java 21 + Spring Boot 3.4 脚手架、虚拟线程、认证兼容过滤器、Docker Compose 编排与 Nginx 分流 | `backend-java/`, `compose.yaml`, `frontend/nginx.conf`, `backend-java/src/main/java/com/artifex/auth/SessionAuthFilter.java` |
| **Phase 1** | 高频只读域（`jobs`/`skills`/`fields`/`graphs`/`dashboard`/`panorama`/`audit`）、MyBatis-Plus `TenantLineInnerInterceptor` 多租户隔离、Redis + Redisson 缓存治理（空值 TTL/Bloom/RLock）、PG 复合/覆盖索引迁移 | `database/postgres/migrations/versions/20261216_0100_add_java_migration_composite_indexes.py`, `backend-java/src/main/java/com/artifex/config/MyBatisPlusConfig.java`, `backend-java/src/main/java/com/artifex/common/cache/ArtifexCacheService.java` |
| **Phase 2** | `consumed_events` + `outbox_dlq_events` 迁移、Outbox Relay（`FOR UPDATE SKIP LOCKED` + `Key = aggregate_id`）、Kafka Consumer（手动 ACK + 严格幂等 + 3 次指数退避 + DLQ 落库告警 + `/api/v1/admin/dlq/replay`）、Python `ARTIFEX_GRAPH_SYNC_WORKER_ENABLED` 平滑切换开关 | `database/postgres/migrations/versions/20261216_0101_create_consumed_events_and_outbox_dlq.py`, `backend-java/src/main/java/com/artifex/outbox/`, `backend/src/artifex/main.py` |
| **Phase 3** | 评测并发治理（Redisson `RSemaphore` 全局+租户配额 + `RLock`/`Idempotency-Key` 防重提交）、导入任务状态机与乐观锁取消 + Redis Pub/Sub 跨实例广播、人岗匹配中台编排（`(resume_hash, job_version_id)` 缓存 + RestClient/Resilience4j 熔断重试） | `backend-java/src/main/java/com/artifex/domain/evaluation/`, `backend-java/src/main/java/com/artifex/domain/imports/`, `backend-java/src/main/java/com/artifex/domain/matching/` |
| **Phase 4** | 隔离压测数据集（`ws_bench`）、k6 脚本、实机对比压测脚本、单元测试与 PostgreSQL 17 集成测试（8/8 通过）、G1GC 日志采集与本压测报告 | `benchmarks/java-migration/`, `backend-java/src/test/java/com/artifex/`, `docs/evaluation/java-migration-benchmark.md` |

---

## 3. 测试环境与可复现命令

- **主机硬件 / OS**：Apple Silicon (`aarch64`), macOS
- **Java 运行时**：OpenJDK `21.0.11` (`-Xms256m -Xmx512m -XX:+UseG1GC -XX:MaxGCPauseMillis=100 -Xlog:gc*`)
- **数据库**：PostgreSQL 17（本地实例 `artifex`，Alembic head `20261216_0101`）
- **压测隔离数据**：独立租户 `ws_bench`（500 岗位、500 岗位版本、200 技能、4,000 条 `job_version_skills` 关联边、10 个职业领域、1 套评测数据集），不污染 `ws_default`。

### 复现步骤

```bash
# 1. 应用数据库迁移（复合索引 + consumed_events + outbox_dlq_events）
cd backend && .venv/bin/alembic upgrade head && cd ..

# 2. 导入隔离压测数据（ws_bench）
psql -d artifex -v ON_ERROR_STOP=1 -f benchmarks/java-migration/seed_benchmark_data.sql

# 3. 运行 Java 21 单元测试 + 真实 PostgreSQL 集成测试并打包
set -a && source backend/.env && set +a
cd backend-java && mvn -s settings.aliyun.xml -B package && cd ..

# 4. 启动 Java 21 与 Python FastAPI 同机对比压测
JAVA_BASE_URL=http://127.0.0.1:18081 \
PYTHON_BASE_URL=http://127.0.0.1:18000 \
BENCH_CONCURRENCY=100 BENCH_REQUESTS=2000 \
python3 benchmarks/java-migration/run_local_benchmark.py

# 5. 全栈 Docker Compose（含 Redis 7 + Kafka KRaft + Neo4j）下执行 k6 200 VU 压测
k6 run -e BASE_URL=http://127.0.0.1:8080 benchmarks/java-migration/scenario_a_hot_read.js
k6 run -e BASE_URL=http://127.0.0.1:8080 benchmarks/java-migration/scenario_c_concurrency_rate_limit.js
```

---

## 4. PostgreSQL 索引优化对比（`EXPLAIN (ANALYZE, BUFFERS)`）

迁移 `20261216_0100` 为多租户高频查询补充了 6 个复合/覆盖索引（包括 `ix_jobs_workspace_status_updated_desc` 与 `ix_job_version_skills_ws_jv_req_weight INCLUDE (skill_id, confidence)`）。

| 查询场景 | 优化前执行计划（Seq Scan + Sort 基线） | 优化后执行计划（复合/覆盖索引） | 缓冲块读取（Shared Hit） | Execution Time 对比 |
| :--- | :--- | :--- | :--- | :--- |
| **岗位技能明细按权重降序** (`job_version_skills`) | `Sort` + `Seq Scan`（过滤丢弃 3,995 行） | **`Index Only Scan`** (`ix_job_version_skills_ws_jv_req_weight`) | 65 → **3**（**-95.4%**） | 1.155 ms → **0.118 ms**（**9.8× 加速**） |
| **岗位分页列表按更新时间倒序** (`jobs`) | `Limit` + `Sort (top-N heapsort)` + `Seq Scan` | **`Index Scan`**（消除全表扫描） | 12 → 13 | 0.392 ms → **0.057–0.078 ms**（**5.0–6.9× 加速**） |

---

## 5. 压测结果对比

### 5.1 场景 A：高频只读压测（100 并发，同库直连对比）

> 以下数据为 **未开启 Redis 缓存（纯 DB 直连）** 下的实机压测结果（来源：[results.json](../../benchmarks/java-migration/results.json)），体现 Java 21 虚拟线程 + HikariCP + 复合索引带来的原生吞吐跃升；在 `compose.yaml` 全栈开启 Redis 7 + Redisson 缓存后，热点岗位详情与图谱读将进一步命中内存缓存至亚毫秒级。

| 服务 / 场景 | 并发 | 总请求 | 成功率 | QPS | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Python FastAPI**（迁移前，`GET /api/v1/jobs/{jobId}`） | 100 | 600 | 100% (0 err) | **215.1** | 441.56 | 446.61 | 620.85 | 660.14 |
| **Java 21 虚拟线程**（迁移后无缓存，`GET /api/v1/jobs/{jobId}`） | 100 | 2,000 | 100% (0 err) | **3,328.5** | **29.25** | **23.17** | **75.76** | **112.44** |
| **提升倍率（无缓存直连）** | — | — | — | **15.47×** | **-93.4%** | **-94.8%** | **-87.8%** | **-83.0%** |
| **Java 21 虚拟线程**（混合读：岗位列表/领域/全景/Dashboard，无缓存） | 100 | 2,000 | 100% (0 err) | **581.3** | 163.81 | 110.92 | 475.71 | 634.98 |

### 5.2 场景 B：Transactional Outbox 1,000 事件吞吐与零丢数验证

| 指标 | 实测值 | 说明 |
| :--- | :---: | :--- |
| 批量写入 1,000 条 `outbox_events` (`job.published`) | **42.69 ms** | 单事务批量写入 |
| `FOR UPDATE SKIP LOCKED`（100/批）认领 + 标记 `processed` + `consumed_events` 幂等入库 | **167.52 ms** | 覆盖全部 1,000 条事件 |
| Outbox 认领与幂等落库吞吐 | **5,969.4 events/s** | 每批 100 条 P95 延迟 **20.36 ms** |
| 端到端消费核对 | **1,000 / 1,000（零丢数）** | 重复投递同一 `event_id` 3 次被 `consumed_events` 主键严格拦截（集成测试已验证） |
| 死信队列告警与重放 (`/api/v1/admin/dlq/replay`) | **PASS** | 模拟 Neo4j 故障入 `outbox_dlq_events`，重放后状态流转为 `replayed` |

### 5.3 场景 C：50 并发评测限流、防重提交与秒级取消

| 验收项 | 实测结果 | 达标判定 |
| :--- | :---: | :---: |
| 50 并发突发提交 `POST /api/v1/evaluation/runs`（租户配额 = 4） | **4 个 `202 Accepted` + 46 个 `429 Too Many Requests`**（0 个 5xx，总耗时 **44.13 ms**） | PASS |
| 运行中取消全部 4 个任务并释放信号量 (`POST /runs/{runId}/cancel`) | 总耗时 **5.17 ms**（远低于 `< 2s` 验收红线） | PASS |
| 10 并发相同 `Idempotency-Key` 防重提交 | 仅创建 **1 个 `run_id`**，其余 9 次命中幂等重放 (`idempotent_replay=true`) | PASS |

---

## 6. JVM G1GC 停顿日志摘要

压测期间 JVM 启动参数：`-Xms256m -Xmx512m -XX:+UseG1GC -XX:MaxGCPauseMillis=100 -Xlog:gc*:file=benchmarks/java-migration/gc.log:time,uptime,level,tags`。

| GC 指标 | 实测值 |
| :--- | :---: |
| 总 GC 停顿次数 | 20 次（含启动期元空间整理与压测期 Young/Mixed GC） |
| Full GC 次数 | **0** |
| 最大单次停顿（Max Pause） | **4.473 ms**（目标 `< 100 ms`） |
| 平均停顿（Avg Pause） | **2.240 ms** |
| 最小停顿（Min Pause） | **0.030 ms** |

```text
GC(0) Pause Young (Normal) (G1 Evacuation Pause) 13M->2M(258M) 1.138ms
GC(2) Pause Young (Normal) (G1 Evacuation Pause) 128M->7M(258M) 3.864ms
GC(4) Pause Remark 15M->15M(256M) 0.776ms
GC(4) Pause Cleanup 17M->17M(256M) 0.047ms
GC(5) Pause Young (Prepare Mixed) (G1 Evacuation Pause) 153M->14M(256M) 4.079ms
GC(6) Pause Young (Mixed) (Metadata GC Threshold) 128M->18M(256M) 4.220ms
```

---

## 7. 自动化测试与兼容性验收

- **Java 单元测试 + PostgreSQL 17 集成测试**（`mvn -s settings.aliyun.xml test`）：**8 / 8 全部通过**，覆盖多租户隔离（`ws_default` vs `ws_isolated_tenant_test`）、全部 16 个迁移只读路由、50 虚拟线程并发限流、Idempotency-Key 去重、Outbox 路由、3 次重复投递幂等、DLQ 落库与重放、匹配编排与归档。
- **前端部署契约校验**（`node frontend/scripts/check-deployment-contracts.mjs`）：**OK**（Nginx CSP/安全头/上传上限/`Host $http_host` 与 `X-Forwarded-Proto` 契约全部保持兼容）。
- **数据库迁移完整性**：未修改任何既有 Alembic 历史迁移，仅追加 `20261216_0100` 与 `20261216_0101`，当前数据库版本平滑升级至 `20261216_0101 (head)`。

# MySQL 8.4 + Canal Adapter + Kafka 迁移后异步任务修复报告

> 日期：2026-12-27
> 范围：在 PostgreSQL → MySQL 8.4、删除 Transactional Outbox / Relay / GraphSyncWorker、引入
> Canal + Kafka 之后，恢复四类异步任务、Java 任务事件、Qdrant 索引消费与 GraphRAG 稀疏检索的业务行为。
> 遵循约束：不恢复 Outbox/Relay/GraphSyncWorker，不新建通用消息表或引入新中间件；每类任务只保留一套
> 权威状态与领取逻辑；所有验证只在隔离测试环境执行，不启动训练或付费模型调用。

## 1. 总体架构

```text
MySQL 8.4 (InnoDB, ROW binlog, binlog_row_image=FULL, GTID)
   │
   ▼
Canal Server 1.1.8 (TCP mode :11111，只做 binlog 解析与位点管理)
   │
   ▼
Canal Adapter 1.1.8 (mode=tcp，加载自定义 OuterAdapter 插件 `kafka`)
   │  FlatMessage JSON，确定性 id，PK 分区键，acks=all + 幂等 Producer
   ▼
Kafka topic `artifex.canal.binlog`（3 partitions）
   ├── Java group `artifex-cdc-aggregator`：增量聚合 / 检查点 / DLQ / reconcile
   └── Python group `artifex-qdrant-indexer`：幂等写 Qdrant → 完成记录 → 连续检查点 → 提交 Offset
```

异步业务任务不再通过消息表唤醒，而是直接由 MySQL 业务状态机 + 租约驱动：

| 任务 | 权威状态 | 领取与恢复 | Worker |
| --- | --- | --- | --- |
| 岗位质量评分 | `extraction_revisions.quality_*` | 同一事务内按 `quality_status='pending'`、`quality_due_at` 领取并写入租约 | `JobQualityScoringWorker` |
| 技能解析 | `import_tasks.resolution_*` | 全局锁串行批次，`resolution_page/resolution_retries/resolution_due_at` 持久化 | `SkillResolutionWorker` |
| Agent 唤醒 | `agent_runs` / `agent_run_leases` / `agent_supervision_sessions` | Run 状态机 + 租约 + `next_attempt_at`，`recover_once()` 统一恢复 | `AgentWorker` |
| 简历文件清理 | `resume_file_deletions` | 硬删除同一事务写所有权快照，按 `due_at` 租约领取，事务外删除对象 | `ResumeWorker` |

## 2. 四类异步任务前后对照

### 2.1 岗位质量评分

**迁移后遗留问题**

- `ExtractionRevisionService` 仍向已删除的 Outbox 写 `job_quality` 唤醒事件，Worker 也按 Outbox
  事件格式恢复、领取、续租和结算，导致新版本发布后无人评分或只能读到历史残留事件。
- 旧语义无法保证只对“当前已发布版本 + 当前抽取版本”评分，也无法阻止旧版本任务覆盖新版本。

**修复后**

- 发起点：`backend/src/artifex/ontology/extraction_revision.py` 创建新版本/人工修订时在同一事务内把
  `ExtractionRevision.quality_status` 置为 `pending`，清空 `quality_owner`、`quality_due_at`、
  `quality_error`；不再写 Outbox。
- 领取：`backend/src/artifex/ingestion/job_quality_worker.py::_claim_next_revision` 只选取同时满足：
  - `jobs.status = published`、`jobs.published_version = job_versions.version`、
    `job_versions.review_status = published`；
  - `jobs.current_extraction_revision_id = extraction_revisions.revision_id`；
  - `extraction_revisions.quality_status = pending` 且 `quality_due_at` 到期；
  - 存在 `job_version_sources.raw_posting_id` 来源快照。
  使用 `FOR UPDATE SKIP LOCKED` 领取，写入 `quality_attempt += 1`、`quality_owner`、
  `quality_due_at = now + lease`，不改写业务 `updated_at` 之外的状态。
- 执行与防陈旧：评分写入前在 `_owned()` 中校验 workspace/job/job_version/revision 仍是当前已发布版本、
  `quality_owner` 与 `quality_attempt` 与本 worker 一致且租约未过期；不满足时放弃写入，不覆盖新版本。
  心跳 `_maintain_lease()` 持续续租，丢失租约时取消执行任务。
- 结算：成功置 `quality_status='succeeded'` 并清空错误；失败记录
  `f"{type(error).__name__}: {error}"`，在重试预算内按指数退避写 `quality_due_at`，耗尽后置
  `failed`；提供商重置时间可延后重试；非暂时性错误立即失败。
- 幂等：评分结果仍走唯一约束/存在性检查的 `_persist_score`；相同版本重复扣取/重放不产生重复评分。

### 2.2 技能解析

**迁移后遗留问题**

- 导入成功只更新 `import_tasks.status='succeeded'`，没有持久化技能解析待办；旧 Worker 依赖
  Outbox `skill_resolution` 事件批量、续页与重试，导致任务永久搁浅。
- 旧全局锁/并发领取逻辑混用 PostgreSQL advisory lock 语义。

**修复后**

- 发起点：`backend/src/artifex/storage/postgres/import_tasks.py::refresh_task_progress` 在任务转为
  `succeeded` 的同一事务内设置 `resolution_status='pending'`、`resolution_page=1`、
  `resolution_retries=0`、`resolution_due_at=current`、`resolution_error=None`；失败/取消任务不进入待办。
- 领取：`backend/src/artifex/ontology/skill_resolution_worker.py` 通过
  `SkillResolutionRunLock`（MySQL 上用 `GET_LOCK`/`IS_USED_LOCK` + 全局连接锁，非连接池 xact
  advisory lock）串行执行；`_pending()` 只读取 `status='succeeded'`、未软删除、
  `resolution_status='pending'` 且到期任务，按 `resolution_due_at, task_id` 取批次，先按最早任务的
  workspace 过滤，保持原有批处理与跨租户隔离。
- 续页：LLM 预算跳过分页时 `_settle(continuation=True)` 增加 `resolution_page` 并设置延迟到期；
  达到 `skill_resolution_llm_max_continuation_pages` 时标记 `failed`。
- 重试/取消：失败写 `resolution_error` 与 `resolution_retries`，未耗尽按共享
  `capped_exponential_backoff` 重排 `resolution_due_at`，耗尽置 `failed`；Worker 崩溃时全局锁释放后
  任务仍为 `pending`，下一持有者自动接管，不会滞留。取消任务/软删除任务不会被 `_pending()` 选中。
- 完成：成功置 `resolution_status='succeeded'` 并清空错误，技能合并继续走现有幂等事务与证据合并路径。

### 2.3 Agent 唤醒

**迁移后遗留问题**

- `CreateAgentRun`、用户确认、输入、取消等入口仍写 Outbox wakeup；Worker 依赖 Outbox 轮询唤醒，
  `recover_once()`/Run 租约/重试预算链路未统一，崩溃后 Run 可能无人接管。
- `waiting_input` / 等待人工确认的 Run 若被误领，会违反“人工确认前不自动恢复”的约束。

**修复后**

- 发起点：`backend/src/artifex/agent/control.py` 与 `action_service.py` 在创建/恢复/用户确认/发送输入/
  取消等状态转换事务内设置 Run 的 `next_attempt_at`（或对等待态清空/保留等待语义），不再生成 Outbox
  wakeup 事件。
- 单一领取：`AgentWorker.run()` 只保留 `_poll_runs()` 一个循环，每轮调用 `recover_once()`；
  `run_once()` 只是别名。`recover_once()` 在一次数据库事务内：
  1. 结算耗尽恢复预算的 Run 并发布失败摘要；
  2. 领取待人工修复且无摘要的 Run；
  3. 通过 `claim_recoverable_run()` 领取已到期、无活跃租约且不在 waiting 状态的 Run；
  使用 MySQL `CURRENT_TIMESTAMP(6)` 比较 `next_attempt_at`，避免秒级精度丢失。
- 租约/重试预算：沿用 `agent_run_leases` 租约 fencing、`max_recoveries` 与 `next_attempt_at` 退避；
  租约续租失败/丢失时按现有 fenced 结算处理，过期租约由下一 Worker 恢复；同一 Run 同时只有一个有效
  执行者。
- 状态覆盖：`waiting_input`/等待用户确认的 Run 不进入自动领取；用户提交输入/确认事务更新
  `next_attempt_at` 后才重新可领取；取消路径置终态并清理等待动作；崩溃重启后由租约过期 + 状态机恢复。
- LLM checkpoint 改为 MySQL 驱动：`backend/src/artifex/agent/checkpoint_postgres.py` 使用
  `langgraph-checkpoint-mysql[aiomysql]` 的 `AIOMySQLSaver`，`backend/tools/setup_agent_checkpoints.py`
  负责幂等建表与 `probe_mysql_checkpoints` 探活；Compose `migration` 服务启动前执行该工具。

### 2.4 简历文件清理

**迁移后遗留问题**

- 硬删除后直接调用本地/对象存储删除，事务回滚仍可能已删文件；解析仍在引用同一 object key 时也可能误删。
- 旧清理逻辑依赖 Outbox/GraphSync 事件，删除后无人清理或重复清理报错。

**修复后**

- 发起点：`backend/src/artifex/ingestion/resume_service.py::delete` 在硬删除事务内收集主文件、所有
  `ResumeParseRun.source_object_key` 与页面预览 key，按 `(deletion_id, workspace_id, resume_id, object_key)`
  写入 `resume_file_deletions`（`models/resume.py::ResumeFileDeletion`）。仅当包含硬删除的事务提交后，
  这些待办才可见；事务回滚则待办与硬删除一起回滚，文件不会被删除。
- 清理：`backend/src/artifex/ingestion/resume_worker.py` 每轮先执行 `_cleanup_next_file()`，再走原有
  解析领取路径（`_claim_next()`/`claim_next` 保持不变）。清理领取用 `FOR UPDATE SKIP LOCKED` 设置
  `attempts += 1` 与租约 `due_at`，避免多 Worker 重复处理。
- 安全校验：`_owned_object_key` 要求非空 workspace/resume、相对 POSIX 路径、无 `..`/反斜杠、至少三段且
  位于 `resumes/<resume_id>/` 下；非法记录直接结算删除待办避免死循环。全局检查
  `Resume.resume_id/object_key` 与 `ResumeParseRun.resume_id/source_object_key` 是否仍被引用（跨租户），
  仍被引用则跳过删除并删除待办。
- 删除与幂等：引用/所有权校验通过后在数据库事务外调用 `_file_storage.delete(object_key)`；
  `FileNotFoundError` 视为成功；其他错误写 `last_error` 并按 `min(2^attempt, 300)` 秒重排 `due_at`；
  成功结算需 `attempts` 匹配且存在才删除待办，重复执行/缺失文件安全。

## 3. Java 任务事件与异步发送核对

- 核对 `TaskEventPublisher`、`ImportService`、`EvaluationService`、`artifex.tasks.events`：
  迁移后任务完成均由 MySQL 状态机 + Python Worker 领取，不存在 `artifex.tasks.events` 的生产消费者。
- 原 `TaskEventPublisher` 在数据库事务提交前/后调用 Kafka `send` 异步 API，未等待 Broker 确认，
  不能保证发送与事务一致；事务回滚也可能已发出事件。删除
  `backend-java/src/main/java/com/artifex/cdc/TaskEventPublisher.java` 及 `ImportService` /
  `EvaluationService` 中调用，移除 `ArtifexProperties.KafkaProperties.tasksEventsTopic`、
  `application.yml` 与 `.env.example` 中 `ARTIFEX_KAFKA_TASKS_TOPIC`。没有新增调度器或替代消息路径。
- 保留真实 CDC 链路：Canal Adapter 插件在 Kafka `send().get()` 成功后才返回并 ACK Canal 批次；
  Java `CanalKafkaCdcConsumer` 以 `MANUAL_IMMEDIATE` 在增量聚合与检查点事务提交后 `acknowledge()`，
  未提交/失败会回滚到 Kafka 重试并进入 DLQ。

## 4. Qdrant 索引消费修复

### 4.1 处理顺序与崩溃窗口

文件：`backend/src/artifex/rag/evidence_projection_worker.py`

旧顺序 `_try_mark_consumed` → 投影 Qdrant 存在崩溃窗口：完成记录已写、Qdrant 尚未写入时进程崩溃，
Kafka Offset 未提交，重启重放会因“已完成”跳过投影，造成永久缺索引。

新顺序：

1. 解析并校验批次，按投影目标合并（同一 job/skill/document 多条事件只投影最新状态）。
2. 幂等写 Qdrant：使用稳定 Point ID 的 Upsert/Delete（含版本/证据变更），失败按重试上限退避重试。
3. 成功投影后，在 MySQL 事务内写 `cdc_consumed_events` 完成记录、按分区累计 `processed_events`，
   并用 `COALESCE(last_event_id, ...)` 更新 `cdc_consumer_checkpoints` 的连续位点。
4. 返回后由 `_consume()` 提交对应分区的 Kafka Offset（`records[-1].offset + 1`），重启从已提交 Offset 续读。
5. 校验失败或重试耗尽的记录：先持久化可重放的死信到 MySQL `cdc_dlq_events`（Kafka DLQ 可用时同时发送），
   再推进该分区检查点并提交 Offset；Kafka 不可用时仍保留 MySQL 死信行供重放。

崩溃窗口覆盖：Qdrant 写完但 MySQL 未写完成记录/未提交 Offset → 重放同一稳定 Point ID 幂等 Upsert；
MySQL 完成记录写完但 Offset 未提交 → 重放先查完成记录跳过投影，仅补齐检查点/Offset。
每个分区只持久化该批次中连续处理的最后 Offset，未处理的后续分区/记录不会越界推进。

### 4.2 GraphRAG 稀疏检索迁移到 Qdrant 内置 BM25

- Qdrant 升级至 `v1.21.0`，Collection 同时创建命名向量 `dense` 与 `bm25`
  （`Modifier.IDF` + `Document(model="Qdrant/bm25")`，`Prefetch` + `Fusion.RRF` 混合检索）。
- `backend/src/artifex/storage/qdrant/evidence.py` / `catalog.py`、`rag/hybrid_retrieval.py`、
  `api/routers/evidence.py`、`rag/workspace_retrieval_readiness.py`、`ioc/provider.py` 等路线全部切换到
  `SparseBm25EvidenceRetriever`（查询 Qdrant 内置稀疏 BM25），移除了 PostgreSQL `TSVECTOR`、
  `search_text`/`search_vector`、GIN 索引与 `websearch_to_tsquery`/`ILIKE` 回退。
- `storage/postgres/evidence_retrieval.py` 只保留按 ID 批量读取与图 ID 校验；混合检索不再回退到数据库全文搜索。

## 5. Canal Adapter → Kafka

- 用户要求：**Canal 通过 Adapter 接入 Kafka，不能由 Canal Server 直接输出 Kafka**。
- 核对上游 `canal/canal-adapter:v1.1.8`：`client-adapter` 只提供 logger/rdb/es/hbase/kudu/phoenix/
  tablestore/clickhouse 输出插件，没有 Kafka 输出适器（`connector.kafka` 仅用于消费端连接）。
- 因此在 `deployments/canal-adapter/kafka-plugin/` 实现自定义 `OuterAdapter` SPI 插件
  `com.artifex.canaladapter.kafka.KafkaOuterAdapter`（扩展名 `kafka`）：
  - 消费 Canal TCP FlatMessage（`Dml`），输出字段与 Canal FlatMessage 兼容
    （`id/database/table/type/es/ts/isDdl/pkNames/data/old`）；
  - 由 DML 内容生成确定性数字 `id`（不含 `ts` 与 Kafka offset），支持 Adapter 批次重放下游去重；
  - 按 `partitionHash`（各实体主键）设置 Kafka Record Key 并保持同实体同分区；
  - Kafka Producer 配置 `acks=all`、`enable.idempotence=true`、`retries=2147483647`、同步
    `Future.get()` 等待 Broker 确认；失败抛出异常使 Adapter 回滚当前批次并重试（`retries: -1`）。
- `deployments/canal/canal.properties` 使用 `serverMode=tcp`（不启用原生 Kafka 输出）；Canal 实例过滤范围
  覆盖业务表并排除 `cdc_*`、`agg_*`、`mysql_advisory_locks`、`checkpoint_*`，消费端写入不会回环 CDC。
- `deployments/canal-adapter/application.yml` 只保留 `mode: tcp` 与唯一 `outerAdapters: name: kafka`；
  `Dockerfile` 多阶段构建插件 JAR 并复制到 `/home/admin/canal-adapter/plugin/`，`compose.yaml` 使用
  本地构建镜像 `artifex-canal-adapter:${ARTIFEX_IMAGE_TAG:-local}`。
- `.dockerignore` 白名单包含 `deployments/canal-adapter/**`，确保 Docker 构建上下文可读取插件源码。
- 已删除未使用的 RDB 镜像表适配器配置 `deployments/canal-adapter/rdb/artifex_job_catalog.yml`。

## 6. MySQL 8.4 Schema 与迁移

- `database/mysql/my.cnf`：开启 ROW binlog、FULL row image、GTID，并启用
  `mysql_native_password=ON`（Canal Server 1.1.8 内置 mysql-connector-java 5.1.48 需要）。
- `database/mysql/schema.sql`：修正 `job_quality_evaluations` / `generated_job_quality_evaluations`
  分数字段为 `DECIMAL(5,2)`、`import_tasks.progress` 为 `DECIMAL(5,4)`；删除不再使用的
  `agg_job_cdc_mirror` 表；保留 143 张表基线（其中 135 张与 Python ORM `Base.metadata` 完全对齐，
  其余为 Java CDC 聚合/幂等/检查点/DLQ/锁表与 `artifex_sequence_counters`）。
  同时补齐测试/生产暴露的关键约束：`data_sources` 名称类型唯一键、`match_results` workspace/match
  唯一键与 agent provenance/score CHECK、21 个非 partial 唯一索引（Job/JobVersion/Skill/Evidence 等）、
  `job_status_observations` 与 `job_status_refresh_states` 的 14 个 CHECK 约束，避免 MySQL 下重复数据或
  非法状态被静默接受。
- `database/mysql/02_async_tasks.sql`：可重复执行的运行时迁移：
  - 新增 `mysql_advisory_locks` 事务锁表，替代 PostgreSQL `pg_advisory_xact_lock`（MySQL `GET_LOCK`
    是连接级锁，连接回池会泄漏）；新增 `artifex_sequence_counters` 表为 `job_number_seq` 提供
    事务安全的自增计数（`LAST_INSERT_ID` + 行锁），替代 PostgreSQL sequence；
  - 幂等补齐 `import_tasks.resolution_*`、`extraction_revisions.quality_*`、`entity_evidences` 运行时字段；
  - `agent_run_events.stream_sequence` 与触发器、`job_content_relations` 跨来源约束触发器；
  - 回填旧已成功导入任务与当前已发布版本为 `pending`，使升级后无需历史事件也能被新 Worker 领取；
  - 补齐 59 张缺失的 Python ORM 建表语句（跳过超出 MySQL 索引长度限制的索引），修正 3 张表的
    `AUTO_INCREMENT` 主键（`resume_skill_aliases.alias_id`、`skill_pair_reviews.review_id`、
    `job_discovery_occurrences.occurrence_id`）；
  - 幂等补齐上述唯一约束/CHECK 约束与现有库的常量迁移（全部通过 `information_schema` 存在性判断，
    可重复执行）。
- Python 数据访问层保留 `storage/postgres` 包名，实际通过 SQLAlchemy 兼容 MySQL；
  `storage/postgres/sql_dialect.py` 提供方言判断、事务锁、`INSERT IGNORE`、`mysql_null_ordering`
  等受控辅助。本次修复与集成回归触达路径中的 PG 专用 SQL（advisory lock、`distinct_on`、`FILTER`、
  `clock_timestamp`、`TSVECTOR`、`similarity`、`NULLS FIRST/LAST`、`VALUES (...)` 更新连接、
  `UPDATE ... RETURNING`、PG upsert/`nextval`）已改为方言安全实现或 MySQL 分支：
  - `extractions.py` 图投影批量完成/失败更新改用 MySQL 行锁 ORM 更新（原 `VALUES` 派生表连接与
    `RETURNING` 在 MySQL 不可用）；
  - `matching.py`、`source_discovery.py`、`job_status.py`、`ecosystem_trends.py`、`ecosystem_skill_candidates.py`
    的批量 upsert/ignore 增加 MySQL `ON DUPLICATE KEY UPDATE` / `INSERT IGNORE` 分支；
  - `jobs.py` 搜索去掉 MySQL 不支持的 `similarity()`/`%` 运算符排序（保留 PG 分支），`NULLS LAST`
    使用 `mysql_null_ordering`；`job_service.py` 岗位编号在 MySQL 使用序列表；
  - 全部集成测试（含原 `*_postgres.py` 命名测试，实际按 `db_dialect=mysql` 运行）已改为共享隔离
    MySQL 测试库上的清理-种子-断言模式，`_set_search_path` 在 MySQL 下无操作。
- Agent checkpoint：`backend/tools/setup_agent_checkpoints.py` 新增 MySQL 分支（`GET_LOCK` +
  `AIOMySQLSaver.setup` + `probe_mysql_checkpoints`），`compose.yaml` 的 `migration` 服务执行该步骤。
- CI：`.github/workflows/ai_pr_review.yml` 的 `backend-check` 从 PostgreSQL service/alembic 切换为
  MySQL 8.4 service，先应用 `schema.sql`（去除硬编码 `USE artifex` 以指向隔离库）与
  `02_async_tasks.sql`，再运行 `tests/integration`，并校验表数量不少于 140 且已移除旧 Outbox/镜像表。

## 7. 验证命令与结果

> 所有外部依赖均为隔离实例：MySQL 8.4.13 `127.0.0.1:23801`（数据目录 `/tmp/artifex-fix/mysql-data`）、
> Kafka 4.4.0 KRaft `127.0.0.1:23902`、Qdrant v1.21.0 `127.0.0.1:23874`、Canal Server 1.1.8 TCP
> `:11111`、Canal Adapter 1.1.8 `:8082`。未连接任何共享/生产环境。

### 7.1 Python 单元测试（无外部依赖时跳过外部依赖用例）

```bash
cd backend
uv run pytest tests/unit -q
```

结果：`3637 passed, 1 skipped`（无失败；外部依赖用例由环境变量显式开启）

### 7.2 全量隔离集成回归（MySQL 8.4 + 真实 Kafka/Qdrant/Canal）

```bash
cd backend
ARTIFEX_RUN_POSTGRES_INTEGRATION=1 \
ARTIFEX_MYSQL_HOST=127.0.0.1 ARTIFEX_MYSQL_PORT=23801 \
ARTIFEX_MYSQL_USER=root ARTIFEX_MYSQL_PASSWORD= \
ARTIFEX_MYSQL_DB=artifex_async_test \
ARTIFEX_TEST_MYSQL_HOST=127.0.0.1 ARTIFEX_TEST_MYSQL_PORT=23801 \
ARTIFEX_TEST_MYSQL_USER=root ARTIFEX_TEST_MYSQL_PASSWORD= \
ARTIFEX_TEST_MYSQL_DB=artifex_async_test \
ARTIFEX_TEST_KAFKA_BOOTSTRAP=127.0.0.1:23902 \
ARTIFEX_TEST_QDRANT_URL=http://127.0.0.1:23874 \
ARTIFEX_TEST_CANAL_E2E=1 ARTIFEX_TEST_CANAL_DB=artifex \
uv run pytest tests/integration -q
```

结果：`60 passed, 4 skipped`（跳过项为 3 个需公网的 websearch 用例 + 1 个需真实 LLM 的用例）。
仅提供 MySQL 环境（模拟 CI，无 Kafka/Qdrant/Canal）时：`57 passed, 7 skipped`。

其中以下四类异步任务 + Qdrant + DLQ 用例单独复跑亦全部通过（16 passed）：

```bash
cd backend
ARTIFEX_TEST_MYSQL_PORT=23801 \
ARTIFEX_TEST_MYSQL_USER=root \
ARTIFEX_TEST_MYSQL_PASSWORD= \
ARTIFEX_TEST_MYSQL_DB=artifex_async_test \
ARTIFEX_TEST_KAFKA_BOOTSTRAP=127.0.0.1:23902 \
ARTIFEX_TEST_QDRANT_URL=http://127.0.0.1:23874 \
uv run pytest \
  tests/integration/test_mysql_async_task_paths.py \
  tests/integration/test_mysql_async_tasks.py \
  tests/integration/test_qdrant_bm25_real.py \
  tests/unit/test_kafka_qdrant_indexer.py -q
```

覆盖用例：

- `test_mysql_async_task_paths.py`（10）：
  - Qdrant 投影写前/写后崩溃重放均不跳过投影；
  - 人工修订 → 质量评分 pending → 幂等完成；陈旧版本无法覆盖新版本；
  - 导入成功 → 技能解析 pending → 重试/续页 → 真实技能合并（`Excel` / `Microsoft Excel`）；
  - Agent 创建/等待输入/用户确认/取消；多 Worker 并发单领取与过期租约恢复；MySQL checkpoint 建表与资源；
  - 简历删除事务回滚不删文件、提交后清理、引用保护、非法 key 安全结算；
  - Kafka 不可用时 DLQ 落 MySQL 可重放记录并推进分区检查点。
- `test_mysql_async_tasks.py`（3）：运行库无 Outbox/旧镜像表、Qdrant 崩溃重放。
- `test_qdrant_bm25_real.py`（2）：真实 Qdrant v1.21.0 的 Evidence 投影增改删 + 稠密/稀疏 BM25 混合，
  以及 Catalog 的 BM25/混合/更新/归档。
- `test_kafka_qdrant_indexer.py`（1）：真实 Kafka 投递 Canal 事件到 Qdrant 索引 Worker，微批合并、
  每分区检查点与删除投影。

结果：`16 passed`（10 + 3 + 2 + 1）

### 7.3 真实 MySQL → Canal Server → Canal Adapter → Kafka

先构建插件并使用 Maven 产物重启隔离 Adapter 发行包（日志确认
`ARTIFEX Canal Kafka adapter initialized ...` 与 `Load canal adapter: kafka succeed`）：

```bash
cd deployments/canal-adapter/kafka-plugin
mvn -s ../../../backend-java/settings.aliyun.xml -q -DskipTests package
# 将 target/artifex-canal-kafka-adapter.jar 放入隔离 Adapter 的 plugin/ 后重启

cd backend
ARTIFEX_TEST_CANAL_E2E=1 ARTIFEX_TEST_CANAL_DB=artifex \
ARTIFEX_TEST_MYSQL_PORT=23801 ARTIFEX_TEST_MYSQL_USER=root \
ARTIFEX_TEST_MYSQL_PASSWORD= ARTIFEX_TEST_KAFKA_BOOTSTRAP=127.0.0.1:23902 \
uv run pytest tests/integration/test_canal_adapter_kafka_e2e.py -q
```

结果：`1 passed`。真实执行 `jobs` 表 `INSERT / UPDATE / DELETE`，断言 Kafka 收到 3 条
`INSERT/UPDATE/DELETE` 事件、同一分区、Key 为 `job_id`、`database/table/pkNames/isDdl/data` 字段完整、
更新后内容正确；对 `mysql_advisory_locks` 与 `cdc_consumed_events` 的写入不产生任何 Kafka 消息（无回环）。

### 7.4 Java 21 单元 + MySQL 集成 + 内嵌 Kafka 闭环

```bash
cd backend-java
JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home \
PATH=/opt/homebrew/opt/openjdk@21/bin:$PATH \
ARTIFEX_MYSQL_HOST=127.0.0.1 ARTIFEX_MYSQL_PORT=23801 \
ARTIFEX_MYSQL_USER=root ARTIFEX_MYSQL_PASSWORD= \
ARTIFEX_MYSQL_DB=artifex_java_test \
mvn -s settings.aliyun.xml test
```

隔离库 `artifex_java_test` 由 `schema.sql` + `02_async_tasks.sql` +
`benchmarks/java-migration/seed_benchmark_data.sql` 新建。结果：`Tests run: 9, Failures: 0, Errors: 0`，
覆盖健康/ROW binlog、多租户隔离、Canal FlatMessage 经 Kafka 消费写入增量聚合与检查点、3 次重放幂等、
DLQ 重放、聚合漂移恢复、评测并发与匹配、原 `TaskEventPublisher` 路径已移除。

### 7.5 Schema 与 ORM 一致性

隔离库重新执行 `schema.sql` + `02_async_tasks.sql` 两次（验证可重复执行）：

- 表数量 143；`outbox_events` / `outbox_dlq_events` / `agg_job_cdc_mirror` 均为 0；
- 触发器 2 个；`extraction_revisions.quality_status`、`import_tasks.resolution_status`、
  `agent_runs.next_attempt_at` 均存在；`data_sources` 唯一键、`match_results` 3 个约束、
  job status 14 个 CHECK、21 个新增唯一约束与 3 个 AUTO_INCREMENT 主键均存在；
- Python ORM `Base.metadata` 共 135 张表，数据库缺失列 0；额外表为 Java CDC/锁表/序列表。

### 7.6 静态检查

```bash
cd backend && uv run ruff check src tests tools
git diff --check
```

结果：通过（无告警/空白错误）。

## 8. 验证边界

- 所有 MySQL/Kafka/Qdrant/Canal 验证均使用本机隔离进程与隔离数据库/临时目录，未修改已有业务数据、
  线上配置或共享 Kafka 位点；嵌入式 Kafka 仅用于 Java 测试。
- 没有启动真实训练、GPU 推理或付费模型调用；质量评分、技能解析使用既有确定性/桩测试替身，真实
  外部依赖只验证持久化、状态机、租约、事务与消息链路。
- Canal SQL 过滤范围、Kafka 事件字段、分区键与无回环在真实 MySQL binlog + Canal Server + Adapter
  发行包（加载 Maven 构建插件 JAR）上验证；未在本次环境执行 Docker 镜像构建本身（本机无 Docker 守护进程），
  但 `compose.yaml` 构建上下文与 Dockerfile 路径已按仓库结构核对。
- Java 测试使用 Java 21（本机默认 Java 27 下 Mockito 不支持，仅测试运行环境问题，非代码问题）。
- 语义索引/向量生成在真实 Qdrant 测试中使用固定确定性小向量，未调用线上 Embedding 服务。

## 9. 已知残余风险与后续建议

1. **自定义 Adapter 插件维护成本**：`KafkaOuterAdapter` 依赖 Canal Adapter 1.1.8 `OuterAdapter` SPI
   与 shade 的 Kafka 3.8.1/fastjson2；升级 Canal Adapter 或 Kafka 客户端时需回归插件编译与真实
   MySQL→Canal→Adapter→Kafka 测试。
2. **Docker 构建未实机执行**：需在具备 Docker 的环境执行 `docker compose build canal-adapter` 验证
   镜像内 Maven 依赖下载与插件目录权限（本次仅验证 Maven 构建 JAR + 发行包加载）。
3. **非核心模块仍有 PG 专用 SQL 分支待清理**：如 `identity.py` 的头像/邀请/登录限流 upsert、
   `role_capability_supplement.py` 的批量插入、`fields.py` 的 `from_select + on_conflict + returning`
   以及 `jobs.py::count_current_version_skills` 的聚合 `FILTER`，本次四类异步任务与全量现有集成测试
   未触达这些路径，生产启用前应继续按 MySQL 方言补齐。旧命名集成测试已适配 MySQL：原 `tests/integration/*_postgres.py` 命名的 10 个文件已改为
   MySQL 8.4 可运行并全部通过；其中依赖已删除 Outbox/GraphSync 事件的断言已改为验证新状态机/图投影
   状态。仍保留部分 PostgreSQL 专有 partial unique index 与 ORM CHECK 约束（MySQL 不支持 partial
   index，未逐条移植其余 CHECK），若后续需要 MySQL 与 ORM 约束完全等价，应补齐等价触发器/生成列约束。
4. **轮询负载**：Outbox 删除后四类 Worker 依赖数据库状态轮询与到期索引；已有 `quality_due_at`、
   `resolution_due_at`、`next_attempt_at`、`due_at` 索引与可配置 poll interval，生产需按吞吐调整
   轮询间隔/批量大小并监控领取延迟。
5. **Qdrant Kafka 不可用时的死信恢复**：死信会落 MySQL `cdc_dlq_events` 并推进 Offset；恢复后需通过
   现有 Java `/api/v1/admin/cdc/dlq` 管理端点或运维脚本重放（Python DLQ topic 发送失败仅记录日志），
   建议补充自动重放运维手册。
6. **MySQL advisory lock 表**：事务锁依赖 `mysql_advisory_locks` 主键冲突与事务回滚清理，需确保所有
   并发锁路径都通过 `acquire_transaction_locks`；如直接使用 `GET_LOCK` 必须配对释放。

## 10. 迁移与回滚说明

### 迁移步骤

1. 备份 MySQL；停止旧版 Worker（Job Quality / Skill Resolution / Agent / Resume）。
2. 执行 `database/mysql/schema.sql`（全新环境）或直接对旧库重复执行 `database/mysql/02_async_tasks.sql`；
   `02` 幂等，回填旧 `import_tasks` 成功任务与当前已发布 `extraction_revisions` 为 `pending`。
3. 运行 `cd backend && uv run python tools/setup_agent_checkpoints.py` 初始化/校验 LangGraph MySQL checkpoint 表。
4. 启动新版 Python Worker 与 Java 后端；配置 Canal Server（TCP）与 Canal Adapter（加载 Kafka 插件）。
5. 观察 `extraction_revisions.quality_status` / `import_tasks.resolution_status` / `agent_runs.next_attempt_at` /
   `resume_file_deletions` 待办被领取并完成，监控 `cdc_consumer_checkpoints`、`cdc_dlq_events`。

### 回滚说明

- 本次 schema 变更以新增列、新增 `resume_file_deletions` / `mysql_advisory_locks` 表和可重复迁移为主，
  不删除业务表；应用回滚时可保留新增列/表（旧应用忽略），无需立即 DROP。
- 因 `schema.sql` 已移除 `outbox_events`/`outbox_dlq_events` 且旧 Outbox/Relay/GraphSyncWorker 代码已删除，
  无法仅回滚应用代码回到旧 Outbox 架构；回滚需使用迁移前完整数据库备份 + 上一版本发布包，并同时恢复
  旧的 Canal/任务配置。
- 回滚前先停止新版 Worker，避免遗留 `pending` 状态继续被消费；Kafka 消费位点回退需在隔离验证后执行，
  不可直接改写共享集群位点。

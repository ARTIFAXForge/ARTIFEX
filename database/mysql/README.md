# ARTIFEX MySQL 8.4 数据库设计（Binlog CDC + 增量聚合）

> **架构变更**：系统事实库已由 PostgreSQL 17 迁移至 **MySQL 8.4 (InnoDB, utf8mb4)**，彻底删除 `outbox_events` / `outbox_dlq_events` 轮询表，改为 **MySQL Row-Based Binlog → Alibaba Canal Server (TCP) → Canal Adapter（Kafka 输出插件）→ Apache Kafka → 增量聚合 / Qdrant 索引** 架构。

## 目录结构

- `my.cnf`：MySQL 8.4 配置（`log-bin`、`binlog_format=ROW`、`binlog_row_image=FULL`、`gtid_mode=ON`、`mysql_native_password=ON`）。Canal Server 1.1.8 内置的 MySQL 5.1.48 驱动需要 native-password 握手；MySQL 8.4 默认关闭该插件，因此配置中显式启用。
- `init/01_canal_user.sql`：初始化 Canal 专用复制账号（`SELECT, REPLICATION SLAVE, REPLICATION CLIENT`）。
- `schema.sql`：全量业务事实库基线（核心业务表、知识表、复合/覆盖索引、CDC `cdc_*` 幂等/检查点/死信表、增量聚合 `agg_*` 表、默认 `ws_default` 租户种子）。
- `02_async_tasks.sql`：**Python 异步任务运行时迁移（可重复执行）**，在 `schema.sql` 之后应用。包含：
  - Agent / Resume / Extraction / Job Quality / Skill Resolution 等运行时表与字段
  - `mysql_advisory_locks`：MySQL 事务级锁表，替代 PostgreSQL `pg_advisory_xact_lock`（`GET_LOCK` 是连接级锁，连接回到连接池会泄漏）
  - `artifex_sequence_counters`：岗位编号 `job_number_seq` 的 MySQL 事务安全计数表
  - 缺失的 Python ORM 表（认证、数据源发现、演化、匹配等）与缺失的 `AUTO_INCREMENT` 主键修正
  - `import_tasks.resolution_*`、`entity_evidences` 运行时字段（幂等 `ALTER`，重复执行安全）
  - 关键唯一约束（`data_sources`、`match_results`、核心业务表 21 个非 partial 唯一索引）与 CHECK 约束（`match_results` provenance/score、`job_status_observations` / `job_status_refresh_states`）
  - MySQL 触发器：`agent_run_events` 的 `stream_sequence` 分配、`job_content_relations` 跨来源约束
  - 一次性回补：将历史已成功的导入任务 / 已发布当前抽取修订标记为待技能解析、待质量评分

## 初始化命令

```bash
# 新库：按顺序执行基线 + 运行时迁移
mysql -u root -p < database/mysql/init/01_canal_user.sql
mysql -u root -p < database/mysql/schema.sql
mysql -u root -p artifex < database/mysql/02_async_tasks.sql

# Agent LangGraph MySQL checkpoint 表（独立工具，可重复执行）
cd backend && uv run python tools/setup_agent_checkpoints.py
```

已有旧版 MySQL 基线的环境只需重新执行 `02_async_tasks.sql`（可重复执行）并运行 `tools/setup_agent_checkpoints.py`。若历史数据已经存在重复键，新增唯一约束会按 MySQL 行为失败，需先清理重复数据再迁移。PostgreSQL 迁移链保留在 `database/postgres/` 仅作历史归档。

隔离集成测试命令与验收结果见 [`docs/architecture/mysql-cdc-async-tasks.md`](../../docs/architecture/mysql-cdc-async-tasks.md)。

## 异步任务状态与恢复

- **岗位质量评分**：`extraction_revisions.quality_status`（`pending`/`succeeded`/`failed`）+ `quality_owner` / `quality_due_at` 租约；只领取当前已发布岗位版本、当前抽取修订且存在岗位来源绑定的待评分项；持久化前再次校验租约与当前版本，旧版本结果不会覆盖新版本。
- **技能解析**：`import_tasks.resolution_status` / `resolution_page` / `resolution_retries` / `resolution_due_at`；导入任务转 `succeeded` 时同事务置 `pending`，Worker 通过数据库连接级全局锁单实例执行，保留分批、续页、重试与取消语义。
- **Agent**：Run + Supervision + Lease 状态机；Worker 从 `agent_runs` 按 `next_attempt_at` + 租约领取（`recover_once`），等待人工输入/决策的 Run 不会自行恢复；用户回答或审批通过后置 `queued` 并刷新 `next_attempt_at` 唤醒；取消优先于结果结算。Checkpoint 表由 `tools/setup_agent_checkpoints.py` 维护。
- **简历文件清理**：`resume_file_deletions` 记录随简历硬删除同事务写入对象键归属快照；Worker 提交后才删除文件，校验租户/路径归属与全局存活引用，缺失文件、重复记录与非法路径安全处理。
- **Qdrant 索引**：Kafka 消费组 `artifex-qdrant-indexer` 先幂等写 Qdrant（稳定 Point ID），成功后再写入 `cdc_consumed_events` 并推进每分区连续检查点；失败重试耗尽后先落 `cdc_dlq_events`（可重放）再推进 Offset；由 Canal Adapter 提供的确定性 `id` 保证适配器批次重放同样可去重。

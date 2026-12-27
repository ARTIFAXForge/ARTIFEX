# ARTIFEX Canal Server + Canal Adapter → Kafka

## 组件链路

```text
MySQL 8.4 (ROW Binlog + GTID)
   │
   ▼
Canal Server (canal/canal-server:v1.1.8, serverMode=tcp, :11111)
   │  纯 Binlog 解析与位点跟踪
   ▼
Canal Adapter (artifex-canal-adapter, mode=tcp, :8082)
   │  通过自定义 Kafka Output Plugin 输出 FlatMessage JSON（acks=all + 幂等 Producer）
   ▼
Apache Kafka Topic: artifex.canal.binlog (3 partitions)
   ├──► artifex-cdc-aggregator (Java 21): 原子增量聚合 + Neo4j + Redis 失效 + 检查点/DLQ/reconcile
   └──► artifex-qdrant-indexer (Python): 微批削峰 + TEI → Qdrant v1.21.0 (Dense + 原生 Sparse BM25)
```

## 为什么需要自定义插件

上游 Canal Adapter 1.1.8 的 `client-adapter` 模块只提供 `logger` / `rdb` / `es*` / `hbase` / `kudu` / `phoenix` / `tablestore` / `clickhouse` 输出插件，**没有 Kafka 输出适配器**（`connector.kafka` 在 Adapter 中仅作为 Kafka *消费* 连接器）。直接配置 `name: kafka` 无法加载扩展。

因此本目录提供 `kafka-plugin/`（`com.artifex:canal-adapter-kafka-plugin`）：

- 实现 Canal Adapter `OuterAdapter` SPI，扩展名 `kafka`；
- 消费 Canal TCP FlatMessage（`Dml`）后，向 Kafka 发布与 Canal 原生 FlatMessage 兼容的 JSON（`id/database/table/type/es/ts/isDdl/pkNames/data/old`）；
- 按 `application.yml` 的 `partitionHash` 以实体主键作为 Kafka Record Key 并同分区路由；
- `acks=all`、`enable.idempotence=true`，同步等待 Broker 确认后才返回，Adapter 随后才 ACK Canal 批次；失败时 Adapter 回滚并重试（`retries: -1`），避免丢数；
- 生成基于 DML 内容的确定性数字 `id`（不含 `ts` 与 Kafka offset），使 Adapter 批次重放时下游（Java `CdcConsumedEvent` / Python `cdc_consumed_events`）仍可幂等去重；
- 已移除未使用的 RDB 镜像表适配器（每个事件都额外回写 MySQL 只会增加成本）。

## 配置与构建

- `application.yml`：`mode: tcp`，`canal.tcp.server.host: canal-server:11111`，外层 `outerAdapters` 仅保留 `name: kafka`。
- `Dockerfile`：多阶段构建 `kafka-plugin` JAR，并复制到 `canal/canal-adapter:v1.1.8` 的 `/home/admin/canal-adapter/plugin/`。
- Compose 中 `canal-adapter` 使用本地构建镜像 `artifex-canal-adapter:${ARTIFEX_IMAGE_TAG:-local}`。

## 监听范围

监听：`jobs`, `job_versions`, `job_version_skills`, `skills`, `occupation_fields`, `import_tasks`, `evidences`, `entity_evidences`, `knowledge_documents`, `knowledge_versions`, `evaluation_runs`。
黑名单排除 `cdc_*`、`agg_*`、`mysql_advisory_locks`、`checkpoint_*`，消费端写入不会回环触发 CDC。

## 隔离验证

已在隔离 MySQL 8.4 + Canal Server 1.1.8 + Canal Adapter 1.1.8 + Kafka 4.4.0 上验证真实 `INSERT / UPDATE / DELETE`：

```bash
ARTIFEX_TEST_CANAL_E2E=1 ARTIFEX_TEST_CANAL_DB=artifex \
ARTIFEX_TEST_MYSQL_PORT=23801 ARTIFEX_TEST_MYSQL_USER=root \
ARTIFEX_TEST_MYSQL_PASSWORD= ARTIFEX_TEST_KAFKA_BOOTSTRAP=127.0.0.1:23902 \
cd backend && uv run pytest tests/integration/test_canal_adapter_kafka_e2e.py
```

验证点：Kafka 收到 3 条事件（类型 `INSERT/UPDATE/DELETE`、同一分区、Key 为 `job_id`、字段与行数据完整）；对 `mysql_advisory_locks` 与 `cdc_consumed_events` 的写入不会产生任何 Kafka 消息。

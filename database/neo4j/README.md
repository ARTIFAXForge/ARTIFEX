# Neo4j 数据库管理

Neo4j 保存 ARTIFEX 的能力图谱投影，包括岗位、技能、领域、来源、证据及其关系。
PostgreSQL 仍是业务事实数据库；Neo4j 必须能够从已审核的 PostgreSQL 数据重建，
不能在同一个 API 请求中同步双写 PostgreSQL 和 Neo4j。

## 目录结构

```text
database/neo4j/
├── constraints/          # 独立约束脚本；当前约束已进入版本化 migration
├── migrations/
│   └── versions/         # 成对的 up/down Cypher migration
├── queries/              # 可复用的复杂 Cypher
├── seed/                 # 小规模、确定性的开发图谱样例
└── README.md
```

运行时代码位于：

```text
backend/src/artifex/storage/neo4j/
├── database.py           # Driver 和绑定数据库的 SessionFactory
└── migrations.py         # migration 发现、校验、升级和回退
```

## 连接和事务生命周期

连接参数由 `backend/.env` 中的以下变量提供：

```dotenv
ARTIFEX_NEO4J_URI=bolt://localhost:7687
ARTIFEX_NEO4J_USER=neo4j
ARTIFEX_NEO4J_PASSWORD=your_neo4j_password
ARTIFEX_NEO4J_DB=neo4j
```

Dishka 按以下作用域管理资源：

1. `AsyncDriver` 为 `APP` 作用域，应用关闭时统一 `close()`。
2. `Neo4jSessionFactory` 为 `APP` 作用域，创建时自动绑定
   `ARTIFEX_NEO4J_DB`。
3. Neo4j `AsyncSession` 为 `REQUEST` 作用域，仅在请求真正依赖图数据库时创建，
   请求结束后统一关闭。
4. Neo4j `AsyncTransaction` 为 `REQUEST` 作用域，请求成功时提交，异常时回滚，
   最后关闭。

图 Repository 应接收注入的 `AsyncTransaction` 并执行参数化 Cypher，不自行提交、
回滚或关闭事务。Service 负责业务编排，Router 不直接执行 Cypher。后台 Worker 不走
请求作用域时，应通过 `Neo4jSessionFactory` 创建短会话，并使用
`session.execute_write()` 或显式事务划分自己的原子步骤。

应用启动和 `/health/dependencies` 会执行 `RETURN 1` 检查连接、认证、数据库名称和
查询权限。启动过程不会自动执行 schema migration。

## Schema migration

Neo4j 没有使用 Alembic。仓库通过成对 Cypher 文件维护线性、只追加的结构历史：

```text
YYYYMMDD_NNNN_description.up.cypher
YYYYMMDD_NNNN_description.down.cypher
```

例如：

```text
20260719_0001_initial_constraints.up.cypher
20260719_0001_initial_constraints.down.cypher
```

每次结构变更必须新增一对文件，已经应用或共享的文件不得修改。管理器会把已应用的
版本、名称、SHA-256 checksum 和时间写入 `(:ArtifexMigration)`，并使用
`artifex_migration_version_unique` 约束保护版本唯一性。`check` 会拒绝未知版本、
历史断层和 checksum 漂移。

Neo4j schema 命令不能与所有数据变更一样保证整组 DDL 原子提交，因此每条
migration 必须可安全重试：约束和索引使用 `IF NOT EXISTS`，回退使用
`IF EXISTS`，数据迁移使用确定性的 `MERGE` 或其他幂等写法。只有所有 up 语句成功后
才记录 migration 版本。

从 `backend/` 执行：

```bash
# 查看本地 head 和历史，不连接数据库
uv run python tools/neo4j_migrate.py heads
uv run python tools/neo4j_migrate.py history

# 查看当前在线数据库版本
uv run python tools/neo4j_migrate.py current

# 升级、检查、回退
uv run python tools/neo4j_migrate.py upgrade head
uv run python tools/neo4j_migrate.py check
uv run python tools/neo4j_migrate.py downgrade -1
uv run python tools/neo4j_migrate.py downgrade base
```

当前 `20260719_0001` 创建以下唯一约束：

- `Job.job_id`
- `Skill.skill_id`
- `Field.name`
- `Source.source_id`
- `Evidence.evidence_id`

## 图谱约定

- 节点标签使用 PascalCase，例如 `Job`、`Skill`、`Field`、`Source`、`Evidence`。
- 关系类型使用大写，例如 `REQUIRES`、`PREFERS`、`CONTAINS`、
  `SIMILAR_TO`、`EVOLVES_TO`、`EVIDENCED_BY`。
- 节点 ID 和枚举必须与 `contracts/data/graph.schema.json` 以及 PostgreSQL 中的
  稳定业务 ID 保持一致。
- 抽取生成的关系必须保留 `confidence` 和可追溯的 `evidence_ids`。
- 复杂 Cypher 放在 `database/neo4j/queries/`，Python 只负责调用和传参。

## 清空业务图数据

开发环境可以清空全部业务节点和关系，同时保留约束、索引和
`ArtifexMigration` 记录：

```bash
uv run python tools/clear_graph.py
```

脚本默认要求输入数据库名称确认；`-y` 会跳过确认。若
`ARTIFEX_ENV=production` 或 `ARTIFEX_ENV=prod`，脚本拒绝执行。不要对未知、共享或
生产数据库使用该工具，也不要仅依赖环境变量保护来代替备份和目标核验。

## 新 migration 的验证要求

新增或修改 Neo4j migration 时必须：

1. 先运行 `heads`、`history`、`current`，确认本地历史和目标数据库状态。
2. 在空的可丢弃数据库执行 `upgrade head`。
3. 写入最小图数据，验证唯一约束、节点和关系查询。
4. 执行 `downgrade -1`，确认新结构可回退。
5. 再次执行 `upgrade head` 和 `check`，证明 migration 可重试且数据库位于 head。
6. 在 PR 中记录目标、升级、回退和最终状态；不要把共享数据库当作测试库。

## 当前实现边界

本目录已经实现连接生命周期、请求事务、健康检查、schema migration 和安全清图。
`backend/tools/build_graph.py` 仍是图业务构建占位，PostgreSQL
`outbox_events` 及 Outbox-to-Neo4j Worker 也尚未实现。因此当前基础设施可管理
Neo4j，但不会把 PostgreSQL 的岗位和技能自动同步到图数据库。

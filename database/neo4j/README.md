# Neo4j 数据库管理

Neo4j 保存 ARTIFEX 的能力图谱投影，包括岗位、技能、领域、来源、证据及其关系。
PostgreSQL 仍是业务事实数据库；Neo4j 必须能够从 PostgreSQL 当前有效 Revision
重建，不能在同一个 API 请求中同步双写 PostgreSQL 和 Neo4j。AI 抽取不再进入逐字段
审核队列，Agent Human Decision 也不属于本投影流程。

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
├── graph.py              # 幂等图投影 Repository
├── migrations.py         # migration 发现、校验、升级和回退
└── queries.py            # 受控加载 database/neo4j/queries 中的 Cypher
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

Neo4j 禁止在同一事务中混合 schema 写入与数据写入，因此同一个 migration 方向
只能包含一种语句类型，混合文件会在加载时被拒绝。数据 migration 的全部语句及其
版本记录在同一个事务中提交，任一步失败都会整体回滚。Schema migration 的全部 DDL
在一个事务中提交，版本记录随后在独立事务中写入；若记录失败，下次运行会重新执行
该组 DDL。因此 schema `CREATE` 必须使用 `IF NOT EXISTS`，`DROP` 必须使用
`IF EXISTS`，当前不接受无法保证安全重试的 `ALTER` schema DDL。只有 migration 的
目标变更全部成功后才会新增或删除版本记录。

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

`20260719_0001` 创建初始唯一约束；`20260720_0002` 将历史 `Field.name`
回填到不可变的 `Field.code`，`20260720_0003` 随后把领域唯一约束切换到 `code`。
当前约束覆盖：

- `Job.job_id`
- `Skill.skill_id`
- `Field.code`
- `Source.source_id`
- `Evidence.evidence_id`

## 图谱约定

- 节点标签使用 PascalCase，例如 `Job`、`Skill`、`Field`、`Source`、`Evidence`。
- 关系类型使用大写，例如 `REQUIRES`、`PREFERS`、`CONTAINS`、
  `SIMILAR_TO`、`EVOLVES_TO`、`EVIDENCED_BY`。
- 节点 ID 和枚举必须与 `contracts/data/graph.schema.json` 以及 PostgreSQL 中的
  稳定业务 ID 保持一致。
- `Field` 节点只投影不可变领域 `code`；展示名称、说明和审核状态以 PostgreSQL
  `occupation_fields` 及 `/api/v1/fields` 为准，避免重复维护领域元数据。
- 抽取生成的关系必须保留 `confidence` 和可追溯的 `evidence_ids`。
- 复杂 Cypher 放在 `database/neo4j/queries/`，Python 只负责调用和传参。

`jobs.search@1` 可在图谱完整时使用 Neo4j 加速已发布岗位查询：技能条件从复合唯一索引定位
`Skill` 后反向遍历 `REQUIRES` / `PREFERS`，领域条件从 `Field` 反向遍历
`BELONGS_TO_FIELD`，名称包含匹配使用 `Job.normalized_name` TEXT INDEX。Neo4j 只返回
`job_id`、`job_version_id` 和投影 revision 候选；Tool 随后必须回 PostgreSQL 复核 Workspace、
已发布 head、图谱 Desired/Sync revision，并批量装载安全 DTO。任一岗位投影缺失/过期、
候选版本漂移或 Neo4j 连接失败时都改走 PostgreSQL 索引查询，不能把图结果当业务事实。

## Extraction Revision Desired-State 投影

抽取 Revision 创建事务只在 PostgreSQL 内完成以下动作：切换
`jobs.current_extraction_revision_id`、写入关系投影、记录审计，并把
`graph_projection_states.desired_revision_no` 合并推进到最新版本。不会等待 Neo4j，
也不会把 Neo4j 当作事实源。

`GraphProjectionWorker` 每次用 `FOR UPDATE SKIP LOCKED` 批量领取最多
`graph_projection_batch_size` 个状态，提交租约后关闭 PostgreSQL 会话，独立读取每个
岗位的当前快照，再用一个 Neo4j 写事务调用 `replace_job_projections_batch.cypher`。
同一岗位连续 Revision 会被 Desired State 合并；Worker 只投影最后读到的 Current。
成功后更新 `synced_revision_no`；失败写入 retry/next_retry/last_error 并指数退避，达到
`ARTIFEX_GRAPH_SYNC_MAX_RETRIES` 后状态转为 `failed`，不回滚或标记已经成功的 AI/人工
Revision。更高 Revision 会自动恢复为 `pending`；同版本根因修复后由
`tools/requeue_failed_graph_projections.py` 显式重新入队。

Neo4j `Job.projection_revision` 是乱序保护水位。批量 Cypher 在删除旧关系和重建新关系
之前检查 incoming revision 不低于节点水位；旧 Worker 的写入会被跳过。替换时只删除
该岗位的派生关系和不再引用的 Evidence/Field/Source，不删除共享 `Skill` 节点。

## PostgreSQL Outbox 同步

通用岗位发布、归档和全局 Skill 变化仍采用最终一致的事务型 Outbox，不执行请求内的 PostgreSQL/Neo4j 同步
两次提交：

```text
POST /api/v1/review-items/job_version/{job_version_id}/transitions
    ↓ 一个 PostgreSQL 事务
发布 job_versions + 更新 jobs + 插入 job.published Outbox
    ↓ GraphSyncWorker
读取 PostgreSQL 已发布快照
    ↓ 一个 Neo4j 写事务
替换 Job 当前投影并 MERGE Skill / Evidence / Source
    ↓
PostgreSQL Outbox 标记 processed
```

当前支持的事件：

- `job.published`：按 `job_version_id` 重建岗位当前投影。
- `job.archived`：按 `job_id` 删除已经归档的岗位投影。
- `skill.published`：重建所有引用该技能的已发布岗位，使技能审核状态与
  PostgreSQL 保持一致。
- `skill.archived`：重建所有引用该技能的已发布岗位，使归档状态同步到图中。
- `skill.merged`：重建所有引用目标技能的已发布岗位，并删除无引用的旧技能节点；
  事件由技能合并事务产生。

`extraction.revision.changed` 只作为审计/诊断事件保留，不由旧的逐事件 GraphSyncWorker
逐条写入 Neo4j；抽取 Revision 以 `graph_projection_states` 为唯一 Desired-State 队列，
避免每个 Revision 产生一个 Neo4j 网络往返。

领取事件使用 `FOR UPDATE SKIP LOCKED`。Neo4j 写入由参数化的
`replace_job_projection.cypher` 完成：先替换指定岗位的派生关系，再使用稳定业务 ID
执行 `MERGE`，并在 `REQUIRES` / `PREFERS` 上保留 `weight`、`confidence` 和
`evidence_ids`。每条证据通过 `SUPPORTED_BY` 回到岗位，通过 `FROM_SOURCE` 回到来源。
因此 Worker 在 Neo4j 已提交但 Outbox 尚未提交时崩溃，也可以安全重放。

可重试错误按指数退避重新进入队列；达到配置的最大次数后事件进入 `failed`，错误摘要
保存在 `last_error`。PostgreSQL 始终是恢复依据，修复故障后可以执行全量重建。

## 从 PostgreSQL 构建图谱

只更新每个岗位最新的已发布版本，不删除现有业务图：

```bash
uv run python tools/build_graph.py
```

开发环境清空业务图后完整重建：

```bash
uv run python tools/build_graph.py --replace
```

`--replace` 保留约束、索引和 `ArtifexMigration` 记录，默认要求输入数据库名称确认；
`-y` 可跳过确认。生产环境禁止 `--replace`。重建开始前会执行 Neo4j migration
`check`，数据库不在 head 时拒绝继续。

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

连接生命周期、请求事务、健康检查、schema migration、安全清图、已发布岗位的
Outbox 自动同步、抽取 Revision Desired-State 批量投影和全量重建均已实现。Neo4j 只投影已发布岗位，Skill 的当前审核状态
随岗位投影写入；技能发布和合并会通过各自的 Outbox 事件刷新受影响的已发布岗位。
`/api/v1/graphs/jobs/{job_id}` 和 `/api/v1/graphs/fields/{field}` 通过受控查询文件
读取当前投影；领域快照会把查询结果持久化到 PostgreSQL，后续导出不再读取实时图。

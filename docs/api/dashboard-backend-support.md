# Dashboard 后端能力与指标口径

> 核对日期：2026-08-28（Asia/Shanghai），代码基线 `origin/main@6ae554d`
> API Base：`/api/v1`
> 功能引入迁移：`20260825_0069_dashboard`；当前仓库单一 Alembic head 为
> `20260828_0082`。目标环境必须升级到当前 head，不是只停在 `0069`；本文不代表目标库已应用迁移。

## 1. 可直接供 Dashboard 使用的接口

| 接口 | 权限 | 用途 |
| --- | --- | --- |
| `GET /graphs/dashboard` | `catalog.read` | 有界岗位—领域—技能图谱，支持领域、级别、技能分类筛选 |
| `GET /dashboard/evaluation-summary` | `catalog.read` | JD 解析、简历提取、人岗匹配的最近一次可追溯人工真值评测 |
| `GET /dashboard/role-growth` | `catalog.read` | 等长窗口内标准岗位招聘份额变化、支持来源/公司和显著性 |
| `GET /dashboard/cleaning-validation` | `data.read` + `catalog.read` | 清洗、去重、Schema/证据、跨来源及重复抽取验证 |
| `GET /dashboard/dynamics` | `data.read` | 采集运行、发现记录、来源就绪度、积压和时间桶 |
| `GET /dashboard/quality-summary` | `catalog.read` | 当前岗位版本的 JD 综合质量规则评分 |
| `GET /dashboard/attention-items` | `data.read` + `catalog.read` | 当前派生待关注事项及严重度汇总 |

评测管理接口为 `POST/GET /evaluation/datasets`、`POST /evaluation/runs`、
`GET /evaluation/runs/{run_id}` 和 `GET /evaluation/runs/{run_id}/failures`。
学习路径新增 `GET /learning-paths/{learning_path_id}/progress` 和
`POST /learning-paths/{learning_path_id}/progress-events`。所有接口都要求
Workspace 上下文；写入评测或学习进度需要 `analysis.run`。

## 2. 图谱接口

`GET /graphs/dashboard` 读取当前 Workspace 的 Neo4j 投影，只返回适合前端绘图的稳定投影：

- 节点类型：`job`、`field`、`skill`；
- 边类型：`belongs_to_field`、`requires`、`prefers`；
- 筛选：`field`、`level`、`category`；
- 边界：`job_limit=1..200`，`edge_limit=1..1000`；
- `stats` 同时返回已返回数量和筛选后总量，`truncated=true` 表示前端必须提示数据被截断；
- 不返回岗位正文、证据正文、来源凭证或内部 Neo4j element id。

该接口反映 Neo4j 当前投影，不等于 PostgreSQL 的强一致实时视图。投影 Worker 尚未同步时，
可能暂时为空或落后；前端不得用 Panorama 数量伪造图节点。

## 3. 人工真值评测与“准确率”

### 3.1 数据流

1. 调用 `POST /evaluation/datasets` 注册不可变数据集。每个 Case 同时包含人工期望
   `expected`、已由被测模型生成的 `actual`、外部 `case_id` 和可选元数据。
2. `prediction_model_version` 标识这些 `actual` 的真实生成版本；接口本身不调用 LLM。
3. 调用 `POST /evaluation/runs` 做确定性计算。请求的 `model_version` 必须与数据集版本一致。
4. 运行当前在请求内完成，但按契约返回 `202`，`task_id` 就是 `run_id`；随后可读取结果和失败 Case。
5. `GET /dashboard/evaluation-summary` 只选每种类型最近一次 `succeeded` 运行。没有运行时返回
   `status=unavailable`、`value=null`、分子分母为 0，绝不补演示数字。

### 3.2 `normalized_fact_set_v1`

- 字符串去首尾空白、合并连续空白并做 Unicode `casefold`；
- 对象键稳定排序；数组按集合式事实比较，嵌套对象和数组先递归规范化；
- `TP` 是期望与实际事实交集，`FP` 是实际多出的事实，`FN` 是实际缺少的事实；
- `precision = TP / (TP + FP)`；
- `recall = TP / (TP + FN)`；
- `f1 = 2TP / (2TP + FP + FN)`；
- `accuracy = 完全一致 Case 数 / Case 总数`；
- JD、简历和匹配默认主指标均为 `f1`，默认阈值为 `0.90`；自定义阈值不能移除主指标阈值；
- Dashboard 同时返回主指标的 `numerator`、`denominator`、`sample_count`、数据集/运行 ID、
  模型版本、指标策略版本、阈值和完成时间。

`certified` 仅表示该持久化运行通过它记录的版本化阈值，不表示第三方认证。页面必须同时显示
样本量、版本和时间；不能把模型置信度、匹配分或 JD 综合质量分称作准确率。

## 4. 岗位增长

`GET /dashboard/role-growth?from=...&to=...` 将 `[from,to)` 作为当前窗口，并自动取紧邻的
等长窗口作为基准。最长窗口为 366 天。

- 统计对象是已映射到当前有效标准岗位概念的招聘帖；
- 使用 `canonical_raw_posting_id`（为空时退回 `raw_posting_id`）去重；
- 事件时间优先 `published_at`，否则使用 `collected_at`；
- `baseline_share/current_share = 岗位去重招聘帖数 / 同筛选总体去重招聘帖数`；
- `delta_pp` 按 0..1 份额返回，即 `current_share - baseline_share`；
- `growth_rate = current_share / baseline_share - 1`；基准份额为 0 时返回 `null` 并标记 `new`；
- 两个窗口总体样本都至少为 30 时才计算双比例检验；`p < 0.05` 才标记显著增长或下降；
- 每项附带当前窗口的来源数和公司数，便于识别单来源噪声。

页面不得把原始新增条数直接写成“岗位增长率”，也不得把样本不足时的波动标记为显著趋势。

## 5. 清洗与交叉验证

`GET /dashboard/cleaning-validation` 的每个比率都返回 `status/value/numerator/denominator/
definition_version/source_run_id`。分母为 0 时必须是 `unavailable + null`。

| 字段 | 分子 | 分母 |
| --- | --- | --- |
| `cleaning_coverage` | 已产生 CleanedJobPosting 的原始记录 | 时间窗内原始记录 |
| `duplicate_record_rate` | `dedup_status=duplicate_content` 的清洗记录 | 已清洗记录 |
| `duplicate_segment_rate` | 清洗结果删除的重复片段 | 删除重复片段 + 保留片段 |
| `schema_evidence_valid_rate` | 最新抽取为 succeeded 且有已验证结构化结果 | 有最新抽取尝试的记录 |
| `cross_source_coverage` | 至少被两个来源支持的标准岗位概念 | 窗口内有来源映射的标准岗位概念 |
| `cross_source_field_agreement` | 可比较概念中所有来源抽取领域一致 | 至少两个来源有成功领域抽取的概念 |
| `repeat_extraction_consistency` | 重复输出与主输出事实完全一致次数 | 人工真值 JD 评测中登记的重复输出次数 |

指定单个 `source_id` 时，跨来源指标通常会因分母为 0 而不可用，这是正确结果。重复抽取一致性
来自最近一次 JD 人工真值评测运行，不得用普通抽取成功率代替。

## 6. 学习路径进度与效果

进度采用不可变事件，而不是覆盖学习路径：

- 步骤状态为 `not_started | in_progress | completed | blocked`；
- 事件包含 `observed_at`、证据引用、备注和可选 `assessment_match_id`；
- 复评必须是同一 Workspace、同一目标岗位、在学习路径创建之后且事件观察时间之前成功完成的
  另一条 Match；基线 Match 不能冒充复评；
- 进度读取按 `observed_at/created_at/event_id` 得出每步最新状态；
- 完成率是完成步骤数 / 总步骤数；
- 分数时间线只包含持久化 MatchResult 的 `actual` 分数；
- 当前没有模拟模型，因此 `simulated_score=null` 且状态为 `unavailable`。

这只能证明用户提交的步骤事件和真实复评结果，不能证明课程本身造成了分数变化。前端应称为
“学习进度/复评变化”，不能称为因果学习效果。

## 7. 部署与前端使用约束

- 先按发布流程升级 PostgreSQL 到仓库当前 Alembic head `20260828_0082`；`0069_dashboard`
  只是 Dashboard 表的引入节点。未升级时评测和进度接口会因缺表失败。
- Neo4j Dashboard 图谱依赖现有投影数据，不需要新 Neo4j Schema 迁移。
- 2026-08-28 已使用当前源码实例化 FastAPI OpenAPI：静态契约和运行时均为
  133 条 path、152 个 HTTP operation。这是当次 checkout 契约对齐证据，不替代目标部署环境复验。
- 所有空数据和缺少评测都通过空数组、零计数或 `unavailable` 表达；前端不得回退到 Mock 数字。
- 前端应分别处理 400 查询错误、401 未登录、403 权限不足、404 资源不存在和 409 版本/复评冲突。
- Dashboard 原有表结构使用追加式迁移；本次缓存优化不新增迁移，也不需要执行数据库升级。

## 8. 分块缓存与事务失效

Dashboard 和岗位全景使用应用进程内的共享缓存，不引入 Redis，也不改变接口响应结构。
缓存键同时包含 Workspace、业务区块和完整筛选参数；不同 Workspace 之间绝不共享结果。
默认 TTL 为 300 秒，最多保留 512 个区块，超过容量时按最近最少使用淘汰。

- 全景扫描结果、领域名称、总览、岗位分页和技能分页分别缓存。扫描只读取页面需要的 9 个标量
  字段，不加载完整 ORM 对象；相同筛选条件下，总览与岗位列表共用一次「岗位 × 技能」扫描，
  并发请求也合并成一次数据库读取。
- 图谱、采集动态、质量汇总、待关注事项、人工评测、岗位增长和清洗验证分别缓存。
- 采集动态继续拆分为来源快照、运行、候选记录与积压；待关注事项继续拆分为来源、运行、导入、
  候选、抽取与质量；清洗验证复用独立的清洗聚合、跨来源结果和人工评测结果。
- ORM 增删改与 `Session.execute()` 批量写入只在 PostgreSQL 事务成功提交后使对应 Workspace
  的关联区块失效；事务回滚不会误清缓存。后台 Worker 通过同一个 Session Factory 共享该机制。
- 修改数据源状态时，只刷新相关来源快照和待关注来源子块，不重新执行岗位质量全量查询；修改技能
  或岗位时，才刷新全景、相关质量区块和图谱。
- 图谱缓存仍然表示 Neo4j 当前投影。图谱投影状态提交或相关 Graph Sync Outbox 成功处理后，
  只清除对应 Workspace 的图谱区块；这不会把异步投影伪装成 PostgreSQL 强一致读取。
- 前端将滚动统计窗口向上对齐到下一分钟，使重新进入页面和并发访问能够复用窗口型区块；向上对齐
  不会遗漏当前分钟内新提交的数据。
- 命中 Dashboard 结果缓存时，不建立专用 PostgreSQL `REPEATABLE READ` 事务；只有缓存未命中
  才延迟获取连接并读取一致快照。

缓存是单进程内存状态。多进程或独立部署的外部 Worker 不共享即时失效事件，最多依赖 300 秒 TTL
收敛；需要跨进程即时一致时，应另行接入共享缓存或 PostgreSQL 通知。

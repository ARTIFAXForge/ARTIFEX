# 既有岗位能力动态更新 · 实现说明

> 对应路线图「一、核心功能 · 实现既有岗位能力动态更新」。
> 本模块识别既有岗位（如 Java 开发工程师）在**基准 vs 当前**两个时间窗口内的技能需求变化
> （新增 / 删除 / 强化 / 弱化），并输出**更新说明**与**数据来源**，支持人工确认后应用为新的岗位版本。

## 一、目标与契约

按静态契约 `contracts/api/openapi.yaml` 提供三个接口，构成 **analyze → latest → approve** 闭环：

| 端点 | 语义 | 成功码 | operationId |
| --- | --- | --- | --- |
| `POST /jobs/{job_id}/evolution/analyze` | 触发演化分析，返回异步任务 `task_id` | `202` | `analyzeJobEvolution` |
| `GET /jobs/{job_id}/evolution/latest` | 查询该岗位最新演化结果 | `200` | `getLatestJobEvolution` |
| `POST /jobs/{job_id}/evolution/{evolution_id}/approve` | 人工确认通过/拒绝的变化，应用为新岗位版本 | `200` | `approveJobEvolution` |

请求体与响应严格按照契约字段（`AnalyzeEvolutionRequest` / `ApproveEvolutionRequest` /
`EvolutionChange` / `EvolutionResponse` / `TaskAcceptedResponse` / `ApproveEvolutionResponse` /
`TimeWindow`），不包含契约未定义的字段。

## 二、算法：两比例 z 检验的技能需求演化判定

- **分窗**：请求给定 `baseline_window`（基准）与 `current_window`（当前）两个自然日窗口；
  统计该岗位关联的**已发布招聘帖**在各窗口内命中每个技能的占比。
- **统计量**：对每个技能计算两比例 z 统计量
  `z = (p_current − p_baseline) / SE`（合并比例法），其中
  `SE = sqrt(p·(1−p)·(1/n_baseline + 1/n_current))`；
  当任一窗口帖数 ≤ 0 或无方差时返回 0（保守不报）。
- **判型**（`artifex/evolution/detect.py`）：
  - 基准窗几乎不存在（≤ emergence，默认 0.05）、当前窗出现且 `z ≥ z_critical`（默认 1.96）→ `added`；
  - 基准窗存在、当前窗近乎消失且 `z ≤ −z_critical` → `removed`；
  - 两窗均达显著占比（≥ presence，默认 0.15）且 `z ≥ z_critical` → `strengthened`；`z ≤ −z_critical` → `weakened`；
  - 其余 → 稳定（不产出一条变化）。
- **守卫**：变化类型、占比、计数、z 均由数据库 CheckConstraint 约束，写入不越界。

与方法的关系：判定采用**两比例 z 检验**（推断统计的经典比例比较方法）；分窗+显著性门槛
借鉴突发/趋势检测中的"早期 vs 近期窗口 + 显著性临界值"思想（如 Kleinberg 突发检测，
见 `docs/research/新兴岗位发现方法对比评测报告.md` 中的方法综述）。本模块的实现为确定性规则，
无误报静默、可复算。

## 三、置信度 · 更新说明 · 数据来源（契约字段落地）

- **confidence**：`1 − p`，p 为 `|z|` 的双尾正态 p 值（`erfc(|z|/√2)`），映射到 [0,1]；随 `|z|`
  增大单调上升。`min_confidence`（默认 0.75）作为附加阈值过滤弱信号。
- **summary（更新说明）**：中文自然语言，含技能名、占比变化、命中帖数与置信度：
  `新增技能「X」：需求占比由 0% 变化至 40%（基准 0 条、近期 80 条命中），置信度 0.99，数据来源 80 条招聘帖。`
- **evidence_ids（数据来源）**：`added/strengthened` 取当前窗口内命中该技能的原始招聘帖 `raw_posting_id`；
  `removed/weakened` 取基准窗口内的命中帖，作为可追溯证据。

## 四、持久化与人工审批

- 模型：`JobEvolutionRun`（运行 + 窗口 + 审批结果）+ `JobEvolutionChange`（逐技能变化 +
  `decision`）。工作区隔离沿用 `WorkspaceScoped`。
- 迁移：`database/postgres/migrations/versions/20260822_0052_create_job_evolution.py`（两个表）。
- `approve`：更新每条变化的 `decision`（approved/rejected）→ 以 `job.current_version + 1` 生成一份
  **新岗位版本**（`JobVersion`，review_status=approved），把通过的变化应用到技能集
  （新增技能、删除技能、按方向调整强化/弱化权重），并克隆职责、场景与数据来源关联；
  同时更新运行 `status=approved` 与 `applied_job_version/reviewer/review_note/approved_at`。

## 五、目录与测试

| 层 | 文件 |
| --- | --- |
| 算法 | `backend/src/artifex/evolution/{schema,detect,pipeline}.py` |
| 服务 | `backend/src/artifex/evolution/service.py` |
| 传输 | `backend/src/artifex/evolution/service_types.py` |
| 仓储 | `backend/src/artifex/storage/postgres/evolution.py` |
| 模型 | `backend/src/artifex/models/evolution.py` |
| API | `backend/src/artifex/api/routers/evolution.py`、`backend/src/artifex/api/schemas/evolution.py` |

测试：`backend/tests/unit/test_job_evolution.py`（单测：z 符号/量级、四类变化识别、稳定技能不误报、
空窗口处理、聚合指标、更新说明文案、服务编排 analyze→approve 的契约字段映射）。

## 六、验证

- 单元 + 契约 + 迁移 + 主路由测试全绿（去除三条 Windows 环境专用/路径分隔符用例）。
- 契约测试 `test_contracts.py` 验证三个接口的路径、operationId、响应状态码与共享 schema 形状与静态契约完全一致；
  集成路由白名单 `test_main.py` 已纳入三个新端点；迁移链测试已更新到新 head。
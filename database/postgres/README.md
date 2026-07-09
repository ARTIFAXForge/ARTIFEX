# Postgres

Postgres 用于保存 ARTIFEX 的事务型数据，包括数据源、导入任务、岗位草稿、审核状态、评测运行、审计日志，以及其他需要稳定 ID 和可查询历史的记录。

## 目录结构

```text
database/postgres/
├── migrations/  # 按顺序执行的结构变更
└── seed/        # 小规模开发种子数据
```

## 约定

- 表名和字段名使用 snake_case。
- 使用和契约前缀一致的稳定文本 ID，例如 `job_*`、`skill_*`、`resume_*`、`graph_*`。
- 时间字段使用带时区的时间值。
- 大型原始文档不要直接存入 Postgres；这里只保存元数据、校验和、来源引用和解析摘要。
- 每次结构变更都应新增 migration；已共享的 migration 不要回头修改。

## 预期核心表

- `data_sources`：外部站点、数据集或人工输入源。
- `import_tasks`：异步导入任务状态和计数。
- `jobs`：归一化后的岗位定义和审核状态。
- `skills`：技能词典条目，以及合并/废弃状态。
- `resumes`：上传简历的元数据和解析状态。
- `evaluation_runs`：评测配置、指标和通过/失败状态。
- `audit_logs`：用户或系统对重要资源的变更记录。

## 验证

新增 migration 时，PR 说明里应写明本地 apply/rollback 检查结果。新增 seed 数据时，应保持数据确定、体量小，便于测试和演示。

# Neo4j

Neo4j 用于保存 ARTIFEX 的能力图谱数据，包括岗位-技能关系、领域级技能地图、相似关系、带证据的关系，以及人岗匹配和推荐流程使用的图谱快照。

## 目录结构

```text
database/neo4j/
├── constraints/  # 唯一性和查询约束
├── migrations/   # 按顺序执行的图结构变更
├── queries/      # 可复用的 Cypher 查询文件
└── seed/         # 小规模开发图谱样例
```

## 约定

- 节点标签使用 PascalCase，例如 `Job`、`Skill`、`Field`、`Source`、`Evidence`。
- 关系类型使用大写，例如 `REQUIRES`、`PREFERS`、`CONTAINS`、`SIMILAR_TO`、`EVOLVES_TO`、`EVIDENCED_BY`。
- 节点 ID 应和 `contracts/data/graph.schema.json` 保持一致。
- 如果边来自文本抽取或模型输出，应保存关系的 `confidence` 和 `evidence_ids`。
- 约束和 seed 数据优先使用幂等 Cypher。

## 预期约束

- `Job.job_id` 唯一。
- `Skill.skill_id` 唯一。
- `Field.name` 唯一。
- `Source.source_id` 唯一。
- `Evidence.evidence_id` 唯一。

## 验证

新增图谱变更时，应提供用于创建约束的 Cypher，并附带一个小的读取查询，用来证明预期节点和关系已经存在。

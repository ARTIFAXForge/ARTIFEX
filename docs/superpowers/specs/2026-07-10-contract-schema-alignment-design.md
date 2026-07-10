# API 与数据 Schema 对齐设计

## 目标

以 `contracts/api/openapi.yaml` 和现有 API Mock 为规范源，消除 `job`、`skill`、`resume`、`graph` 四类 API 数据与 `contracts/data/*.schema.json` 之间的字段、枚举和结构冲突，并用自动化测试阻止后续漂移。

## 规范边界

- 数据 Schema 描述统一响应外壳中 `data` 字段的业务对象，不包含 `success`、`error` 和 `meta`。
- OpenAPI 中对应业务 Schema 的字段、必填项和枚举优先级最高。
- API Mock 是可执行示例，必须通过对应数据 Schema 校验。
- 保留 JSON Schema Draft 2020-12 声明和现有稳定 `$id`。

## Schema 对齐

- `job.schema.json` 对齐 `JobDetail`、`JobSummary`、`JobSkill`、`Evidence`、`Field`、`JobLevel` 和 `ReviewStatus`。
- `skill.schema.json` 对齐 `Skill`、`SkillCategory` 和 `ReviewStatus`。
- `resume.schema.json` 对齐 `ResumeParseResponse`、`CandidateProfile` 和 `TaskStatus`。
- `graph.schema.json` 对齐 `Graph`、`GraphNode`、`GraphEdge` 和 `Field`。

数据 Schema 不保留 OpenAPI 未声明的额外必填字段，也不使用与 OpenAPI 不同的同义枚举值。

## 自动化验证

在后端测试集中新增契约一致性测试：

1. 从四个 API Mock 中提取对应的 `data` 对象或列表项。
2. 使用 Draft 2020-12 校验器验证它们能够通过数据 Schema。
3. 读取 OpenAPI，逐项比较共享枚举，保证双方值集合完全一致。

测试需要 `jsonschema` 和 `PyYAML`，两者加入后端开发依赖。现有 GitHub Actions 已运行后端 Pytest，因此新增测试会自动成为合并门禁。

## 非目标

- 不修改 API 路径、响应外壳或后端业务接口。
- 不实现存储模型到 API DTO 的额外转换层。
- 不处理健康检查、自动合并、认证授权和 Docker 构建问题。

## 完成标准

- 四类 Mock 均通过对应数据 Schema。
- 所有共享枚举与 OpenAPI 完全一致。
- OpenAPI、JSON Schema 元 Schema、后端测试、工作流脚本测试和静态检查全部通过。

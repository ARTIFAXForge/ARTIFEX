# XH-202621 合成评分器回归数据包 v1

本目录提供一套可直接运行的合成回归数据，用于验证三项指标的计分机制和两个图谱 Schema。主真实输入工作台由 `backend/tools/prepare_xh202621_real_acceptance_data.py` 生成到仓库外，当前实例位于 `/Users/zyw/Desktop/ARTIFEX/data/acceptance/xh-202621-real-v1/`。本目录的派生 1.000 结果不是模型业务成绩。

## 数据规模

| 数据 | 数量 | 用途 |
| --- | ---: | --- |
| 岗位 JD | 120 | JD 解析语义准确率；12 类新一代信息技术岗位，每类 10 种文本形态 |
| 简历 | 100 | 简历提取语义准确率；全部为无个人信息的确定性合成文本 |
| 人岗匹配 | 100 | 四档匹配分类；`excellent/good/fair/poor` 各 25 条 |
| 岗位图谱场景 | 2 | `AI 智能体可靠性工程师`新岗位、`Java 后端开发工程师`既有岗位更新 |

全部 JD 原文唯一。数据许可为 CC0-1.0，不含爬取网页、真实个人简历、Cookie、账号或联系方式。

> 简历输入的定位：本目录 100 份简历均为 `text/plain` 合成文本，只用于验证评分机制，不覆盖 PDF/Word 抽取。PDF 抽取链路由 `data/acceptance/resume-smoke-v2/`（100 份 `application/pdf`）覆盖，简历提取报告 [`docs/evaluation/20260902-report-resume-extraction.md`](../../../docs/evaluation/20260902-report-resume-extraction.md) 的 0.9624 / 0.9670 即基于该数据集。

## 目录

```text
competition_acceptance_v1/
├── manifest.json
├── taxonomy.json
├── inputs/
│   ├── jd_cases.jsonl
│   ├── resume_cases.jsonl
│   └── matching_cases.jsonl
├── expected/
│   ├── jd_expected.jsonl
│   ├── resume_expected.jsonl
│   └── matching_expected.jsonl
├── role_graph_cases.json
└── examples/
    └── semantic_equivalent_predictions/
        ├── jd_predictions.jsonl
        ├── resume_predictions.jsonl
        └── matching_predictions.jsonl
```

`inputs/` 交给待测系统，`expected/` 只交给评分器。`taxonomy.json` 冻结规范概念和允许的同义表达。评分前不得根据模型输出临时增加别名；确需修订时必须提升数据集和评分策略版本并完整重跑。

## 评分原则

- 不比较 LLM 原始字符串是否逐字相等。
- 标题、职责、技能、应用场景、学历和匹配等级先通过冻结别名表映射为规范概念 ID。
- 技能、职责和场景按集合 Precision、Recall、F1 计分，顺序不影响结果。
- 工作年限按金标区间判定，`3`、`3.0` 和区间内的小数不会因格式不同被判错。
- 岗位与简历中的模型结论必须引用允许的证据片段；无证据的“语义相似”不能得证据分。
- 未登记表达不会被模糊放行，而是计为 `unmapped` 错误；这样可以避免评分器把幻觉也解释成“同义”。

三项主门禁均为 `0.90`：

1. `jd_semantic_accuracy`
2. `resume_semantic_accuracy`
3. `matching_accuracy`

详细权重、公式、标注流程、置信区间和正式验收要求见 [`docs/evaluation/xh-202621-acceptance-test-plan.md`](../../../docs/evaluation/xh-202621-acceptance-test-plan.md)。

## 快速验证

在 `backend/` 目录运行：

```bash
uv run python tools/generate_competition_acceptance_data.py
uv run pytest tests/unit/test_semantic_acceptance.py
uv run python tools/evaluate.py \
  --dataset-dir ../data/gold/competition_acceptance_v1 \
  --predictions-dir ../data/gold/competition_acceptance_v1/examples/semantic_equivalent_predictions \
  --output ../artifacts/reports/xh-202621-semantic-scorer-smoke.json
```

`examples/semantic_equivalent_predictions/` 是从金标派生的评分器自检数据，故三项应为 1.000。它只证明同义改写、顺序变化和数值格式不会误判，绝不能作为系统模型达到 90% 的证据。

真实待测系统需生成同名的三份预测文件，每行格式如下：

```json
{"case_id":"jd_001","prediction":{"normalized_title":"Java Backend Engineer","field":"software_development","level":"intern","responsibilities":[],"skills":[],"application_scenarios":[]}}
```

JD 预测可直接使用 `JobExtractionResult 1.3.0`；简历预测可直接使用 `ResumeExtractionResult 1.0.0`；匹配预测至少包含 `match_level` 或 `overall_score`，并建议同时提供 `matched_skills` 与 `missing_skills`。

## 新岗位和既有岗位输入输出

[`role_graph_cases.json`](role_graph_cases.json) 内含两条完整记录：

- `role_graph_new_001`：三个独立合成来源输入，输出 AI 智能体可靠性工程师的岗位名称、核心职责、必备技能、加分技能、应用场景和证据化能力图谱。
- `role_graph_existing_001`：Java 后端岗位的 `2025H1` 与 `2026H1` 来源窗口输入，输出新增、删除、增强、减弱、修改能力项及更新后图谱。

两个 `expected_output.graph` 均通过当前 [`graph.schema.json`](../../../contracts/data/graph.schema.json) 校验；所有边的起点和终点均存在，变化项保留来源编号。

## 正式成绩边界

该公开合成集适合检查格式兼容、回归、反幻觉和评分器正确性，但不能单独证明真实招聘数据上的业务准确率。提交“≥90%”自动验收结论前，必须在预测文件锁定后使用完整测试方案中的冻结机器 oracle 运行同一评分策略，并同时披露 oracle 规则边界、失败样例和 95% 置信区间；全过程不依赖人工复核。

## 修订记录

- 1.0.2（2026-09-04）：评分策略升到 `xh-202621-semantic-acceptance/1.3.0`——评分前强制核对 `manifest.files` 哈希、`metric_readiness` 缺失即拒评、清单只能抬高不能下调三项 0.90 门槛，并新增图谱门禁（`role_graph_cases.json` 结构、边的来源编号、证据门禁失败必须 `no_publish`）。本包 `role_graph_gate` 为 `report_only`：`role_graph_existing_001` 的图边尚无来源编号，结果里如实报告但不阻断三项指标（待重标注）。合成匹配用例改为与方案一致的 3–4/2/1/0 命中分档；JD 用例补 `title` 与 `segment_type`。
- 1.0.1（2026-09-03）：`taxonomy.json` 的 `intermediate` 级别去掉别名「工程师」。它是职位名后缀而非级别，登记为别名会让「高级工程师 / 初级工程师」的级别被一律映射成中级；`manifest.json` 的哈希与 `dataset_version` 同步更新，生成器 `generate_competition_acceptance_data.py` 同步修改。评分器自检（`examples/semantic_equivalent_predictions`）仍为 1.000。
- 1.0.0：初版。

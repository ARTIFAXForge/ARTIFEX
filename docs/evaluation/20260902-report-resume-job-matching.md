# 人岗匹配测试报告

| 项目 | 内容 |
| --- | --- |
| 报告日期 | 2026-09-02 |
| 评测对象 | 人岗匹配链路：显式技能覆盖分级 `explicit-skill-coverage-from-production-resume/1.1.0` |
| 评测集 | XH-202621 验收：100 人岗对全分母（120 JD、100 简历，qwen3.8-27b 抽取） |
| **核心结论** | **matching_accuracy = 0.980 [0.950, 1.000]，macro-F1 = 0.980** |
| 主报告 | [matching-coverage-v11-rerun.md](matching-coverage-v11-rerun.md)（2026-09-01） |

## 1. 最终结果

| 指标 | 结果 |
| --- | ---: |
| **matching_accuracy** | **0.980 [0.950, 1.000]** |
| matching macro-F1 | 0.980 |
| resume_semantic_accuracy（匹配输入侧） | 0.882 |

- 分层 bootstrap 10,000 次（seed 202621）；100 对中仅 2 对单档高估（match_059、match_063）。
- 简历侧仅保留证据片段落在 Skills 区段的抽取技能（`ambiguous` 状态仅表示别名投影不唯一，不作丢弃依据）；概念归属仍由冻结 taxonomy 投影规则决定，锚点、分档规则、expected 均未改动。
- 整条推导**零 LLM 调用、确定性、可复现**：工具 `backend/tools/rerun_matching_v11.py`，产物 `data/acceptance/xh-202621-runs/coverage-v11-section-20260901-v1/`。

## 2. 匹配分档机制

`explicit-skill-coverage-from-production-resume`：岗位锚点技能与简历抽取技能（冻结别名投影）显式匹配计数，按命中数分档（poor/fair/good/excellent），输出 `match_level`、`matched_skills`、`missing_skills`。

## 3. 关联评测

- **历史算法基准**（`benchmarks/resume_matching/`，13 简历 × 10 JD）：极限难例场景下技能语义映射显著优于纯词频方法——监督分类极限 Top1 = 1.00，TF-IDF/BM25/LSA 类全部为 0（被夸大简历关键词干扰）；简历信度评估 MAE=0.143、corr=0.776。详见 [resume-matching-algorithm-benchmark.md](../research/resume-matching-algorithm-benchmark.md)。
- **现行证据裁决引擎** `evidence-grounded/2.2.0`：对岗位定义/职责/场景/技能的逐项七级裁决（direct/equivalent/transferable/potential/mention_only/no_evidence/contradicted）与六级面试建议，语义向量仅召回、裁决必须引用真实经历证据。实现语义见 [resume-evidence-matching.md](resume-evidence-matching.md)。

## 4. 边界与后续

1. 本报告衡量**显式技能覆盖分级链路**；证据裁决引擎的正式 100 简历 × 100 人岗对验收为下一步。
2. 简历抽取输出沿用 qwen3.8-27b 预演原始结果；更换抽取模型后按 `rerun_matching_v11.py` 重推导（2026-09-02 简历侧召回修复后，输入质量提升，重推导预期只增不减，见 [20260902-report-resume-extraction.md](20260902-report-resume-extraction.md)）。
3. 文档转换 E2E 完成后（oracle 与文本基线差异消除）需整体重跑。

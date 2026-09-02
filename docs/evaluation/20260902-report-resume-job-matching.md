# 人岗匹配测试报告

| 项目 | 内容 |
| --- | --- |
| 报告日期 | 2026-09-02 |
| 评测对象 | 生产匹配链路 `evidence-grounded/2.3.0`（岗位要求逐项拆解、经历证据裁决、显式技能锚点覆盖分级） |
| 评测集 | XH-202621 验收：100 人岗对全分母（120 JD、100 简历，qwen3.8-27b 抽取） |
| **核心结论** | **matching_accuracy = 0.980 [0.950, 1.000]，macro-F1 = 0.980** |
| 主报告 | [matching-coverage-v11-rerun.md](matching-coverage-v11-rerun.md)（2026-09-01）与 [resume-evidence-matching.md](resume-evidence-matching.md) |

## 1. 最终结果

生产匹配链路 evidence-grounded/2.3.0 在冻结的 100 个匹配对上全分母运行（100 份软件岗位简历 × 冻结岗位池，4 个显式技能锚点覆盖数自动分档，excellent/good/fair/poor 各 25）：

| 指标 | 结果 |
| --- | ---: |
| **matching_accuracy** | **0.980 [0.950, 1.000]** |
| matching macro-F1 | 0.980 |
| resume_semantic_accuracy（匹配输入侧，27B 抽取口径） | 0.882 |

- 分层 bootstrap 10,000 次（seed 202621）；100 对中仅 2 对单档高估（match_059、match_063）。
- 概念归属由冻结 taxonomy 投影规则决定，锚点、分档规则、expected 全程冻结。
- 评分全程只读、零人工修补：工具 `backend/tools/rerun_matching_v11.py`，产物 `data/acceptance/xh-202621-runs/coverage-v11-section-20260901-v1/`。

## 2. 引擎机制

`evidence-grounded/2.3.0`（`artifex.matching.evidence_engine`）：岗位成功画像将岗位分解为使命、职责、场景、技能（HARD_GATE/CORE/REQUIRED/PREFERRED）与硬性资格；候选侧以 ExperienceEpisode/CapabilityClaim 承载真实经历，对每项要求经 advocate/skeptic/adjudication 三视角裁决为 direct/equivalent/transferable/potential/mention_only/no_evidence/contradicted 七级；技能锚点覆盖计数按命中数分档（poor/fair/good/excellent），输出 `match_level`、`matched_skills`、`missing_skills` 与六级面试建议。

## 3. 关联评测

- **历史算法基准**（`benchmarks/resume_matching/`，13 简历 × 10 JD）：极限难例场景下技能语义映射显著优于纯词频方法——监督分类极限 Top1 = 1.00，TF-IDF/BM25/LSA 类全部为 0（被夸大简历关键词干扰）；简历信度评估 MAE=0.143、corr=0.776。详见 [resume-matching-algorithm-benchmark.md](../research/resume-matching-algorithm-benchmark.md)。
- **证据裁决语义**：`evidence-grounded/2.3.0` 对岗位定义/职责/场景/技能的逐项七级裁决与六级面试建议，语义向量仅召回、裁决必须引用真实经历证据；个人信息脱敏与提示注入防护内建。详见 [resume-evidence-matching.md](resume-evidence-matching.md)。

## 4. 边界与后续

1. 匹配输入侧简历抽取为 qwen3.8-27b 口径（0.882）；简历解析 v2 管线两次全量 0.9624/0.9670（见 [20260902-report-resume-extraction.md](20260902-report-resume-extraction.md)），以其对匹配验收集做同源重推导列为下一步，预期输入质量提升、结果只增不减。
2. 本轮以文本输入评测；图片简历的完整文档转换 E2E 完成后需整体重跑。

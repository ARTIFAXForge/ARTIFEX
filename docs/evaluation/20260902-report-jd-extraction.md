# JD 解析测试报告

| 项目 | 内容 |
| --- | --- |
| 报告日期 | 2026-09-02 |
| 评测对象 | JD 抽取链路：Qwen3.5-0.8B + LoRA checkpoint-1600（微调模型） |
| 评测集 | `artifex-jd-reviewed-100-v2`（100 条单岗位、计算机相关 JD） |
| **核心结论** | **契约门控语义正确率 94.00%，三轮逐轮一致，稳定性门禁（≥93%）通过** |
| 主报告 | [qwen35-08b-checkpoint1600-jd-extraction-evaluation.md](qwen35-08b-checkpoint1600-jd-extraction-evaluation.md)（2026-08-28） |

## 1. 最终结果

100 条 JD × 3 轮 = 300 次抽取，同一模型、同一提示词、`seed=42`、`temperature=0`、`do_sample=false`、关闭 thinking。

| 指标 | 结果 |
| --- | ---: |
| JSON 有效率 | **100.00%**（300/300） |
| 生产修复后契约通过率 | **100.00%**（300/300） |
| 契约门控语义平均分 | **96.40%** |
| **契约门控语义正确率（主指标，逐轮）** | **94.00% / 94.00% / 94.00%** |
| 稳定性门禁 | **通过**（≥3 轮 × 每轮 100 条 × 每轮 ≥93%） |

## 2. 评分口径

单次抽取判定为"正确"必须同时满足：生产契约有效 **且** 加权语义分 ≥ 0.90。权重结构：

```text
S = 0.12×normalized_title + 0.08×field + 0.05×level + 0.20×responsibilities
  + 0.30×required_skills + 0.10×preferred_skills + 0.10×application_scenarios
  + 0.05×evidence
```

- 技能/职责匹配：规范化 + 通用别名（`Golang→Go`、`JS→JavaScript`）+ 组合技能展开（`C/C++→C、C++`）后的确定性最大二分匹配 F1，单对相似度阈值 0.72。
- 应用场景采用 Recall（人工参考答案不穷举开放世界场景）。
- 评测器无 LLM 裁判，同一输入同一政策下评分确定性可复现。

## 3. 交付物

最终评测包：`outputs/jd-extraction-human-review-v2/evaluation-package/artifex-jd-evaluation-v2-checkpoint1600-stable-93.zip`（SHA-256 `9d8803e739414fca45d9a0e29ce26829eba54a28c93a05950f082df601f1de28`）。

## 4. 边界

本结论限于当前 100 条内部回归集、冻结语义政策和本次运行环境；不泛化到训练集外/时间外分布，不等同于前端/API/数据库/图数据库全链路验收。

## 5. 关联记录

| 记录 | 位置 |
| --- | --- |
| XH-202621 验收 JD 冻结协议 | [xh-202621-acceptance-test-plan.md](xh-202621-acceptance-test-plan.md) |
| JD 质量评分口径 | [jd-quality-evaluation-rubric.md](jd-quality-evaluation-rubric.md) |
| 验收 runner（`--phases jd`） | `backend/tools/run_xh202621_acceptance.py` |
| JD 冻结校验（保护哈希） | `backend/tools/validate_jd_freeze.py` |

# T37 · T5 测试集上结论的稳健性

> 由 `scripts/t37_robustness.py` 生成，口径与 T17 相同。逐个标注员的数只留在本机（`data/annotation_results/t37_loao_by_annotator.json`），这里只放范围。

## 一、轮流去掉一位标注员

对作首标 ≥ 10 条的 3 位标注员，每次去掉其中一位作首标的全部岗位重算。

| 模型 | 全部：领域 / 等级 / 技能 F1 | 去掉一位后的范围：领域 | 等级 | 技能 F1 |
|---|---|---|---|---|
| 4b_ckpt2100_T5_r1 | 0.683 / 0.728 / 0.339 | 0.615–0.721 | 0.696–0.741 | 0.295–0.351 |
| T8_glm53flash_r1 | 0.737 / 0.658 / 0.272 | 0.606–0.786 | 0.630–0.667 | 0.240–0.284 |
| teacher_deepseek-v4-flash_prompt1.2.0 | 0.702 / 0.682 / 0.338 | 0.615–0.746 | 0.674–0.688 | 0.301–0.348 |

各次去掉一位后，模型的排序（从高到低）出现的次数：

- field_acc：4b_ckpt2100_T5_r1 > teacher_deepseek-v4-flash_prompt1.2.0 > T8_glm53flash_r1（1 次）；T8_glm53flash_r1 > teacher_deepseek-v4-flash_prompt1.2.0 > 4b_ckpt2100_T5_r1（2 次）
- level_acc：4b_ckpt2100_T5_r1 > teacher_deepseek-v4-flash_prompt1.2.0 > T8_glm53flash_r1（3 次）
- skill_f1_doc_mean：teacher_deepseek-v4-flash_prompt1.2.0 > 4b_ckpt2100_T5_r1 > T8_glm53flash_r1（1 次）；4b_ckpt2100_T5_r1 > teacher_deepseek-v4-flash_prompt1.2.0 > T8_glm53flash_r1（2 次）

## 二、两两之间差距最多有多大（配对 bootstrap 的 90% 置信区间；TOST）

区间整个落在 ±δ 之内，即可在容差 δ 下宣称两者等价；「最小等价容差」就是能这样宣称的最小 δ。差值为后者减前者。

| 比较 | 领域准确率差 [90% CI] | 最小等价容差 | 等级准确率差 [90% CI] | 最小等价容差 | 逐条技能 F1 差 [90% CI] | 最小等价容差 |
|---|---|---:|---|---:|---|---:|
| 4b_ckpt2100_T5_r1 vs T8_glm53flash_r1 | +0.053 [+0.017, +0.093] | 0.093 | -0.070 [-0.115, -0.024] | 0.115 | -0.067 [-0.082, -0.051] | 0.082 |
| 4b_ckpt2100_T5_r1 vs teacher_deepseek-v4-flash_prompt1.2.0 | +0.017 [-0.020, +0.053] | 0.053 | -0.045 [-0.087, -0.004] | 0.087 | -0.002 [-0.015, +0.011] | 0.015 |
| T8_glm53flash_r1 vs teacher_deepseek-v4-flash_prompt1.2.0 | -0.037 [-0.074, -0.003] | 0.074 | +0.025 [-0.025, +0.073] | 0.073 | +0.065 [+0.050, +0.080] | 0.080 |

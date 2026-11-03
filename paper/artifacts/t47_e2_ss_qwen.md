# T47 · Qwen 那一对（T55）：SkillSpan（E2）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-31T23:32:16。按 `artifacts/t55_qwen_pair_plan.md` 执行，只分析这一次。A = `ss_qwen25_7b_r1`（Qwen2.5-7B-Instruct），B = `ss_qwen3_8b_r1`（Qwen3-8B）；两边都成功的岗位 261 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 23 个技能里，6 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：是。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| social | 0.621 | 0.766 | +0.146 | 3.24e-08 | 是 |
| cognitive | 0.402 | 0.536 | +0.134 | 2.17e-05 | 是 |
| character | 0.222 | 0.303 | +0.081 | 0.00549 | 是 |
| computer | 0.077 | 0.050 | -0.027 | 0.0654 | 否 |
| language | 0.218 | 0.261 | +0.042 | 0.0801 | 否 |
| people_management | 0.153 | 0.180 | +0.027 | 0.118 | 否 |
| project_management | 0.126 | 0.111 | -0.015 | 0.344 | 否 |
| customer_service | 0.107 | 0.123 | +0.015 | 0.523 | 否 |
| software | 0.529 | 0.540 | +0.011 | 0.549 | 否 |
| domain | 0.985 | 0.992 | +0.008 | 0.688 | 否 |
| writing | 0.134 | 0.123 | -0.011 | 0.711 | 否 |
| financial | 0.081 | 0.073 | -0.008 | 0.774 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| communication skills | social | 0.130 | 0.280 | +0.149 | 1.52e-07 |
| written communication | writing | 0.073 | 0.015 | -0.058 | 0.000729 |
| java | software | 0.100 | 0.042 | -0.058 | 0.00149 |
| team collaboration | social | 0.011 | 0.061 | +0.050 | 0.00235 |
| team player | social | 0.046 | 0.008 | -0.038 | 0.00635 |
| problem-solving skills | cognitive | 0.008 | 0.038 | +0.031 | 0.00781 |

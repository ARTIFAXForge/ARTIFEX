# T47 · Qwen3.5-9B 探索组（T61，只描述）：SkillSpan（E2）

> 由 `scripts/t47_english_pairs.py` 生成，2026-11-04T07:31:51。按 `artifacts/t61_qwen35_exploratory_plan.md` 执行，只分析这一次。A = `ss_qwen3_8b_r1`（Qwen3-8B），B = `ss_qwen35_9b_r1`（Qwen3.5-9B）；两边都成功的岗位 260 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 42 个技能里，16 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：否。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| writing | 0.123 | 0.258 | +0.135 | 1.05e-08 | 是 |
| language | 0.262 | 0.381 | +0.119 | 7.84e-07 | 是 |
| customer_service | 0.123 | 0.200 | +0.077 | 8.8e-05 | 是 |
| software | 0.538 | 0.600 | +0.061 | 0.000145 | 是 |
| financial | 0.073 | 0.131 | +0.058 | 0.000275 | 是 |
| character | 0.304 | 0.365 | +0.061 | 0.0402 | 否 |
| cognitive | 0.538 | 0.600 | +0.061 | 0.0519 | 否 |
| social | 0.765 | 0.808 | +0.042 | 0.0989 | 否 |
| people_management | 0.177 | 0.204 | +0.027 | 0.143 | 否 |
| computer | 0.050 | 0.073 | +0.023 | 0.18 | 否 |
| domain | 0.992 | 0.985 | -0.008 | 0.688 | 否 |
| project_management | 0.112 | 0.112 | +0.000 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| python programming | software | 0.000 | 0.088 | +0.088 | 2.38e-07 |
| written communication | writing | 0.015 | 0.104 | +0.088 | 1.55e-06 |
| kubernetes | software | 0.015 | 0.085 | +0.069 | 7.63e-06 |
| javascript development | software | 0.004 | 0.065 | +0.061 | 3.05e-05 |
| communication skills | social | 0.281 | 0.158 | -0.123 | 4.22e-05 |
| java programming | software | 0.000 | 0.050 | +0.050 | 0.000244 |
| verbal communication | social | 0.008 | 0.058 | +0.050 | 0.000244 |
| spring framework | domain | 0.000 | 0.042 | +0.042 | 0.000977 |
| infrastructure architecture | domain | 0.000 | 0.038 | +0.038 | 0.00195 |
| java development | software | 0.011 | 0.050 | +0.038 | 0.00195 |
| application data architecture | domain | 0.004 | 0.038 | +0.035 | 0.00391 |
| react.js development | software | 0.004 | 0.038 | +0.035 | 0.00391 |
| pair programming | domain | 0.015 | 0.046 | +0.031 | 0.00781 |
| unit testing | domain | 0.008 | 0.038 | +0.031 | 0.00781 |
| code reviews | domain | 0.011 | 0.038 | +0.027 | 0.0156 |
| team collaboration | social | 0.061 | 0.119 | +0.058 | 0.0167 |

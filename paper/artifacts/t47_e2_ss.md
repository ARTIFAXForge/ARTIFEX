# T47 · 英文复现：SkillSpan（E2）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-30T08:39:28。按 `artifacts/t43_generality_plan.md` 执行，只分析这一次。A = `ss_glm47_r1`（GLM-4.7-Flash），B = `ss_glm53_r1`（GLM-5.3-Flash）；两边都成功的岗位 263 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 64 个技能里，14 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：是。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| social | 0.738 | 0.844 | +0.106 | 4.06e-05 | 是 |
| cognitive | 0.540 | 0.620 | +0.080 | 0.00646 | 是 |
| computer | 0.126 | 0.084 | -0.042 | 0.0192 | 是 |
| people_management | 0.194 | 0.247 | +0.053 | 0.0201 | 是 |
| character | 0.365 | 0.437 | +0.072 | 0.0204 | 是 |
| writing | 0.262 | 0.202 | -0.061 | 0.0226 | 是 |
| customer_service | 0.194 | 0.152 | -0.042 | 0.0708 | 否 |
| financial | 0.141 | 0.110 | -0.030 | 0.0768 | 否 |
| project_management | 0.118 | 0.106 | -0.011 | 0.508 | 否 |
| domain | 1.000 | 1.000 | +0.000 | 1.0 | 否 |
| language | 0.418 | 0.418 | +0.000 | 1.0 | 否 |
| software | 0.608 | 0.608 | +0.000 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| written communication | writing | 0.137 | 0.004 | -0.133 | 5.53e-10 |
| english language | language | 0.148 | 0.027 | -0.122 | 1.94e-08 |
| english fluency | language | 0.030 | 0.122 | +0.091 | 1.19e-07 |
| teamwork | social | 0.144 | 0.266 | +0.122 | 3.31e-06 |
| attention to detail | character | 0.038 | 0.099 | +0.061 | 0.000145 |
| verbal communication | social | 0.061 | 0.004 | -0.057 | 0.000275 |
| collaboration | social | 0.049 | 0.133 | +0.084 | 0.00068 |
| team collaboration | social | 0.072 | 0.011 | -0.061 | 0.000855 |
| problem solving | cognitive | 0.133 | 0.217 | +0.084 | 0.00164 |
| large collaborative teams | social | 0.038 | 0.000 | -0.038 | 0.00195 |
| team player | social | 0.042 | 0.004 | -0.038 | 0.00195 |
| best practices | domain | 0.038 | 0.004 | -0.034 | 0.00391 |
| leadership | people_management | 0.008 | 0.042 | +0.034 | 0.00391 |
| scrum | domain | 0.061 | 0.023 | -0.038 | 0.00635 |

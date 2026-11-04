# T47 · Qwen3.5-9B 探索组（T61，只描述）：USAJOBS（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-11-04T07:32:02。按 `artifacts/t61_qwen35_exploratory_plan.md` 执行，只分析这一次。A = `uj_qwen3_8b_r1`（Qwen3-8B），B = `uj_qwen35_9b_r1`（Qwen3.5-9B）；两边都成功的岗位 995 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 129 个技能里，62 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：否。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| financial | 0.131 | 0.194 | +0.063 | 1.29e-12 | 是 |
| customer_service | 0.311 | 0.379 | +0.068 | 8.22e-12 | 是 |
| language | 0.181 | 0.243 | +0.062 | 6.44e-09 | 是 |
| character | 0.169 | 0.239 | +0.070 | 3.67e-08 | 是 |
| writing | 0.197 | 0.274 | +0.077 | 4.17e-08 | 是 |
| people_management | 0.284 | 0.348 | +0.063 | 1.1e-07 | 是 |
| cognitive | 0.391 | 0.445 | +0.054 | 0.000376 | 是 |
| computer | 0.103 | 0.131 | +0.027 | 0.00155 | 是 |
| project_management | 0.047 | 0.032 | -0.015 | 0.0135 | 是 |
| software | 0.011 | 0.016 | +0.005 | 0.18 | 否 |
| social | 0.443 | 0.455 | +0.012 | 0.439 | 否 |
| domain | 0.995 | 0.996 | +0.001 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| spoken english proficiency | language | 0.004 | 0.097 | +0.092 | 1.18e-25 |
| written english proficiency | language | 0.009 | 0.087 | +0.078 | 2.69e-19 |
| communication skills | social | 0.069 | 0.007 | -0.062 | 2.14e-14 |
| security clearance | domain | 0.053 | 0.004 | -0.049 | 4.62e-14 |
| drug testing | domain | 0.054 | 0.006 | -0.048 | 6.12e-13 |
| travel requirements | domain | 0.036 | 0.000 | -0.036 | 2.91e-11 |
| background investigation | domain | 0.068 | 0.015 | -0.053 | 7.34e-11 |
| communication | social | 0.071 | 0.018 | -0.053 | 1.08e-09 |
| seasonal influenza vaccination | domain | 0.038 | 0.006 | -0.032 | 4.07e-09 |
| oral communication | social | 0.024 | 0.057 | +0.033 | 1.03e-07 |
| problem solving | cognitive | 0.112 | 0.059 | -0.052 | 5.65e-07 |
| written and spoken english proficiency | language | 0.070 | 0.027 | -0.043 | 6.11e-07 |
| data analysis | cognitive | 0.057 | 0.020 | -0.037 | 7.51e-07 |
| probationary period | domain | 0.021 | 0.001 | -0.020 | 1.91e-06 |
| spoken english | language | 0.000 | 0.017 | +0.017 | 1.53e-05 |
| interdisciplinary team collaboration | social | 0.013 | 0.034 | +0.021 | 4.92e-05 |
| effective communication | social | 0.022 | 0.003 | -0.019 | 6.6e-05 |
| maintaining security of the institution | domain | 0.000 | 0.014 | +0.014 | 0.000122 |
| self-management support | domain | 0.000 | 0.014 | +0.014 | 0.000122 |
| coronavirus vaccination | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| travel on military and commercial aircraft | domain | 0.001 | 0.014 | +0.013 | 0.000244 |
| emergency response | domain | 0.028 | 0.011 | -0.017 | 0.000488 |
| project management | project_management | 0.041 | 0.020 | -0.021 | 0.000508 |
| teamwork | social | 0.050 | 0.024 | -0.026 | 0.000535 |
| valid driver's license | domain | 0.023 | 0.006 | -0.017 | 0.000911 |
| supervisory skills | people_management | 0.014 | 0.001 | -0.013 | 0.000977 |
| procedure development | domain | 0.000 | 0.011 | +0.011 | 0.000977 |
| quality control | domain | 0.013 | 0.002 | -0.011 | 0.000977 |
| weekend work | domain | 0.000 | 0.011 | +0.011 | 0.000977 |
| customer service skills | customer_service | 0.014 | 0.004 | -0.010 | 0.00195 |
| interagency coordination | domain | 0.012 | 0.002 | -0.010 | 0.00195 |
| overtime work | domain | 0.000 | 0.010 | +0.010 | 0.00195 |
| technical skills | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| therapeutic relationships | domain | 0.011 | 0.001 | -0.010 | 0.00195 |
| vehicle operation | domain | 0.013 | 0.003 | -0.010 | 0.00195 |
| report preparation | domain | 0.034 | 0.015 | -0.019 | 0.00338 |
| physical fitness | domain | 0.015 | 0.004 | -0.011 | 0.00342 |
| technical expertise | domain | 0.014 | 0.003 | -0.011 | 0.00342 |
| equipment maintenance | domain | 0.027 | 0.011 | -0.016 | 0.00372 |
| data management | domain | 0.014 | 0.002 | -0.012 | 0.00418 |
| program planning | domain | 0.003 | 0.015 | +0.012 | 0.00418 |
| interdisciplinary collaboration | social | 0.038 | 0.021 | -0.017 | 0.00455 |
| bls certification | domain | 0.011 | 0.001 | -0.010 | 0.00635 |
| interagency collaboration | social | 0.011 | 0.001 | -0.010 | 0.00635 |
| lifting capacity | domain | 0.011 | 0.001 | -0.010 | 0.00635 |
| team coordination | domain | 0.012 | 0.002 | -0.010 | 0.00635 |
| english proficiency | language | 0.013 | 0.002 | -0.011 | 0.00739 |
| staff supervision | people_management | 0.003 | 0.014 | +0.011 | 0.00739 |
| patient advocacy | customer_service | 0.004 | 0.012 | +0.008 | 0.00781 |
| team collaboration | social | 0.028 | 0.013 | -0.015 | 0.00813 |
| cash handling | domain | 0.001 | 0.010 | +0.009 | 0.0117 |
| document preparation | domain | 0.011 | 0.002 | -0.009 | 0.0117 |
| priority setting | domain | 0.001 | 0.010 | +0.009 | 0.0117 |
| documentation | writing | 0.014 | 0.003 | -0.011 | 0.0127 |
| nursing licensure | domain | 0.003 | 0.014 | +0.011 | 0.0127 |
| maintaining institutional security | domain | 0.003 | 0.013 | +0.010 | 0.0129 |
| nursing process | domain | 0.006 | 0.016 | +0.010 | 0.0129 |
| technical guidance | domain | 0.015 | 0.005 | -0.010 | 0.0129 |
| administrative support | domain | 0.018 | 0.007 | -0.011 | 0.0192 |
| attention to detail | character | 0.050 | 0.036 | -0.014 | 0.0201 |
| equipment operation | domain | 0.014 | 0.004 | -0.010 | 0.0213 |
| problem-solving | cognitive | 0.012 | 0.003 | -0.009 | 0.0225 |

# T47 · Qwen 那一对（T55）：USAJOBS（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-31T23:32:20。按 `artifacts/t55_qwen_pair_plan.md` 执行，只分析这一次。A = `uj_qwen25_7b_r1`（Qwen2.5-7B-Instruct），B = `uj_qwen3_8b_r1`（Qwen3-8B）；两边都成功的岗位 979 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 128 个技能里，69 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：是。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| social | 0.315 | 0.440 | +0.126 | 2.21e-17 | 是 |
| cognitive | 0.301 | 0.395 | +0.094 | 3.5e-11 | 是 |
| people_management | 0.215 | 0.283 | +0.067 | 2.78e-08 | 是 |
| character | 0.110 | 0.167 | +0.056 | 4.69e-07 | 是 |
| customer_service | 0.255 | 0.306 | +0.051 | 3.87e-06 | 是 |
| language | 0.227 | 0.180 | -0.047 | 9.1e-06 | 是 |
| writing | 0.139 | 0.195 | +0.056 | 1.54e-05 | 是 |
| computer | 0.079 | 0.105 | +0.027 | 0.000686 | 是 |
| project_management | 0.066 | 0.049 | -0.017 | 0.00948 | 是 |
| domain | 0.989 | 0.995 | +0.006 | 0.109 | 否 |
| financial | 0.135 | 0.132 | -0.003 | 0.791 | 否 |
| software | 0.010 | 0.011 | +0.001 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| u.s. citizenship | domain | 0.287 | 0.016 | -0.271 | 5.11e-71 |
| selective service registration | domain | 0.139 | 0.015 | -0.124 | 5.56e-27 |
| us citizenship | domain | 0.076 | 0.002 | -0.073 | 7.94e-21 |
| communication skills | social | 0.011 | 0.068 | +0.057 | 8.18e-13 |
| specialized experience | domain | 0.054 | 0.008 | -0.046 | 7.05e-11 |
| travel | domain | 0.035 | 0.001 | -0.034 | 2.1e-09 |
| travel requirements | domain | 0.003 | 0.038 | +0.035 | 1.95e-08 |
| background/security investigation | domain | 0.040 | 0.004 | -0.036 | 3.11e-08 |
| training | domain | 0.033 | 0.003 | -0.030 | 1.31e-07 |
| written communication | writing | 0.031 | 0.080 | +0.049 | 1.33e-07 |
| supervisory experience | people_management | 0.032 | 0.003 | -0.029 | 2.46e-07 |
| liaison | domain | 0.021 | 0.000 | -0.021 | 9.54e-07 |
| time-in-grade requirement | domain | 0.021 | 0.000 | -0.021 | 9.54e-07 |
| nursing education | domain | 0.004 | 0.030 | +0.025 | 1.62e-06 |
| team collaboration | social | 0.003 | 0.027 | +0.024 | 5.65e-06 |
| background investigation | domain | 0.122 | 0.067 | -0.054 | 8.12e-06 |
| interdisciplinary collaboration | social | 0.012 | 0.039 | +0.027 | 1.29e-05 |
| direct deposit | domain | 0.017 | 0.000 | -0.017 | 1.53e-05 |
| attention to detail | character | 0.027 | 0.048 | +0.021 | 1.94e-05 |
| secret security clearance | domain | 0.021 | 0.003 | -0.018 | 4.01e-05 |
| report preparation | domain | 0.010 | 0.036 | +0.025 | 4.13e-05 |
| driver's license | domain | 0.039 | 0.012 | -0.027 | 4.23e-05 |
| effective communication | social | 0.005 | 0.022 | +0.017 | 7.63e-05 |
| reporting | domain | 0.020 | 0.003 | -0.017 | 7.63e-05 |
| written and spoken english proficiency | language | 0.113 | 0.070 | -0.043 | 8.98e-05 |
| e-verify | domain | 0.014 | 0.000 | -0.014 | 0.000122 |
| strategic planning | domain | 0.007 | 0.028 | +0.020 | 0.00018 |
| drug test | domain | 0.020 | 0.003 | -0.017 | 0.000221 |
| drug testing | domain | 0.024 | 0.054 | +0.031 | 0.000287 |
| interagency coordination | domain | 0.000 | 0.012 | +0.012 | 0.000488 |
| education | domain | 0.016 | 0.002 | -0.014 | 0.000519 |
| supervision | people_management | 0.017 | 0.003 | -0.014 | 0.000519 |
| shift work | domain | 0.017 | 0.004 | -0.013 | 0.000977 |
| customer service skills | customer_service | 0.003 | 0.014 | +0.011 | 0.000977 |
| equipment operation | domain | 0.003 | 0.014 | +0.011 | 0.000977 |
| lifting capacity | domain | 0.000 | 0.011 | +0.011 | 0.000977 |
| typing | computer | 0.011 | 0.000 | -0.011 | 0.000977 |
| valid state driver's license | domain | 0.013 | 0.002 | -0.011 | 0.000977 |
| care coordination | domain | 0.007 | 0.021 | +0.014 | 0.00131 |
| background check | domain | 0.014 | 0.002 | -0.012 | 0.00183 |
| lifting | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| medical terminology knowledge | domain | 0.000 | 0.010 | +0.010 | 0.00195 |
| patient education | customer_service | 0.024 | 0.041 | +0.017 | 0.00232 |
| appointment scheduling | domain | 0.006 | 0.019 | +0.013 | 0.00235 |
| scheduling | domain | 0.015 | 0.002 | -0.013 | 0.00235 |
| e-verify eligibility | domain | 0.010 | 0.001 | -0.009 | 0.00391 |
| record maintenance | domain | 0.001 | 0.010 | +0.009 | 0.00391 |
| residency requirement | domain | 0.011 | 0.002 | -0.009 | 0.00391 |
| equipment maintenance | domain | 0.011 | 0.027 | +0.015 | 0.00408 |
| valid driver's license | domain | 0.008 | 0.024 | +0.015 | 0.00408 |
| teamwork | social | 0.028 | 0.050 | +0.022 | 0.00456 |
| project management | project_management | 0.061 | 0.042 | -0.019 | 0.0054 |
| consultation | domain | 0.012 | 0.002 | -0.010 | 0.00635 |
| professional development | domain | 0.004 | 0.014 | +0.010 | 0.00635 |
| program evaluation | domain | 0.005 | 0.015 | +0.010 | 0.00635 |
| drug screening | domain | 0.021 | 0.008 | -0.013 | 0.0072 |
| problem-solving | cognitive | 0.002 | 0.013 | +0.011 | 0.00739 |
| problem solving | cognitive | 0.083 | 0.111 | +0.029 | 0.0078 |
| regulatory compliance | domain | 0.020 | 0.037 | +0.016 | 0.00904 |
| emergency response | domain | 0.014 | 0.028 | +0.013 | 0.0106 |
| coronavirus vaccination | domain | 0.001 | 0.010 | +0.009 | 0.0117 |
| interpersonal communication | social | 0.001 | 0.010 | +0.009 | 0.0117 |
| security maintenance | domain | 0.002 | 0.011 | +0.009 | 0.0117 |
| technical skills | domain | 0.001 | 0.010 | +0.009 | 0.0117 |
| vehicle operation | domain | 0.004 | 0.013 | +0.009 | 0.0117 |
| oral communication | social | 0.036 | 0.025 | -0.011 | 0.0127 |
| interagency collaboration | social | 0.002 | 0.010 | +0.008 | 0.0215 |
| team coordination | domain | 0.003 | 0.012 | +0.009 | 0.0225 |
| troubleshooting | cognitive | 0.014 | 0.005 | -0.009 | 0.0225 |

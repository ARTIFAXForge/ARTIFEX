# T47 · Qwen 那一对（T55）：NYC Jobs（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-31T23:32:18。按 `artifacts/t55_qwen_pair_plan.md` 执行，只分析这一次。A = `nyc_qwen25_7b_r1`（Qwen2.5-7B-Instruct），B = `nyc_qwen3_8b_r1`（Qwen3-8B）；两边都成功的岗位 1291 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 218 个技能里，125 个抽取率显著不同（BH 5%）。
- **Q1 换代对重跑**：换代 125/218，同一模型重跑（`nyc_qwen3_8b_r2`）0/146；单侧 Fisher p = 1.01e-37；成立：是。
- **E-H8c（类别层只有软技能类别明显移动）**：是。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| writing | 0.519 | 0.399 | -0.120 | 2.04e-20 | 是 |
| project_management | 0.284 | 0.199 | -0.085 | 1.89e-19 | 是 |
| financial | 0.142 | 0.101 | -0.042 | 1.85e-08 | 是 |
| social | 0.663 | 0.726 | +0.063 | 3.95e-07 | 是 |
| computer | 0.390 | 0.424 | +0.035 | 0.000487 | 是 |
| character | 0.423 | 0.462 | +0.040 | 0.00129 | 是 |
| domain | 0.980 | 0.964 | -0.016 | 0.00864 | 是 |
| people_management | 0.284 | 0.267 | -0.017 | 0.0924 | 否 |
| software | 0.099 | 0.091 | -0.009 | 0.144 | 否 |
| cognitive | 0.483 | 0.465 | -0.018 | 0.148 | 否 |
| customer_service | 0.136 | 0.126 | -0.011 | 0.161 | 否 |
| language | 0.050 | 0.046 | -0.004 | 0.424 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| written communication | writing | 0.315 | 0.102 | -0.213 | 5.76e-59 |
| project management | project_management | 0.274 | 0.142 | -0.132 | 6.1e-36 |
| oral communication | social | 0.089 | 0.005 | -0.084 | 1.22e-29 |
| communication skills | social | 0.087 | 0.222 | +0.134 | 3.59e-28 |
| reporting | domain | 0.051 | 0.002 | -0.050 | 1.08e-19 |
| communication | social | 0.099 | 0.029 | -0.070 | 3.28e-15 |
| training | domain | 0.036 | 0.001 | -0.035 | 5.68e-14 |
| verbal communication | social | 0.122 | 0.053 | -0.069 | 9.58e-14 |
| supervisory experience | people_management | 0.092 | 0.045 | -0.047 | 1.59e-11 |
| customer service | customer_service | 0.063 | 0.026 | -0.037 | 9.72e-11 |
| supervision | people_management | 0.036 | 0.005 | -0.031 | 4.62e-10 |
| interpersonal skills | social | 0.131 | 0.081 | -0.050 | 6.33e-09 |
| writing | writing | 0.022 | 0.000 | -0.022 | 7.45e-09 |
| research | cognitive | 0.025 | 0.001 | -0.024 | 7.92e-09 |
| valid driver's license | domain | 0.002 | 0.025 | +0.023 | 1.54e-08 |
| leadership | people_management | 0.030 | 0.005 | -0.026 | 3.61e-08 |
| administrative experience | domain | 0.028 | 0.005 | -0.023 | 6.94e-08 |
| problem solving | cognitive | 0.106 | 0.057 | -0.050 | 9.45e-08 |
| time management | character | 0.072 | 0.035 | -0.037 | 1.94e-07 |
| detail orientation | domain | 0.022 | 0.002 | -0.019 | 4.17e-07 |
| liaison | domain | 0.016 | 0.000 | -0.016 | 9.54e-07 |
| motor vehicle driver license | domain | 0.001 | 0.017 | +0.016 | 9.54e-07 |
| excel proficiency | computer | 0.023 | 0.004 | -0.019 | 1.62e-06 |
| data entry | computer | 0.038 | 0.016 | -0.022 | 1.94e-06 |
| excellent communication skills | social | 0.005 | 0.026 | +0.020 | 2.56e-06 |
| microsoft office | computer | 0.026 | 0.005 | -0.021 | 3.47e-06 |
| team collaboration | social | 0.005 | 0.024 | +0.019 | 4.65e-06 |
| organization | domain | 0.015 | 0.001 | -0.014 | 7.63e-06 |
| microsoft office suite proficiency | computer | 0.001 | 0.014 | +0.013 | 1.53e-05 |
| scheduling | domain | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| travel | domain | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| report writing | writing | 0.034 | 0.012 | -0.022 | 1.54e-05 |
| writing skills | writing | 0.050 | 0.026 | -0.024 | 3.31e-05 |
| quality assurance | domain | 0.026 | 0.010 | -0.015 | 3.59e-05 |
| confidentiality | domain | 0.039 | 0.016 | -0.022 | 3.85e-05 |
| teamwork | social | 0.090 | 0.057 | -0.033 | 3.89e-05 |
| financial analysis | financial | 0.015 | 0.003 | -0.012 | 6.1e-05 |
| conflict resolution | domain | 0.020 | 0.005 | -0.015 | 6.6e-05 |
| problem-solving skills | cognitive | 0.013 | 0.034 | +0.021 | 9.85e-05 |
| autocad | software | 0.020 | 0.006 | -0.014 | 0.000121 |
| high school diploma | domain | 0.012 | 0.002 | -0.011 | 0.000122 |
| troubleshooting | cognitive | 0.012 | 0.002 | -0.011 | 0.000122 |
| customer service skills | customer_service | 0.003 | 0.015 | +0.012 | 0.000145 |
| program development | domain | 0.015 | 0.002 | -0.012 | 0.000145 |
| record keeping | domain | 0.032 | 0.014 | -0.018 | 0.000191 |
| accounting | financial | 0.010 | 0.000 | -0.010 | 0.000244 |
| clerical experience | domain | 0.012 | 0.002 | -0.010 | 0.000244 |
| multi-trade project management | project_management | 0.003 | 0.013 | +0.010 | 0.000244 |
| prioritization | domain | 0.012 | 0.002 | -0.010 | 0.000244 |
| project management skills | project_management | 0.001 | 0.012 | +0.012 | 0.000275 |
| excel | computer | 0.021 | 0.006 | -0.015 | 0.000311 |
| report preparation | domain | 0.019 | 0.040 | +0.022 | 0.000394 |
| public health | domain | 0.014 | 0.002 | -0.012 | 0.000402 |
| analytical and problem-solving skills | cognitive | 0.000 | 0.009 | +0.009 | 0.000488 |
| assess consultant/contractor performance | domain | 0.000 | 0.009 | +0.009 | 0.000488 |
| detailed understanding of permitting | domain | 0.000 | 0.009 | +0.009 | 0.000488 |
| effective time management practices | character | 0.000 | 0.009 | +0.009 | 0.000488 |
| experience in writing and reviewing contract specifications | writing | 0.000 | 0.009 | +0.009 | 0.000488 |
| proficient oral and written communication skills | writing | 0.000 | 0.009 | +0.009 | 0.000488 |
| understand schedule implications of change orders | domain | 0.000 | 0.009 | +0.009 | 0.000488 |
| microsoft office proficiency | computer | 0.047 | 0.070 | +0.023 | 0.000535 |
| data analysis | cognitive | 0.108 | 0.081 | -0.028 | 0.000684 |
| community work experience | domain | 0.016 | 0.005 | -0.012 | 0.000729 |
| contract management | domain | 0.023 | 0.011 | -0.012 | 0.000855 |
| driver's license | domain | 0.034 | 0.017 | -0.017 | 0.000941 |
| microsoft excel proficiency | computer | 0.005 | 0.015 | +0.010 | 0.000977 |
| negotiation | social | 0.012 | 0.002 | -0.010 | 0.000977 |
| assess applicability and appropriateness of field investigation protocols | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| civil engineering | domain | 0.009 | 0.000 | -0.009 | 0.000977 |
| critical thinking skills | cognitive | 0.000 | 0.009 | +0.009 | 0.000977 |
| determine adequacy and completeness of field investigation plans | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| driving | domain | 0.009 | 0.000 | -0.009 | 0.000977 |
| engineering reports understanding | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| knowledge of engineering design and construction industry standards | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| multitasking ability | character | 0.000 | 0.009 | +0.009 | 0.000977 |
| permitting | domain | 0.009 | 0.000 | -0.009 | 0.000977 |
| review, interpret and approve complex contract documents | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| strong technical skills | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| understand necessary project resources | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| understand process to prepare communication management plan | social | 0.000 | 0.009 | +0.009 | 0.000977 |
| wastewater treatment systems | domain | 0.009 | 0.001 | -0.009 | 0.000977 |
| working knowledge of current safety and design standards | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| analytical skills | cognitive | 0.077 | 0.053 | -0.024 | 0.00117 |
| bilingual | language | 0.016 | 0.005 | -0.012 | 0.00149 |
| legal research | cognitive | 0.029 | 0.017 | -0.012 | 0.00149 |
| quantitative analysis | cognitive | 0.015 | 0.005 | -0.009 | 0.00183 |
| safety standards | domain | 0.009 | 0.001 | -0.008 | 0.00195 |
| legal experience | domain | 0.015 | 0.005 | -0.011 | 0.00258 |
| collaboration | social | 0.041 | 0.022 | -0.019 | 0.00263 |
| bachelor's degree | domain | 0.010 | 0.002 | -0.009 | 0.00342 |
| leadership skills | people_management | 0.006 | 0.015 | +0.009 | 0.00342 |
| ms word | computer | 0.008 | 0.001 | -0.007 | 0.00391 |
| strong computer skills | computer | 0.001 | 0.008 | +0.007 | 0.00391 |
| travel ability | domain | 0.001 | 0.008 | +0.007 | 0.00391 |
| supervisory skills | people_management | 0.025 | 0.013 | -0.012 | 0.00408 |
| liaison role | domain | 0.001 | 0.009 | +0.008 | 0.00635 |
| fast-paced environment | domain | 0.029 | 0.017 | -0.012 | 0.007 |
| construction project management | project_management | 0.015 | 0.005 | -0.010 | 0.0072 |
| construction management | domain | 0.015 | 0.006 | -0.009 | 0.00739 |
| driver license | domain | 0.011 | 0.002 | -0.009 | 0.00739 |
| excellent interpersonal skills | social | 0.004 | 0.012 | +0.009 | 0.00739 |
| judgment | domain | 0.011 | 0.002 | -0.009 | 0.00739 |
| sql | software | 0.018 | 0.009 | -0.009 | 0.00754 |
| strong communication skills | social | 0.003 | 0.012 | +0.009 | 0.00754 |
| data analytics | domain | 0.009 | 0.003 | -0.006 | 0.00781 |
| env sp credential | domain | 0.008 | 0.002 | -0.006 | 0.00781 |
| task prioritization | domain | 0.002 | 0.009 | +0.006 | 0.00781 |
| written and verbal communication | writing | 0.009 | 0.021 | +0.012 | 0.00904 |
| record maintenance | domain | 0.005 | 0.015 | +0.010 | 0.0106 |
| written communication skills | writing | 0.009 | 0.022 | +0.012 | 0.0113 |
| effective communication | social | 0.002 | 0.009 | +0.007 | 0.0117 |
| financial management | financial | 0.008 | 0.001 | -0.007 | 0.0117 |
| motor vehicle operation | domain | 0.001 | 0.008 | +0.007 | 0.0117 |
| budget management | financial | 0.022 | 0.012 | -0.011 | 0.0125 |
| language fluency | domain | 0.002 | 0.010 | +0.008 | 0.0129 |
| strong interpersonal skills | social | 0.002 | 0.009 | +0.008 | 0.0129 |
| schedule management | domain | 0.009 | 0.003 | -0.005 | 0.0156 |
| regulatory compliance | domain | 0.025 | 0.014 | -0.011 | 0.0161 |
| team leadership | people_management | 0.023 | 0.012 | -0.011 | 0.0161 |
| multi-tasking | character | 0.036 | 0.022 | -0.015 | 0.0183 |
| detail-oriented | character | 0.006 | 0.015 | +0.009 | 0.0192 |
| stakeholder management | social | 0.013 | 0.005 | -0.009 | 0.0192 |
| budget administration | financial | 0.008 | 0.002 | -0.006 | 0.0215 |
| field inspections | domain | 0.012 | 0.005 | -0.007 | 0.0225 |
| technical knowledge | domain | 0.009 | 0.002 | -0.007 | 0.0225 |

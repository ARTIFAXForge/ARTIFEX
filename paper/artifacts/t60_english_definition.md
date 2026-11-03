# T60 · 英文补定义臂：Qwen2.5-7B → Qwen3-8B 写明「品格类算技能」以后的软技能差距

> 由 `scripts/t60_english_definition.py` 生成，2026-11-03T16:08:16。按 `artifacts/t60_english_definition_plan.md` 执行，只分析这一次。A = Qwen2.5-7B-Instruct，B = Qwen3-8B；原提示词 = T55 的运行，补定义臂 = 英文提示 v1 多一句定义。三份合计四次都成功的岗位 2,483 份；两次机会都失败的：{"ss_qwen25_7b_r1": 0, "ss_qwen3_8b_r1": 2, "ss_qwen25_7b_def_r1": 1, "ss_qwen3_8b_def_r1": 2, "nyc_qwen25_7b_r1": 14, "nyc_qwen3_8b_r1": 12, "nyc_qwen25_7b_def_r1": 13, "nyc_qwen3_8b_def_r1": 14, "uj_qwen25_7b_r1": 19, "uj_qwen3_8b_r1": 2, "uj_qwen25_7b_def_r1": 37, "uj_qwen3_8b_def_r1": 4}。

## 判定

| 检验 | 结果 | 成立 |
|---|---|---|
| D1 软技能差距变小（主要；|Δ社交| + |Δ品格|，三份合计） | 0.146 → 0.047，变化 -0.100，单侧 95% 上界 -0.077（分层重抽 10,000 次） | 是 |
| D2 显著不同的技能变少（三份合计） | 补定义 231/368，原提示词 200/369；单侧 Fisher p = 0.993 | 否 |
| D3 操作检查：两个模型带品格类的比例都变高 | A 0.283 → 0.335，B 0.333 → 0.349 | 是 |

## 各数据集（只描述）

| 数据 | 岗位 | 原 Δ社交 | 原 Δ品格 | 原 Δ电脑 | 原 Δ软件 | 原 G | 补 Δ社交 | 补 Δ品格 | 补 Δ电脑 | 补 Δ软件 | 补 G | 显著 原 → 补 | Jaccard A / B |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| SkillSpan | 258 | +0.147 | +0.077 | -0.019 | +0.012 | 0.225 | +0.058 | +0.031 | -0.015 | +0.008 | 0.089 | 6/23 → 6/24 | 0.6018 / 0.4627 |
| NYC Jobs | 1274 | +0.064 | +0.039 | +0.035 | -0.009 | 0.104 | -0.003 | +0.009 | +0.039 | -0.002 | 0.013 | 125/218 → 162/230 | 0.6168 / 0.464 |
| USAJOBS | 951 | +0.127 | +0.055 | +0.026 | +0.001 | 0.182 | +0.075 | +0.015 | +0.011 | +0.001 | 0.089 | 69/128 → 63/114 | 0.5567 / 0.4055 |

### 补定义臂里显著的技能（SkillSpan）

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| team collaboration | social | 0.011 | 0.061 | +0.050 | 0.000977 |
| collaboration | social | 0.077 | 0.019 | -0.058 | 0.00149 |
| written communication | writing | 0.054 | 0.008 | -0.046 | 0.00183 |
| java | software | 0.085 | 0.031 | -0.054 | 0.00258 |
| kubernetes | software | 0.042 | 0.008 | -0.035 | 0.00391 |
| project management | project_management | 0.115 | 0.065 | -0.050 | 0.0106 |

### 补定义臂里显著的技能（NYC Jobs）

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| written communication | writing | 0.314 | 0.045 | -0.269 | 3.79e-89 |
| project management | project_management | 0.269 | 0.096 | -0.173 | 7.64e-55 |
| verbal communication | social | 0.134 | 0.022 | -0.112 | 2.68e-34 |
| oral communication | social | 0.089 | 0.002 | -0.087 | 1.11e-32 |
| reporting | domain | 0.055 | 0.002 | -0.053 | 1.2e-19 |
| communication | social | 0.098 | 0.021 | -0.077 | 5.72e-19 |
| interpersonal skills | social | 0.142 | 0.057 | -0.085 | 1.07e-18 |
| time management | character | 0.080 | 0.021 | -0.059 | 3.77e-18 |
| supervisory experience | people_management | 0.103 | 0.040 | -0.063 | 4.45e-17 |
| problem solving | cognitive | 0.112 | 0.036 | -0.076 | 1.66e-16 |
| customer service | customer_service | 0.066 | 0.017 | -0.049 | 8.74e-16 |
| data analysis | cognitive | 0.114 | 0.051 | -0.063 | 1e-13 |
| report writing | writing | 0.044 | 0.006 | -0.038 | 1.54e-12 |
| teamwork | social | 0.088 | 0.034 | -0.054 | 1.67e-12 |
| training | domain | 0.031 | 0.001 | -0.030 | 3.64e-12 |
| supervision | people_management | 0.033 | 0.002 | -0.031 | 1.96e-11 |
| detail orientation | domain | 0.028 | 0.000 | -0.028 | 2.91e-11 |
| leadership | people_management | 0.036 | 0.004 | -0.032 | 2.46e-10 |
| research | cognitive | 0.029 | 0.001 | -0.028 | 2.84e-10 |
| excellent communication skills | social | 0.008 | 0.040 | +0.033 | 1.28e-09 |
| administrative experience | domain | 0.031 | 0.004 | -0.027 | 2.84e-09 |
| contract management | domain | 0.028 | 0.005 | -0.022 | 3.73e-09 |
| confidentiality | domain | 0.046 | 0.013 | -0.033 | 4.24e-09 |
| driver's license | domain | 0.046 | 0.014 | -0.032 | 5.81e-09 |
| scheduling | domain | 0.022 | 0.000 | -0.022 | 7.45e-09 |
| data entry | computer | 0.040 | 0.012 | -0.027 | 1.05e-08 |
| collaboration | social | 0.046 | 0.012 | -0.035 | 1.18e-08 |
| organizational skills | character | 0.164 | 0.102 | -0.062 | 2.12e-08 |
| writing skills | writing | 0.048 | 0.016 | -0.032 | 2.72e-08 |
| valid driver's license | domain | 0.003 | 0.026 | +0.022 | 2.98e-08 |
| independent work | character | 0.046 | 0.016 | -0.029 | 3.24e-08 |
| writing | writing | 0.022 | 0.001 | -0.022 | 5.77e-08 |
| public speaking | domain | 0.033 | 0.008 | -0.025 | 6.68e-08 |
| excel proficiency | computer | 0.022 | 0.002 | -0.021 | 1.12e-07 |
| budget management | financial | 0.029 | 0.006 | -0.022 | 1.31e-07 |
| organization | domain | 0.022 | 0.002 | -0.020 | 2.16e-07 |
| multi-tasking | character | 0.047 | 0.016 | -0.031 | 2.78e-07 |
| community work experience | domain | 0.022 | 0.003 | -0.019 | 4.17e-07 |
| legal research | cognitive | 0.032 | 0.012 | -0.019 | 4.17e-07 |
| record keeping | domain | 0.030 | 0.006 | -0.024 | 7.84e-07 |
| liaison | domain | 0.016 | 0.000 | -0.016 | 9.54e-07 |
| fast-paced environment | domain | 0.034 | 0.013 | -0.021 | 1.4e-06 |
| bilingual | language | 0.020 | 0.005 | -0.015 | 1.91e-06 |
| travel | domain | 0.015 | 0.000 | -0.015 | 1.91e-06 |
| analytical skills | cognitive | 0.077 | 0.041 | -0.036 | 2.2e-06 |
| written communication skills | writing | 0.006 | 0.029 | +0.023 | 2.83e-06 |
| microsoft office | computer | 0.022 | 0.004 | -0.019 | 3.03e-06 |
| communication skills | social | 0.090 | 0.141 | +0.051 | 3.55e-06 |
| computer skills | computer | 0.057 | 0.031 | -0.026 | 8.22e-06 |
| problem-solving | cognitive | 0.035 | 0.011 | -0.024 | 9.26e-06 |
| motor vehicle driver license | domain | 0.003 | 0.020 | +0.017 | 1.05e-05 |
| conflict resolution | domain | 0.019 | 0.005 | -0.015 | 2.1e-05 |
| flexibility | character | 0.021 | 0.004 | -0.017 | 2.74e-05 |
| quality assurance | domain | 0.023 | 0.006 | -0.017 | 2.74e-05 |
| troubleshooting | cognitive | 0.012 | 0.000 | -0.012 | 3.05e-05 |
| excellent organizational skills | character | 0.002 | 0.018 | +0.015 | 3.59e-05 |
| autocad | software | 0.019 | 0.005 | -0.014 | 4.01e-05 |
| project management skills | project_management | 0.002 | 0.015 | +0.014 | 4.01e-05 |
| data management | domain | 0.034 | 0.014 | -0.020 | 4.23e-05 |
| technical assistance | domain | 0.022 | 0.005 | -0.016 | 4.92e-05 |
| excellent verbal skills | domain | 0.000 | 0.012 | +0.012 | 6.1e-05 |
| financial analysis | financial | 0.014 | 0.002 | -0.012 | 6.1e-05 |
| verbal communication skills | social | 0.006 | 0.026 | +0.020 | 6.88e-05 |
| project coordination | domain | 0.014 | 0.001 | -0.013 | 7.63e-05 |
| excellent interpersonal skills | social | 0.005 | 0.020 | +0.015 | 8.8e-05 |
| attention to detail | character | 0.120 | 0.089 | -0.031 | 9.31e-05 |
| adaptability | character | 0.022 | 0.005 | -0.017 | 0.000113 |
| client service | customer_service | 0.012 | 0.001 | -0.011 | 0.000122 |
| keyboard familiarity | domain | 0.000 | 0.011 | +0.011 | 0.000122 |
| program development | domain | 0.014 | 0.002 | -0.012 | 0.000145 |
| strong interpersonal skills | social | 0.002 | 0.015 | +0.012 | 0.000145 |
| analytical and problem-solving skills | cognitive | 0.001 | 0.011 | +0.010 | 0.000244 |
| written and verbal communication skills | writing | 0.000 | 0.010 | +0.010 | 0.000244 |
| strong computer skills | computer | 0.003 | 0.015 | +0.012 | 0.000275 |
| regulatory compliance | domain | 0.022 | 0.007 | -0.015 | 0.000311 |
| change order management | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| driving | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| excellent written and verbal communication skills | writing | 0.000 | 0.009 | +0.009 | 0.000488 |
| field work | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| quantitative analysis | cognitive | 0.014 | 0.005 | -0.009 | 0.000488 |
| strong communication skills | social | 0.003 | 0.016 | +0.013 | 0.000488 |
| strong organizational skills | character | 0.009 | 0.025 | +0.016 | 0.000508 |
| excellent written skills | writing | 0.001 | 0.012 | +0.011 | 0.000519 |
| inventory management | domain | 0.015 | 0.004 | -0.011 | 0.000519 |
| judgment | domain | 0.012 | 0.001 | -0.011 | 0.000519 |
| risk management | domain | 0.015 | 0.004 | -0.011 | 0.000519 |
| database management | domain | 0.026 | 0.011 | -0.015 | 0.000878 |
| clerical experience | domain | 0.012 | 0.002 | -0.010 | 0.000977 |
| compliance | domain | 0.012 | 0.002 | -0.010 | 0.000977 |
| public health | domain | 0.011 | 0.001 | -0.010 | 0.000977 |
| assess applicability and appropriateness of field investigation protocols | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| bar admission | domain | 0.009 | 0.000 | -0.009 | 0.000977 |
| critical thinking skills | cognitive | 0.000 | 0.009 | +0.009 | 0.000977 |
| effective time management practices | character | 0.000 | 0.009 | +0.009 | 0.000977 |
| exceptional organizational skills | character | 0.001 | 0.009 | +0.009 | 0.000977 |
| experience in writing and reviewing contract specifications | writing | 0.000 | 0.009 | +0.009 | 0.000977 |
| knowledge of engineering design and construction industry standards | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| multi-trade project management | project_management | 0.004 | 0.012 | +0.009 | 0.000977 |
| permitting | domain | 0.009 | 0.000 | -0.009 | 0.000977 |
| proficient oral and written communication skills | writing | 0.000 | 0.009 | +0.009 | 0.000977 |
| review, interpret and approve complex contract documents | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| testifying in court | domain | 0.010 | 0.002 | -0.009 | 0.000977 |
| understand process to prepare communication management plan | social | 0.000 | 0.009 | +0.009 | 0.000977 |
| working knowledge of current safety and design standards | domain | 0.000 | 0.009 | +0.009 | 0.000977 |
| excel | computer | 0.015 | 0.004 | -0.011 | 0.00131 |
| team leadership | people_management | 0.022 | 0.009 | -0.013 | 0.00151 |
| problem-solving skills | cognitive | 0.012 | 0.028 | +0.015 | 0.00166 |
| public sector experience | domain | 0.012 | 0.003 | -0.009 | 0.00183 |
| accounting | financial | 0.008 | 0.000 | -0.008 | 0.00195 |
| assess consultant/contractor performance | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| change management | domain | 0.010 | 0.002 | -0.008 | 0.00195 |
| civil engineering | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| conduct investigations | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| determine adequacy and completeness of field investigation plans | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| engineering reports understanding | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| excellent computer skills | computer | 0.002 | 0.009 | +0.008 | 0.00195 |
| field investigation | domain | 0.009 | 0.001 | -0.008 | 0.00195 |
| project management experience | project_management | 0.000 | 0.008 | +0.008 | 0.00195 |
| strong ability to work on a broad multidisciplinary base | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| understand necessary project resources | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| understand schedule implications of change orders | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| wastewater treatment systems | domain | 0.009 | 0.002 | -0.008 | 0.00195 |
| wastewater treatment systems knowledge | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| work under pressure | domain | 0.002 | 0.009 | +0.008 | 0.00195 |
| ability to work independently | character | 0.004 | 0.015 | +0.011 | 0.00258 |
| bachelor's degree | domain | 0.014 | 0.003 | -0.011 | 0.00258 |
| supervisory skills | people_management | 0.024 | 0.012 | -0.012 | 0.0026 |
| change order preparation | domain | 0.009 | 0.001 | -0.009 | 0.00342 |
| coordination | domain | 0.009 | 0.001 | -0.009 | 0.00342 |
| initiative | character | 0.008 | 0.001 | -0.007 | 0.00391 |
| litigation experience | domain | 0.012 | 0.005 | -0.007 | 0.00391 |
| multitasking | character | 0.026 | 0.012 | -0.014 | 0.00393 |
| construction management | domain | 0.015 | 0.005 | -0.009 | 0.00418 |
| high school diploma | domain | 0.012 | 0.002 | -0.009 | 0.00418 |
| legal knowledge | domain | 0.011 | 0.002 | -0.009 | 0.00418 |
| microsoft office suite proficiency | computer | 0.003 | 0.012 | +0.009 | 0.00418 |
| stakeholder management | social | 0.012 | 0.003 | -0.009 | 0.00418 |
| microsoft excel proficiency | computer | 0.005 | 0.015 | +0.010 | 0.00443 |
| written and verbal communication | writing | 0.007 | 0.019 | +0.012 | 0.007 |
| confidential information handling | domain | 0.011 | 0.002 | -0.009 | 0.00739 |
| prioritization | domain | 0.010 | 0.002 | -0.009 | 0.00739 |
| client services | customer_service | 0.015 | 0.009 | -0.006 | 0.00781 |
| team player | social | 0.012 | 0.006 | -0.006 | 0.00781 |
| technical writing | writing | 0.008 | 0.002 | -0.006 | 0.00781 |
| issue resolution | domain | 0.008 | 0.001 | -0.007 | 0.0117 |
| negotiation | social | 0.008 | 0.001 | -0.007 | 0.0117 |
| quality control | domain | 0.011 | 0.004 | -0.007 | 0.0117 |
| construction project management | project_management | 0.015 | 0.005 | -0.009 | 0.0118 |
| excellent writing skills | writing | 0.002 | 0.011 | +0.009 | 0.0127 |
| self-motivation | domain | 0.015 | 0.007 | -0.009 | 0.0127 |
| typing speed | computer | 0.011 | 0.003 | -0.008 | 0.0129 |
| detail-oriented | character | 0.009 | 0.018 | +0.009 | 0.0169 |
| data visualization | domain | 0.027 | 0.017 | -0.010 | 0.0192 |
| analytic skills | domain | 0.009 | 0.002 | -0.006 | 0.0215 |
| customer service skills | customer_service | 0.004 | 0.010 | +0.006 | 0.0215 |
| document review | domain | 0.009 | 0.003 | -0.006 | 0.0215 |
| excellent communication | social | 0.015 | 0.005 | -0.009 | 0.0227 |
| critical thinking | cognitive | 0.022 | 0.014 | -0.009 | 0.0266 |
| relationship building | social | 0.016 | 0.007 | -0.009 | 0.029 |
| dispute resolution | domain | 0.009 | 0.004 | -0.005 | 0.0313 |
| schedule management | domain | 0.009 | 0.004 | -0.005 | 0.0313 |
| oral communication skills | social | 0.004 | 0.011 | +0.007 | 0.0352 |

### 补定义臂里显著的技能（USAJOBS）

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| u.s. citizenship | domain | 0.369 | 0.050 | -0.319 | 6.55e-76 |
| us citizenship | domain | 0.096 | 0.007 | -0.089 | 1.02e-22 |
| selective service registration | domain | 0.176 | 0.047 | -0.129 | 8.76e-21 |
| travel | domain | 0.043 | 0.002 | -0.041 | 3.82e-11 |
| supervisory experience | people_management | 0.034 | 0.001 | -0.033 | 4.66e-10 |
| project management | project_management | 0.068 | 0.029 | -0.039 | 5.73e-08 |
| drug testing | domain | 0.027 | 0.074 | +0.047 | 3.59e-07 |
| training | domain | 0.030 | 0.003 | -0.027 | 8.68e-07 |
| driver's license | domain | 0.048 | 0.014 | -0.034 | 1.07e-06 |
| e-verify | domain | 0.021 | 0.000 | -0.021 | 1.91e-06 |
| time-in-grade requirement | domain | 0.022 | 0.001 | -0.021 | 1.91e-06 |
| secret security clearance | domain | 0.026 | 0.003 | -0.023 | 2.98e-06 |
| direct deposit | domain | 0.029 | 0.003 | -0.026 | 4.65e-06 |
| travel requirements | domain | 0.003 | 0.029 | +0.026 | 4.65e-06 |
| basic written and spoken english proficiency | language | 0.018 | 0.000 | -0.018 | 1.53e-05 |
| customer service skills | customer_service | 0.000 | 0.018 | +0.018 | 1.53e-05 |
| liaison | domain | 0.018 | 0.000 | -0.018 | 1.53e-05 |
| specialized experience | domain | 0.064 | 0.026 | -0.037 | 3.38e-05 |
| communication skills | social | 0.010 | 0.036 | +0.026 | 4.13e-05 |
| reporting | domain | 0.023 | 0.003 | -0.020 | 6.6e-05 |
| background check | domain | 0.018 | 0.001 | -0.017 | 0.000145 |
| team collaboration | social | 0.001 | 0.018 | +0.017 | 0.000145 |
| valid driver's license | domain | 0.007 | 0.028 | +0.021 | 0.00018 |
| scheduling | domain | 0.014 | 0.000 | -0.014 | 0.000244 |
| communication | social | 0.098 | 0.056 | -0.042 | 0.000258 |
| education | domain | 0.017 | 0.001 | -0.016 | 0.000275 |
| random drug testing | domain | 0.017 | 0.001 | -0.016 | 0.000275 |
| current, full, active, and unrestricted registration as a graduate professional nurse | domain | 0.013 | 0.000 | -0.013 | 0.000488 |
| nursing education | domain | 0.004 | 0.022 | +0.018 | 0.000488 |
| time management | character | 0.020 | 0.004 | -0.016 | 0.000729 |
| background investigation | domain | 0.150 | 0.103 | -0.047 | 0.000831 |
| drug screening | domain | 0.021 | 0.007 | -0.014 | 0.000977 |
| graduate of an approved school of professional nursing | domain | 0.015 | 0.001 | -0.014 | 0.000977 |
| compliance with regulations | domain | 0.000 | 0.011 | +0.011 | 0.000977 |
| coronavirus disease 2019 vaccination | domain | 0.000 | 0.011 | +0.011 | 0.000977 |
| direct patient care | customer_service | 0.000 | 0.011 | +0.011 | 0.000977 |
| leadership | people_management | 0.052 | 0.029 | -0.023 | 0.00164 |
| seasonal influenza vaccination | domain | 0.042 | 0.071 | +0.029 | 0.00176 |
| report preparation | domain | 0.006 | 0.022 | +0.016 | 0.0026 |
| background/security investigation | domain | 0.049 | 0.024 | -0.025 | 0.00316 |
| residency requirement | domain | 0.014 | 0.004 | -0.009 | 0.00391 |
| training coordination | domain | 0.001 | 0.010 | +0.009 | 0.00391 |
| documentation | writing | 0.028 | 0.011 | -0.017 | 0.00522 |
| covid-19 vaccination | domain | 0.011 | 0.001 | -0.010 | 0.00635 |
| e-verify eligibility | domain | 0.013 | 0.002 | -0.010 | 0.00635 |
| lifting | domain | 0.011 | 0.001 | -0.010 | 0.00635 |
| problem-solving | cognitive | 0.003 | 0.014 | +0.010 | 0.00635 |
| interdisciplinary collaboration | social | 0.009 | 0.024 | +0.015 | 0.00661 |
| coronavirus vaccination | domain | 0.002 | 0.014 | +0.011 | 0.00739 |
| onboarding process | domain | 0.014 | 0.002 | -0.011 | 0.00739 |
| top secret security clearance | domain | 0.010 | 0.001 | -0.009 | 0.0117 |
| troubleshooting | cognitive | 0.015 | 0.003 | -0.011 | 0.0127 |
| shift work | domain | 0.016 | 0.005 | -0.010 | 0.0129 |
| valid state driver's license | domain | 0.020 | 0.009 | -0.010 | 0.0129 |
| physical agility | domain | 0.010 | 0.003 | -0.007 | 0.0156 |
| budget management | financial | 0.023 | 0.010 | -0.013 | 0.0169 |
| effective communication | social | 0.009 | 0.021 | +0.011 | 0.0192 |
| security clearance | domain | 0.086 | 0.064 | -0.023 | 0.0198 |
| supervision | people_management | 0.016 | 0.005 | -0.010 | 0.0213 |
| financial reporting | financial | 0.002 | 0.010 | +0.008 | 0.0215 |
| infection control | domain | 0.015 | 0.006 | -0.008 | 0.0215 |
| oral communication | social | 0.030 | 0.021 | -0.009 | 0.0225 |
| proficient in written and spoken english | language | 0.006 | 0.019 | +0.013 | 0.0227 |

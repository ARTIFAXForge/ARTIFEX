# T47 · Qwen3.5-9B 探索组（T61，只描述）：NYC Jobs（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-11-04T07:31:55。按 `artifacts/t61_qwen35_exploratory_plan.md` 执行，只分析这一次。A = `nyc_qwen3_8b_r1`（Qwen3-8B），B = `nyc_qwen35_9b_r1`（Qwen3.5-9B）；两边都成功的岗位 1303 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 270 个技能里，152 个抽取率显著不同（BH 5%）。
- **Q1 换代对重跑**：换代 152/270，同一模型重跑（`nyc_qwen35_9b_r2`）0/240；单侧 Fisher p = 3.3e-55；成立：是。
- **E-H8c（类别层只有软技能类别明显移动）**：否。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| writing | 0.399 | 0.645 | +0.246 | 2.48e-74 | 是 |
| financial | 0.100 | 0.217 | +0.117 | 1.89e-41 | 是 |
| people_management | 0.266 | 0.394 | +0.127 | 4.8e-34 | 是 |
| cognitive | 0.466 | 0.600 | +0.134 | 6.62e-28 | 是 |
| computer | 0.424 | 0.506 | +0.082 | 8.61e-24 | 是 |
| software | 0.091 | 0.138 | +0.048 | 1.65e-15 | 是 |
| character | 0.462 | 0.556 | +0.094 | 3.72e-15 | 是 |
| domain | 0.963 | 1.000 | +0.037 | 7.11e-15 | 是 |
| customer_service | 0.125 | 0.186 | +0.061 | 9.68e-14 | 是 |
| social | 0.723 | 0.797 | +0.074 | 3.74e-12 | 是 |
| language | 0.046 | 0.068 | +0.021 | 1.94e-06 | 是 |
| project_management | 0.198 | 0.196 | -0.002 | 0.868 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| written communication | writing | 0.102 | 0.259 | +0.157 | 1.67e-33 |
| oral communication | social | 0.005 | 0.080 | +0.074 | 4.06e-27 |
| verbal communication | social | 0.053 | 0.164 | +0.111 | 8.38e-26 |
| written communication skills | writing | 0.021 | 0.118 | +0.097 | 1.35e-25 |
| verbal communication skills | social | 0.015 | 0.083 | +0.068 | 1.46e-19 |
| analytical skills | cognitive | 0.053 | 0.121 | +0.068 | 2.69e-18 |
| communication skills | social | 0.221 | 0.114 | -0.107 | 4.69e-17 |
| microsoft excel proficiency | computer | 0.015 | 0.068 | +0.052 | 1.5e-16 |
| microsoft word proficiency | computer | 0.010 | 0.049 | +0.039 | 8.55e-14 |
| interpersonal skills | social | 0.081 | 0.136 | +0.055 | 3.18e-10 |
| organizational skills | character | 0.145 | 0.210 | +0.065 | 3.22e-10 |
| microsoft powerpoint proficiency | computer | 0.002 | 0.024 | +0.022 | 3.73e-09 |
| valid driver's license | domain | 0.025 | 0.003 | -0.021 | 7.45e-09 |
| research skills | cognitive | 0.011 | 0.042 | +0.032 | 1.31e-08 |
| working independently | character | 0.000 | 0.021 | +0.021 | 1.49e-08 |
| excel proficiency | computer | 0.004 | 0.029 | +0.025 | 3.61e-08 |
| attention to detail | character | 0.107 | 0.157 | +0.050 | 4.1e-08 |
| deadline management | character | 0.008 | 0.035 | +0.028 | 2.1e-07 |
| oral communication skills | social | 0.013 | 0.041 | +0.028 | 2.37e-07 |
| independent work | character | 0.032 | 0.068 | +0.035 | 9.2e-07 |
| microsoft outlook proficiency | computer | 0.001 | 0.017 | +0.016 | 9.54e-07 |
| organization | domain | 0.002 | 0.018 | +0.016 | 9.54e-07 |
| driver's license | domain | 0.019 | 0.002 | -0.017 | 2.98e-06 |
| prioritization | domain | 0.003 | 0.020 | +0.017 | 2.98e-06 |
| preparing reports | domain | 0.000 | 0.015 | +0.015 | 3.81e-06 |
| presentation skills | social | 0.010 | 0.033 | +0.023 | 5.3e-06 |
| fast-paced environment | domain | 0.017 | 0.001 | -0.016 | 5.72e-06 |
| microsoft powerpoint | computer | 0.005 | 0.026 | +0.021 | 7.43e-06 |
| quality management | domain | 0.000 | 0.014 | +0.014 | 7.63e-06 |
| managing construction projects | domain | 0.000 | 0.013 | +0.013 | 1.53e-05 |
| microsoft access proficiency | domain | 0.001 | 0.014 | +0.013 | 1.53e-05 |
| microsoft word | computer | 0.015 | 0.041 | +0.025 | 1.92e-05 |
| multitasking | character | 0.017 | 0.041 | +0.025 | 2.09e-05 |
| preparing change orders | domain | 0.000 | 0.012 | +0.012 | 3.05e-05 |
| schedule management | domain | 0.003 | 0.015 | +0.012 | 3.05e-05 |
| team supervision | people_management | 0.006 | 0.025 | +0.018 | 3.86e-05 |
| communication | social | 0.028 | 0.009 | -0.019 | 4.13e-05 |
| stakeholder communication | social | 0.008 | 0.024 | +0.016 | 4.92e-05 |
| addressing construction issues | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| addressing design issues | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| analytic skills | domain | 0.002 | 0.013 | +0.011 | 6.1e-05 |
| coordinating construction projects | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| independent data analysis | cognitive | 0.001 | 0.012 | +0.011 | 6.1e-05 |
| maintaining project history files | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| managing construction managers | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| planning construction projects | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| preparing project correspondence | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| reviewing projects | domain | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| staff supervision | people_management | 0.009 | 0.030 | +0.021 | 6.57e-05 |
| supervisory experience | people_management | 0.044 | 0.023 | -0.021 | 9.02e-05 |
| risk mitigation | domain | 0.004 | 0.018 | +0.014 | 0.000121 |
| excellent interpersonal skills | social | 0.012 | 0.002 | -0.011 | 0.000122 |
| following completion schedules | domain | 0.000 | 0.011 | +0.011 | 0.000122 |
| keeping costs within budget | financial | 0.000 | 0.011 | +0.011 | 0.000122 |
| working under pressure | domain | 0.001 | 0.011 | +0.011 | 0.000122 |
| self-motivation | domain | 0.009 | 0.022 | +0.013 | 0.000221 |
| coordinating project schedules | domain | 0.000 | 0.010 | +0.010 | 0.000244 |
| powerpoint proficiency | computer | 0.000 | 0.010 | +0.010 | 0.000244 |
| r programming | software | 0.000 | 0.010 | +0.010 | 0.000244 |
| time management | character | 0.036 | 0.060 | +0.024 | 0.000244 |
| reporting | domain | 0.002 | 0.013 | +0.011 | 0.000275 |
| motor vehicle driver license | domain | 0.017 | 0.003 | -0.014 | 0.000277 |
| data entry | computer | 0.016 | 0.034 | +0.018 | 0.000294 |
| strategic planning | domain | 0.010 | 0.027 | +0.017 | 0.000313 |
| quantitative analysis | cognitive | 0.005 | 0.018 | +0.012 | 0.000402 |
| assess consultant/contractor performance | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| change order management | domain | 0.000 | 0.009 | +0.009 | 0.000488 |
| detailed understanding of permitting | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| effective time management practices | character | 0.009 | 0.000 | -0.009 | 0.000488 |
| experience in writing and reviewing contract specifications | writing | 0.009 | 0.000 | -0.009 | 0.000488 |
| language fluency | domain | 0.010 | 0.001 | -0.009 | 0.000488 |
| proficient oral and written communication skills | writing | 0.009 | 0.000 | -0.009 | 0.000488 |
| software proficiency | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| understand schedule implications of change orders | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| attention to details | domain | 0.003 | 0.016 | +0.013 | 0.000488 |
| excellent communication skills | social | 0.025 | 0.009 | -0.016 | 0.000508 |
| field investigations | domain | 0.004 | 0.015 | +0.011 | 0.000729 |
| relationship building | social | 0.012 | 0.029 | +0.017 | 0.000941 |
| assess applicability and appropriateness of field investigation protocols | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| determine adequacy and completeness of field investigation plans | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| directing construction projects | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| email communication | social | 0.000 | 0.008 | +0.008 | 0.000977 |
| engineering reports understanding | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| environmental health and safety compliance | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| fast-paced environment work | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| knowledge of engineering design and construction industry standards | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| liaising with contractors | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| liaison role | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| managing multiple projects | domain | 0.001 | 0.009 | +0.008 | 0.000977 |
| multidisciplinary collaboration | social | 0.000 | 0.008 | +0.008 | 0.000977 |
| outlook proficiency | computer | 0.000 | 0.008 | +0.008 | 0.000977 |
| review, interpret and approve complex contract documents | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| understand necessary project resources | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| understand process to prepare communication management plan | social | 0.008 | 0.000 | -0.008 | 0.000977 |
| working knowledge of current safety and design standards | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| microsoft excel | computer | 0.024 | 0.045 | +0.021 | 0.00129 |
| conflict resolution | domain | 0.005 | 0.016 | +0.011 | 0.00131 |
| program development | domain | 0.002 | 0.013 | +0.011 | 0.00131 |
| supervisory skills | people_management | 0.013 | 0.002 | -0.011 | 0.00131 |
| written and verbal communication | writing | 0.021 | 0.007 | -0.014 | 0.00143 |
| keyboard familiarity | domain | 0.002 | 0.011 | +0.009 | 0.00183 |
| technical documentation | writing | 0.001 | 0.010 | +0.009 | 0.00183 |
| communications skills | social | 0.000 | 0.008 | +0.008 | 0.00195 |
| conducting field visits | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| cost estimation | financial | 0.002 | 0.009 | +0.008 | 0.00195 |
| engineering reports reading | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| financial analysis | financial | 0.003 | 0.011 | +0.008 | 0.00195 |
| managing capital design projects | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| project prioritization | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| project scoping | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| strong technical skills | domain | 0.008 | 0.001 | -0.008 | 0.00195 |
| travel ability | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| excellent written communication | writing | 0.009 | 0.001 | -0.008 | 0.00342 |
| meeting facilitation | domain | 0.002 | 0.010 | +0.008 | 0.00342 |
| ms word proficiency | computer | 0.001 | 0.008 | +0.007 | 0.00391 |
| sound judgment | domain | 0.002 | 0.009 | +0.007 | 0.00391 |
| interpersonal communication skills | social | 0.005 | 0.015 | +0.011 | 0.00434 |
| meeting deadlines | character | 0.003 | 0.013 | +0.010 | 0.00443 |
| writing skills | writing | 0.026 | 0.042 | +0.016 | 0.0046 |
| budget administration | financial | 0.002 | 0.009 | +0.008 | 0.00635 |
| fiscal management | domain | 0.001 | 0.008 | +0.008 | 0.00635 |
| priority management | domain | 0.001 | 0.008 | +0.008 | 0.00635 |
| strong interpersonal skills | social | 0.009 | 0.002 | -0.008 | 0.00635 |
| word proficiency | domain | 0.001 | 0.008 | +0.008 | 0.00635 |
| microsoft outlook | computer | 0.005 | 0.016 | +0.011 | 0.00661 |
| project planning | domain | 0.002 | 0.010 | +0.008 | 0.00739 |
| python programming | software | 0.002 | 0.010 | +0.008 | 0.00739 |
| multi-trade project management | project_management | 0.013 | 0.004 | -0.009 | 0.00754 |
| data collection and analysis | cognitive | 0.002 | 0.008 | +0.006 | 0.00781 |
| quantitative skills | cognitive | 0.003 | 0.009 | +0.006 | 0.00781 |
| troubleshooting | cognitive | 0.002 | 0.008 | +0.006 | 0.00781 |
| data analysis | cognitive | 0.081 | 0.061 | -0.020 | 0.00878 |
| bilingual ability | language | 0.002 | 0.009 | +0.007 | 0.0117 |
| computer proficiency | computer | 0.008 | 0.002 | -0.007 | 0.0117 |
| procurement | domain | 0.001 | 0.008 | +0.007 | 0.0117 |
| project scheduling | domain | 0.001 | 0.008 | +0.007 | 0.0117 |
| urban planning | domain | 0.002 | 0.008 | +0.007 | 0.0117 |
| meeting coordination | domain | 0.005 | 0.014 | +0.009 | 0.0118 |
| collaboration | social | 0.021 | 0.037 | +0.015 | 0.0119 |
| detail orientation | domain | 0.002 | 0.010 | +0.008 | 0.0129 |
| typing speed | computer | 0.002 | 0.010 | +0.008 | 0.0129 |
| stakeholder coordination | social | 0.009 | 0.019 | +0.010 | 0.0146 |
| crisis intervention | domain | 0.002 | 0.008 | +0.005 | 0.0156 |
| facilitation skills | domain | 0.002 | 0.008 | +0.005 | 0.0156 |
| report writing | writing | 0.011 | 0.023 | +0.011 | 0.0167 |
| legal writing | writing | 0.002 | 0.010 | +0.008 | 0.0213 |
| interagency communication | social | 0.002 | 0.008 | +0.006 | 0.0215 |
| interpersonal and communication skills | social | 0.008 | 0.002 | -0.006 | 0.0215 |
| power bi | software | 0.004 | 0.010 | +0.006 | 0.0215 |
| maintaining confidentiality | domain | 0.002 | 0.008 | +0.007 | 0.0225 |
| managing multiple priorities | domain | 0.002 | 0.008 | +0.007 | 0.0225 |
| project management skills | project_management | 0.012 | 0.004 | -0.008 | 0.0266 |

# T47 · 英文复现：NYC Jobs（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-31T02:51:17。按 `artifacts/t43_generality_plan.md` 执行，只分析这一次。A = `nyc_glm47_r1`（GLM-4.7-Flash），B = `nyc_glm53_r1`（GLM-5.3-Flash）；两边都成功的岗位 1315 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 461 个技能里，290 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：是。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| cognitive | 0.545 | 0.653 | +0.108 | 9.21e-22 | 是 |
| people_management | 0.347 | 0.438 | +0.090 | 8.16e-15 | 是 |
| character | 0.551 | 0.631 | +0.081 | 4.43e-12 | 是 |
| social | 0.754 | 0.807 | +0.052 | 3.63e-06 | 是 |
| customer_service | 0.161 | 0.195 | +0.035 | 9.1e-06 | 是 |
| financial | 0.189 | 0.220 | +0.030 | 0.000227 | 是 |
| project_management | 0.190 | 0.218 | +0.028 | 0.00119 | 是 |
| writing | 0.651 | 0.686 | +0.035 | 0.00183 | 是 |
| domain | 0.992 | 0.999 | +0.006 | 0.0386 | 否 |
| software | 0.149 | 0.151 | +0.002 | 0.824 | 否 |
| computer | 0.503 | 0.501 | -0.002 | 0.899 | 否 |
| language | 0.074 | 0.074 | +0.000 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| written communication | writing | 0.354 | 0.161 | -0.193 | 1.42e-37 |
| written and verbal communication | writing | 0.003 | 0.081 | +0.078 | 1.97e-31 |
| verbal and written communication | writing | 0.001 | 0.078 | +0.078 | 1.04e-29 |
| problem solving | cognitive | 0.056 | 0.173 | +0.117 | 3.31e-28 |
| attention to detail | character | 0.148 | 0.251 | +0.103 | 7.3e-28 |
| verbal communication | social | 0.216 | 0.095 | -0.121 | 4.55e-27 |
| written communication skills | writing | 0.058 | 0.000 | -0.058 | 2.65e-23 |
| oral communication | social | 0.118 | 0.038 | -0.080 | 4.44e-20 |
| baccalaureate degree | domain | 0.046 | 0.000 | -0.046 | 1.73e-18 |
| oral and written communication | writing | 0.005 | 0.054 | +0.049 | 1.59e-17 |
| problem-solving skills | cognitive | 0.047 | 0.002 | -0.046 | 2.26e-16 |
| fast-paced environment | domain | 0.043 | 0.004 | -0.039 | 8.88e-16 |
| deadline management | character | 0.063 | 0.011 | -0.052 | 9.43e-16 |
| motor vehicle driver license | domain | 0.037 | 0.000 | -0.037 | 3.55e-15 |
| verbal communication skills | social | 0.037 | 0.000 | -0.037 | 3.55e-15 |
| staff supervision | people_management | 0.040 | 0.107 | +0.067 | 6.3e-14 |
| report writing | writing | 0.019 | 0.068 | +0.049 | 7.71e-14 |
| excel | computer | 0.112 | 0.053 | -0.059 | 7.97e-14 |
| written and oral communication | writing | 0.002 | 0.032 | +0.030 | 1.82e-12 |
| public health | domain | 0.030 | 0.002 | -0.029 | 7.28e-12 |
| data collection | domain | 0.036 | 0.003 | -0.034 | 8.36e-12 |
| word | domain | 0.049 | 0.014 | -0.035 | 1.04e-11 |
| independent judgment | character | 0.016 | 0.059 | +0.043 | 1.35e-11 |
| multi-tasking | character | 0.048 | 0.014 | -0.034 | 1.97e-11 |
| community centered activities | domain | 0.027 | 0.000 | -0.027 | 5.82e-11 |
| communication | social | 0.030 | 0.077 | +0.047 | 1.66e-10 |
| customer service | customer_service | 0.053 | 0.092 | +0.039 | 2.24e-10 |
| organizational skills | character | 0.245 | 0.190 | -0.055 | 3.18e-10 |
| oral communication skills | social | 0.023 | 0.000 | -0.023 | 1.86e-09 |
| independent work | character | 0.094 | 0.045 | -0.049 | 2.44e-09 |
| community work | domain | 0.030 | 0.004 | -0.027 | 2.84e-09 |
| stakeholder coordination | social | 0.013 | 0.045 | +0.032 | 3.26e-09 |
| outlook | computer | 0.036 | 0.010 | -0.026 | 1.95e-08 |
| process improvement | domain | 0.014 | 0.046 | +0.031 | 2.72e-08 |
| administrative experience | domain | 0.027 | 0.003 | -0.024 | 3.67e-08 |
| supervisory experience | people_management | 0.066 | 0.030 | -0.036 | 3.75e-08 |
| driver's license | domain | 0.024 | 0.002 | -0.022 | 1.31e-07 |
| codes and standards | domain | 0.018 | 0.001 | -0.018 | 2.38e-07 |
| independent and teamwork | social | 0.000 | 0.018 | +0.018 | 2.38e-07 |
| record maintenance | domain | 0.017 | 0.000 | -0.017 | 4.77e-07 |
| interpersonal skills | social | 0.195 | 0.154 | -0.041 | 5.44e-07 |
| record keeping and reporting | domain | 0.000 | 0.016 | +0.016 | 9.54e-07 |
| stakeholder liaison | social | 0.001 | 0.017 | +0.016 | 9.54e-07 |
| team collaboration | social | 0.027 | 0.004 | -0.023 | 1.38e-06 |
| detail orientation | domain | 0.021 | 0.002 | -0.019 | 1.62e-06 |
| working under pressure | domain | 0.006 | 0.025 | +0.019 | 1.62e-06 |
| collaborative teamwork | social | 0.015 | 0.000 | -0.015 | 1.91e-06 |
| contract documents | domain | 0.015 | 0.000 | -0.015 | 1.91e-06 |
| organization and attention to detail | character | 0.001 | 0.016 | +0.015 | 1.91e-06 |
| supervisory capacity | people_management | 0.016 | 0.001 | -0.015 | 1.91e-06 |
| teamwork and collaboration | social | 0.001 | 0.016 | +0.015 | 1.91e-06 |
| leadership | people_management | 0.025 | 0.052 | +0.027 | 2.06e-06 |
| environmental health and safety | domain | 0.002 | 0.016 | +0.014 | 3.81e-06 |
| permitting | domain | 0.014 | 0.000 | -0.014 | 3.81e-06 |
| computer skills | computer | 0.076 | 0.054 | -0.022 | 4.87e-06 |
| new york state bar admission | domain | 0.018 | 0.002 | -0.016 | 5.72e-06 |
| change orders | domain | 0.014 | 0.000 | -0.014 | 7.63e-06 |
| customer service skills | customer_service | 0.014 | 0.001 | -0.014 | 7.63e-06 |
| keyboard familiarity | domain | 0.014 | 0.000 | -0.014 | 7.63e-06 |
| new york state driver license | domain | 0.014 | 0.000 | -0.014 | 7.63e-06 |
| training delivery | domain | 0.000 | 0.014 | +0.014 | 7.63e-06 |
| meeting deadlines | character | 0.008 | 0.030 | +0.023 | 9.25e-06 |
| discretion | domain | 0.016 | 0.001 | -0.015 | 1.1e-05 |
| powerpoint | computer | 0.052 | 0.027 | -0.025 | 1.31e-05 |
| civil engineering work | domain | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| collaboration and teamwork | social | 0.000 | 0.013 | +0.013 | 1.53e-05 |
| confidentiality and discretion | domain | 0.000 | 0.013 | +0.013 | 1.53e-05 |
| microsoft office applications | computer | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| planning | domain | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| technical report writing | writing | 0.001 | 0.014 | +0.013 | 1.53e-05 |
| working relationships | domain | 0.015 | 0.002 | -0.013 | 1.53e-05 |
| written and verbal communication skills | writing | 0.013 | 0.000 | -0.013 | 1.53e-05 |
| cost estimating | financial | 0.002 | 0.017 | +0.014 | 2.1e-05 |
| associate degree | domain | 0.012 | 0.000 | -0.012 | 3.05e-05 |
| data analysis and reporting | cognitive | 0.001 | 0.013 | +0.012 | 3.05e-05 |
| economic opportunity programming | domain | 0.012 | 0.000 | -0.012 | 3.05e-05 |
| liaison coordination | domain | 0.000 | 0.012 | +0.012 | 3.05e-05 |
| technical reports | domain | 0.012 | 0.000 | -0.012 | 3.05e-05 |
| field visits | domain | 0.021 | 0.006 | -0.015 | 3.59e-05 |
| records management | domain | 0.005 | 0.020 | +0.015 | 3.59e-05 |
| managing multiple priorities | domain | 0.002 | 0.015 | +0.014 | 4.01e-05 |
| staff development | domain | 0.021 | 0.005 | -0.016 | 4.92e-05 |
| relationship building | social | 0.025 | 0.050 | +0.025 | 5.08e-05 |
| employment placement | domain | 0.012 | 0.001 | -0.011 | 6.1e-05 |
| flexibility and adaptability | character | 0.000 | 0.011 | +0.011 | 6.1e-05 |
| new york state driver's license | domain | 0.011 | 0.000 | -0.011 | 6.1e-05 |
| public service | domain | 0.011 | 0.000 | -0.011 | 6.1e-05 |
| reports | domain | 0.011 | 0.000 | -0.011 | 6.1e-05 |
| skills assessment | domain | 0.012 | 0.001 | -0.011 | 6.1e-05 |
| team environment | domain | 0.011 | 0.000 | -0.011 | 6.1e-05 |
| weekend work | domain | 0.011 | 0.000 | -0.011 | 6.1e-05 |
| professional engineer license | domain | 0.016 | 0.002 | -0.014 | 6.6e-05 |
| problem-solving | cognitive | 0.024 | 0.006 | -0.018 | 6.96e-05 |
| managerial experience | domain | 0.015 | 0.002 | -0.014 | 0.000121 |
| architecture | domain | 0.011 | 0.001 | -0.011 | 0.000122 |
| client interviewing | customer_service | 0.000 | 0.011 | +0.011 | 0.000122 |
| contract specifications | domain | 0.011 | 0.000 | -0.011 | 0.000122 |
| financial management system (fms | financial | 0.000 | 0.011 | +0.011 | 0.000122 |
| job development | domain | 0.012 | 0.002 | -0.011 | 0.000122 |
| meet deadlines | character | 0.011 | 0.000 | -0.011 | 0.000122 |
| ms office software | computer | 0.014 | 0.003 | -0.011 | 0.000122 |
| policy and procedure development | domain | 0.000 | 0.011 | +0.011 | 0.000122 |
| regulatory requirements | domain | 0.011 | 0.000 | -0.011 | 0.000122 |
| special projects support | domain | 0.000 | 0.011 | +0.011 | 0.000122 |
| work under pressure | domain | 0.011 | 0.000 | -0.011 | 0.000122 |
| interpersonal and communication skills | social | 0.002 | 0.014 | +0.012 | 0.000145 |
| procurement | domain | 0.022 | 0.008 | -0.014 | 0.000157 |
| teamwork | social | 0.073 | 0.106 | +0.034 | 0.00016 |
| financial management system | financial | 0.015 | 0.002 | -0.013 | 0.000221 |
| public administration | domain | 0.015 | 0.002 | -0.013 | 0.000221 |
| administrative supervisory experience | people_management | 0.010 | 0.000 | -0.010 | 0.000244 |
| criminal justice system | domain | 0.010 | 0.000 | -0.010 | 0.000244 |
| engineering reports | domain | 0.010 | 0.000 | -0.010 | 0.000244 |
| fieldwork | domain | 0.011 | 0.002 | -0.010 | 0.000244 |
| independent judgment and initiative | character | 0.000 | 0.010 | +0.010 | 0.000244 |
| liaison and coordination | domain | 0.000 | 0.010 | +0.010 | 0.000244 |
| managing construction managers | domain | 0.000 | 0.010 | +0.010 | 0.000244 |
| valid driver's license | domain | 0.010 | 0.000 | -0.010 | 0.000244 |
| research and analysis | cognitive | 0.001 | 0.012 | +0.011 | 0.000275 |
| site visits | domain | 0.013 | 0.002 | -0.011 | 0.000275 |
| creative problem solving | cognitive | 0.005 | 0.017 | +0.012 | 0.000402 |
| contract specification writing | writing | 0.000 | 0.009 | +0.009 | 0.000488 |
| design review | domain | 0.002 | 0.011 | +0.009 | 0.000488 |
| employee benefits | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| engineering | domain | 0.010 | 0.001 | -0.009 | 0.000488 |
| engineering design and construction industry standards | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| equipment and materials | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| executive experience | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| field investigation plans | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| judgment and ethics | domain | 0.000 | 0.009 | +0.009 | 0.000488 |
| leadership skills | people_management | 0.011 | 0.002 | -0.009 | 0.000488 |
| multi-trade projects | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| oral and written communication skills | writing | 0.009 | 0.000 | -0.009 | 0.000488 |
| priority management | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| project resources | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| registered architect license | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| remote work | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| statistical reports | cognitive | 0.009 | 0.000 | -0.009 | 0.000488 |
| subpoenas | domain | 0.009 | 0.000 | -0.009 | 0.000488 |
| supervision of staff | people_management | 0.000 | 0.009 | +0.009 | 0.000488 |
| supervisory skills | people_management | 0.013 | 0.004 | -0.009 | 0.000488 |
| team player | social | 0.009 | 0.000 | -0.009 | 0.000488 |
| teamwork and independence | social | 0.000 | 0.009 | +0.009 | 0.000488 |
| urban planning | domain | 0.014 | 0.005 | -0.009 | 0.000488 |
| statistical reporting | cognitive | 0.005 | 0.018 | +0.013 | 0.000488 |
| access | domain | 0.013 | 0.002 | -0.011 | 0.000519 |
| contract document review | domain | 0.001 | 0.011 | +0.011 | 0.000519 |
| legal experience | domain | 0.012 | 0.002 | -0.011 | 0.000519 |
| program implementation | domain | 0.012 | 0.002 | -0.011 | 0.000519 |
| community engagement | domain | 0.009 | 0.023 | +0.014 | 0.000534 |
| multitasking | character | 0.030 | 0.052 | +0.021 | 0.000756 |
| standard operating procedures | domain | 0.020 | 0.007 | -0.013 | 0.000911 |
| stakeholder collaboration | social | 0.009 | 0.023 | +0.014 | 0.000912 |
| data cleaning | domain | 0.011 | 0.002 | -0.010 | 0.000977 |
| independent and collaborative work | social | 0.001 | 0.011 | +0.010 | 0.000977 |
| architectural projects | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| budgetary planning | financial | 0.008 | 0.000 | -0.008 | 0.000977 |
| capital project management | project_management | 0.001 | 0.009 | +0.008 | 0.000977 |
| collaborative work | social | 0.008 | 0.000 | -0.008 | 0.000977 |
| consultant and contractor performance | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| creative problem-solving | cognitive | 0.008 | 0.000 | -0.008 | 0.000977 |
| driver license | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| economic planning | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| engineering projects | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| engineering technology | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| federal regulations | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| holiday work | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| landscape architectural projects | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| mass transit | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| multitasking and prioritization | character | 0.000 | 0.008 | +0.008 | 0.000977 |
| new york city government | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| new york state registered nurse license | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| operations research | cognitive | 0.008 | 0.000 | -0.008 | 0.000977 |
| position classification | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| procurement policy board rules | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| project management work | project_management | 0.008 | 0.000 | -0.008 | 0.000977 |
| public health knowledge | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| schedule compliance evaluation | domain | 0.000 | 0.008 | +0.008 | 0.000977 |
| specifications | domain | 0.008 | 0.000 | -0.008 | 0.000977 |
| wastewater treatment systems | domain | 0.010 | 0.002 | -0.008 | 0.000977 |
| writing and editing | writing | 0.001 | 0.009 | +0.008 | 0.000977 |
| stakeholder communication | social | 0.014 | 0.030 | +0.016 | 0.00107 |
| microsoft office | computer | 0.066 | 0.090 | +0.024 | 0.00111 |
| collaboration | social | 0.046 | 0.072 | +0.026 | 0.00124 |
| emergency response | domain | 0.013 | 0.027 | +0.014 | 0.00132 |
| initiative | character | 0.024 | 0.011 | -0.014 | 0.00143 |
| change order preparation | domain | 0.002 | 0.011 | +0.009 | 0.00183 |
| recruitment | domain | 0.011 | 0.002 | -0.009 | 0.00183 |
| stakeholder relationship building | social | 0.002 | 0.011 | +0.009 | 0.00183 |
| background investigation | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| change order management | domain | 0.002 | 0.009 | +0.008 | 0.00195 |
| computer systems | computer | 0.008 | 0.001 | -0.008 | 0.00195 |
| consultant/contractor performance assessment | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| data systems | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| deadlines | character | 0.008 | 0.000 | -0.008 | 0.00195 |
| detail-oriented | character | 0.008 | 0.000 | -0.008 | 0.00195 |
| employment program planning | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| field investigation protocols | domain | 0.009 | 0.002 | -0.008 | 0.00195 |
| following instructions | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| four-year high school diploma | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| juris doctor degree | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| kpi monitoring | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| labor market research | cognitive | 0.008 | 0.000 | -0.008 | 0.00195 |
| motor vehicle driver’s license | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| multi-trade project delivery | domain | 0.000 | 0.008 | +0.008 | 0.00195 |
| multidisciplinary base | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| multiple projects | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| organizational research | cognitive | 0.008 | 0.000 | -0.008 | 0.00195 |
| performance metrics | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| personal vehicle | domain | 0.009 | 0.002 | -0.008 | 0.00195 |
| personnel relations | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| requirements gathering | domain | 0.002 | 0.009 | +0.008 | 0.00195 |
| shop and field testing | domain | 0.008 | 0.001 | -0.008 | 0.00195 |
| social services program planning | domain | 0.008 | 0.000 | -0.008 | 0.00195 |
| supervising employees | people_management | 0.008 | 0.000 | -0.008 | 0.00195 |
| technical specifications | domain | 0.008 | 0.001 | -0.008 | 0.00195 |
| work independently | character | 0.008 | 0.000 | -0.008 | 0.00195 |
| analytical skills | cognitive | 0.120 | 0.099 | -0.021 | 0.00203 |
| cross-team collaboration | social | 0.002 | 0.012 | +0.010 | 0.00235 |
| interagency coordination | domain | 0.018 | 0.034 | +0.016 | 0.00246 |
| special projects | domain | 0.024 | 0.010 | -0.014 | 0.00256 |
| technical assistance | domain | 0.033 | 0.018 | -0.014 | 0.00256 |
| accountability | character | 0.009 | 0.001 | -0.008 | 0.00342 |
| data integrity | character | 0.009 | 0.001 | -0.008 | 0.00342 |
| fiscal management | domain | 0.010 | 0.002 | -0.008 | 0.00342 |
| training | domain | 0.009 | 0.001 | -0.008 | 0.00342 |
| construction | domain | 0.008 | 0.001 | -0.007 | 0.00391 |
| correspondence | domain | 0.008 | 0.001 | -0.007 | 0.00391 |
| nyc government knowledge | domain | 0.001 | 0.008 | +0.007 | 0.00391 |
| plumbing | domain | 0.008 | 0.002 | -0.007 | 0.00391 |
| settlement negotiation | social | 0.003 | 0.010 | +0.007 | 0.00391 |
| stakeholder relationship management | social | 0.001 | 0.008 | +0.007 | 0.00391 |
| technical guidance | domain | 0.009 | 0.002 | -0.007 | 0.00391 |
| data processing | domain | 0.011 | 0.002 | -0.009 | 0.00418 |
| labor relations | domain | 0.011 | 0.002 | -0.009 | 0.00418 |
| research skills | cognitive | 0.033 | 0.018 | -0.014 | 0.00432 |
| construction management | domain | 0.018 | 0.006 | -0.011 | 0.00592 |
| spanish language | language | 0.010 | 0.002 | -0.008 | 0.00635 |
| spreadsheets | computer | 0.009 | 0.002 | -0.008 | 0.00635 |
| technical skills | domain | 0.010 | 0.002 | -0.008 | 0.00635 |
| written reports | writing | 0.008 | 0.001 | -0.008 | 0.00635 |
| record keeping | domain | 0.017 | 0.033 | +0.016 | 0.00646 |
| microsoft word | computer | 0.082 | 0.065 | -0.018 | 0.00762 |
| budget management | financial | 0.016 | 0.031 | +0.015 | 0.00779 |
| change order review | domain | 0.002 | 0.008 | +0.006 | 0.00781 |
| city planning | domain | 0.008 | 0.002 | -0.006 | 0.00781 |
| communication management plan | social | 0.009 | 0.003 | -0.006 | 0.00781 |
| criminal justice system knowledge | domain | 0.002 | 0.008 | +0.006 | 0.00781 |
| logical thinking | cognitive | 0.008 | 0.002 | -0.006 | 0.00781 |
| professional interaction | domain | 0.008 | 0.002 | -0.006 | 0.00781 |
| transportation planning | domain | 0.011 | 0.005 | -0.006 | 0.00781 |
| data entry | computer | 0.046 | 0.032 | -0.014 | 0.00956 |
| administrative support | domain | 0.014 | 0.026 | +0.011 | 0.0107 |
| microsoft powerpoint | computer | 0.032 | 0.019 | -0.013 | 0.0115 |
| detail oriented | character | 0.008 | 0.001 | -0.007 | 0.0117 |
| email correspondence | domain | 0.008 | 0.001 | -0.007 | 0.0117 |
| health equity | domain | 0.010 | 0.003 | -0.007 | 0.0117 |
| professional development | domain | 0.016 | 0.007 | -0.009 | 0.0118 |
| risk management | domain | 0.008 | 0.017 | +0.009 | 0.0118 |
| supervising staff | people_management | 0.012 | 0.003 | -0.009 | 0.0118 |
| interagency liaison | domain | 0.002 | 0.010 | +0.008 | 0.0129 |
| negotiation skills | social | 0.010 | 0.002 | -0.008 | 0.0129 |
| supervision | people_management | 0.019 | 0.034 | +0.015 | 0.0135 |
| accounting | financial | 0.014 | 0.005 | -0.010 | 0.0146 |
| environmental engineering operations | domain | 0.009 | 0.004 | -0.005 | 0.0156 |
| motor vehicle operation | domain | 0.020 | 0.011 | -0.009 | 0.0169 |
| performance evaluation | domain | 0.006 | 0.015 | +0.009 | 0.0169 |
| court testimony | domain | 0.010 | 0.018 | +0.008 | 0.0192 |
| cross-functional collaboration | social | 0.006 | 0.014 | +0.008 | 0.0192 |
| technical documentation | writing | 0.008 | 0.016 | +0.008 | 0.0192 |
| analytical and problem-solving skills | cognitive | 0.004 | 0.011 | +0.008 | 0.0213 |
| data reporting | domain | 0.011 | 0.003 | -0.008 | 0.0213 |
| working independently | character | 0.002 | 0.010 | +0.008 | 0.0213 |
| analytic skills | domain | 0.014 | 0.008 | -0.006 | 0.0215 |
| gis | domain | 0.010 | 0.016 | +0.006 | 0.0215 |
| integrity | character | 0.008 | 0.002 | -0.006 | 0.0215 |
| change management | domain | 0.006 | 0.013 | +0.007 | 0.0225 |
| corrective actions | domain | 0.008 | 0.002 | -0.007 | 0.0225 |
| data accuracy | domain | 0.011 | 0.004 | -0.007 | 0.0225 |
| equipment maintenance | domain | 0.012 | 0.005 | -0.007 | 0.0225 |
| mechanical engineering | domain | 0.008 | 0.002 | -0.007 | 0.0225 |
| mentoring | people_management | 0.002 | 0.008 | +0.007 | 0.0225 |
| public representation | domain | 0.002 | 0.008 | +0.007 | 0.0225 |
| team management | domain | 0.013 | 0.006 | -0.007 | 0.0225 |
| sound judgment | domain | 0.019 | 0.011 | -0.008 | 0.0266 |
| research | cognitive | 0.018 | 0.008 | -0.010 | 0.0294 |
| statistical analysis | cognitive | 0.009 | 0.017 | +0.008 | 0.0309 |
| written correspondence | writing | 0.004 | 0.011 | +0.008 | 0.0309 |
| bilingual | language | 0.003 | 0.008 | +0.005 | 0.0313 |
| relational databases | domain | 0.008 | 0.004 | -0.005 | 0.0313 |

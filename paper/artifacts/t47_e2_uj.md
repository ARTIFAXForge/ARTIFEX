# T47 · 英文复现：USAJOBS（E2′）

> 由 `scripts/t47_english_pairs.py` 生成，2026-10-31T17:47:00。按 `artifacts/t43_generality_plan.md` 执行，只分析这一次。A = `uj_glm47_r1`（GLM-4.7-Flash），B = `uj_glm53_r1`（GLM-5.3-Flash）；两边都成功的岗位 1000 份。

- **逐技能**：任一把尺子出现 ≥ 10 次的 247 个技能里，168 个抽取率显著不同（BH 5%）。
- **E-H8c（类别层只有软技能类别明显移动）**：否。

## 类别层

| 类别 | A | B | 差 | p | BH 显著 |
|---|---:|---:|---:|---:|---|
| social | 0.406 | 0.563 | +0.157 | 3.28e-22 | 是 |
| people_management | 0.319 | 0.412 | +0.093 | 3.6e-13 | 是 |
| cognitive | 0.425 | 0.506 | +0.081 | 5.76e-10 | 是 |
| financial | 0.241 | 0.183 | -0.058 | 1.18e-09 | 是 |
| computer | 0.162 | 0.140 | -0.022 | 0.00319 | 是 |
| language | 0.285 | 0.277 | -0.008 | 0.229 | 否 |
| writing | 0.322 | 0.338 | +0.016 | 0.296 | 否 |
| customer_service | 0.366 | 0.376 | +0.010 | 0.378 | 否 |
| software | 0.020 | 0.016 | -0.004 | 0.388 | 否 |
| domain | 0.999 | 0.997 | -0.002 | 0.5 | 否 |
| character | 0.244 | 0.245 | +0.001 | 1.0 | 否 |
| project_management | 0.038 | 0.037 | -0.001 | 1.0 | 否 |

## 显著的技能

| 技能 | 类别 | A | B | 差 | p |
|---|---|---:|---:|---:|---:|
| background investigation | domain | 0.295 | 0.000 | -0.295 | 3.14e-89 |
| selective service registration | domain | 0.212 | 0.000 | -0.212 | 3.04e-64 |
| probationary period | domain | 0.166 | 0.000 | -0.166 | 2.14e-50 |
| seasonal influenza vaccination | domain | 0.127 | 0.000 | -0.127 | 1.18e-38 |
| online onboarding process | domain | 0.105 | 0.000 | -0.105 | 4.93e-32 |
| u.s. citizenship | domain | 0.093 | 0.000 | -0.093 | 2.02e-28 |
| drug testing | domain | 0.087 | 0.000 | -0.087 | 1.29e-26 |
| pre-employment physical examination | domain | 0.075 | 0.000 | -0.075 | 5.29e-23 |
| english proficiency | language | 0.005 | 0.077 | +0.072 | 4.24e-22 |
| direct deposit | domain | 0.071 | 0.000 | -0.071 | 8.47e-22 |
| covid-19 vaccination | domain | 0.065 | 0.000 | -0.065 | 5.42e-20 |
| problem solving | cognitive | 0.052 | 0.141 | +0.089 | 2.69e-18 |
| e-verify employment verification | domain | 0.058 | 0.000 | -0.058 | 6.94e-18 |
| security clearance | domain | 0.055 | 0.000 | -0.055 | 5.55e-17 |
| driver's license | domain | 0.056 | 0.001 | -0.055 | 8.05e-16 |
| drug screening | domain | 0.047 | 0.000 | -0.047 | 1.42e-14 |
| travel | domain | 0.047 | 0.000 | -0.047 | 1.42e-14 |
| written communication | writing | 0.143 | 0.051 | -0.092 | 8.37e-14 |
| trial period | domain | 0.043 | 0.000 | -0.043 | 2.27e-13 |
| background and security investigation | domain | 0.042 | 0.000 | -0.042 | 4.55e-13 |
| oral communication | social | 0.080 | 0.031 | -0.049 | 1.54e-12 |
| urinalysis screening | domain | 0.039 | 0.000 | -0.039 | 3.64e-12 |
| financial disclosure | financial | 0.038 | 0.000 | -0.038 | 7.28e-12 |
| seasonal influenza vaccination program | domain | 0.038 | 0.000 | -0.038 | 7.28e-12 |
| spoken english | language | 0.041 | 0.001 | -0.040 | 1.96e-11 |
| oral and written communication | writing | 0.000 | 0.036 | +0.036 | 2.91e-11 |
| attention to detail | character | 0.029 | 0.073 | +0.044 | 1.31e-10 |
| written and spoken english proficiency | language | 0.048 | 0.004 | -0.044 | 1.31e-10 |
| direct deposit pay program | domain | 0.033 | 0.000 | -0.033 | 2.33e-10 |
| customer service | customer_service | 0.096 | 0.145 | +0.049 | 1.38e-09 |
| interdisciplinary collaboration | social | 0.006 | 0.041 | +0.035 | 2.84e-09 |
| communication | social | 0.021 | 0.067 | +0.046 | 1.28e-08 |
| teamwork | social | 0.022 | 0.063 | +0.041 | 1.31e-08 |
| interdisciplinary teamwork | social | 0.002 | 0.031 | +0.029 | 2.98e-08 |
| suitability determination | domain | 0.026 | 0.000 | -0.026 | 2.98e-08 |
| shift work | domain | 0.025 | 0.000 | -0.025 | 5.96e-08 |
| spoken english proficiency | language | 0.032 | 0.002 | -0.030 | 6.94e-08 |
| credit check | domain | 0.024 | 0.000 | -0.024 | 1.19e-07 |
| us citizenship | domain | 0.024 | 0.000 | -0.024 | 1.19e-07 |
| institutional security | domain | 0.002 | 0.025 | +0.023 | 2.38e-07 |
| personal protective equipment | domain | 0.024 | 0.001 | -0.023 | 2.38e-07 |
| written english proficiency | language | 0.030 | 0.002 | -0.028 | 2.46e-07 |
| online onboarding | domain | 0.022 | 0.000 | -0.022 | 4.77e-07 |
| government credit card | domain | 0.021 | 0.000 | -0.021 | 9.54e-07 |
| pre-employment physical | domain | 0.021 | 0.000 | -0.021 | 9.54e-07 |
| time-in-grade requirements | domain | 0.021 | 0.000 | -0.021 | 9.54e-07 |
| state driver's license | domain | 0.020 | 0.000 | -0.020 | 1.91e-06 |
| training | domain | 0.020 | 0.000 | -0.020 | 1.91e-06 |
| interdisciplinary team collaboration | social | 0.035 | 0.006 | -0.029 | 2.43e-06 |
| patient care | customer_service | 0.029 | 0.005 | -0.024 | 3.03e-06 |
| supervision | people_management | 0.004 | 0.028 | +0.024 | 3.03e-06 |
| covid-19 vaccination program | domain | 0.019 | 0.000 | -0.019 | 3.81e-06 |
| infection control | domain | 0.008 | 0.027 | +0.019 | 3.81e-06 |
| psychosocial assessment | domain | 0.002 | 0.021 | +0.019 | 3.81e-06 |
| specialized experience | domain | 0.019 | 0.000 | -0.019 | 3.81e-06 |
| telework | domain | 0.019 | 0.000 | -0.019 | 3.81e-06 |
| time-in-grade requirement | domain | 0.019 | 0.000 | -0.019 | 3.81e-06 |
| motor vehicle operation | domain | 0.022 | 0.001 | -0.021 | 5.72e-06 |
| federal employment suitability | domain | 0.018 | 0.000 | -0.018 | 7.63e-06 |
| random drug testing | domain | 0.018 | 0.000 | -0.018 | 7.63e-06 |
| english language proficiency | language | 0.022 | 0.054 | +0.032 | 9.06e-06 |
| customer satisfaction | customer_service | 0.022 | 0.002 | -0.020 | 1.1e-05 |
| influenza vaccination | domain | 0.017 | 0.000 | -0.017 | 1.53e-05 |
| self-management | domain | 0.019 | 0.002 | -0.017 | 1.53e-05 |
| patient and family education | customer_service | 0.012 | 0.031 | +0.019 | 2.1e-05 |
| acen accreditation | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| ccne accreditation | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| credit checks | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| foreign education evaluation | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| secret security clearance | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| standing | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| urinalysis | domain | 0.016 | 0.000 | -0.016 | 3.05e-05 |
| care coordination | domain | 0.029 | 0.055 | +0.026 | 4.23e-05 |
| bending | domain | 0.015 | 0.000 | -0.015 | 6.1e-05 |
| direct deposit of pay | domain | 0.015 | 0.000 | -0.015 | 6.1e-05 |
| employment verification | domain | 0.015 | 0.000 | -0.015 | 6.1e-05 |
| federal service | domain | 0.015 | 0.000 | -0.015 | 6.1e-05 |
| physical examination | domain | 0.021 | 0.002 | -0.019 | 6.6e-05 |
| leadership | people_management | 0.019 | 0.046 | +0.027 | 9.85e-05 |
| treatment planning | domain | 0.014 | 0.037 | +0.023 | 0.000117 |
| immunization screening | domain | 0.014 | 0.000 | -0.014 | 0.000122 |
| supervisory probationary period | people_management | 0.014 | 0.000 | -0.014 | 0.000122 |
| weekend work | domain | 0.014 | 0.000 | -0.014 | 0.000122 |
| technical guidance | domain | 0.023 | 0.007 | -0.016 | 0.000145 |
| core value assessment | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| dod priority placement program | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| holiday work | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| lifting | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| overtime work | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| pre-appointment physical examination | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| safety regulations | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| security of the institution | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| staff development | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| therapeutic relationship building | social | 0.000 | 0.013 | +0.013 | 0.000244 |
| top secret security clearance | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| walking | domain | 0.013 | 0.000 | -0.013 | 0.000244 |
| report writing | writing | 0.005 | 0.021 | +0.016 | 0.000402 |
| collaboration | social | 0.009 | 0.031 | +0.022 | 0.000472 |
| background security investigation | domain | 0.012 | 0.000 | -0.012 | 0.000488 |
| health promotion | domain | 0.012 | 0.000 | -0.012 | 0.000488 |
| hepatitis b immunization | domain | 0.012 | 0.000 | -0.012 | 0.000488 |
| real id compliance | domain | 0.012 | 0.000 | -0.012 | 0.000488 |
| regulatory requirements | domain | 0.012 | 0.000 | -0.012 | 0.000488 |
| technical advice | domain | 0.015 | 0.003 | -0.012 | 0.000488 |
| problem resolution | domain | 0.021 | 0.004 | -0.017 | 0.000488 |
| data collection | domain | 0.015 | 0.001 | -0.014 | 0.000519 |
| policy implementation | domain | 0.016 | 0.002 | -0.014 | 0.000519 |
| report preparation | domain | 0.036 | 0.014 | -0.022 | 0.00068 |
| program management | domain | 0.009 | 0.027 | +0.018 | 0.000912 |
| briefings | domain | 0.014 | 0.001 | -0.013 | 0.000977 |
| nursing education | domain | 0.014 | 0.001 | -0.013 | 0.000977 |
| basic life support certification | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| business administration | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| financial disclosure reporting | financial | 0.011 | 0.000 | -0.011 | 0.000977 |
| following instructions | domain | 0.001 | 0.012 | +0.011 | 0.000977 |
| foreign nursing education | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| occasional travel | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| online assessment | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| overnight travel | domain | 0.011 | 0.000 | -0.011 | 0.000977 |
| project planning | domain | 0.014 | 0.003 | -0.011 | 0.000977 |
| supervisory duties | people_management | 0.011 | 0.000 | -0.011 | 0.000977 |
| regulatory compliance | domain | 0.029 | 0.052 | +0.023 | 0.00109 |
| institution security | domain | 0.017 | 0.003 | -0.014 | 0.00131 |
| training delivery | domain | 0.003 | 0.017 | +0.014 | 0.00131 |
| standard operating procedures | domain | 0.026 | 0.009 | -0.017 | 0.00151 |
| clinical documentation | writing | 0.010 | 0.026 | +0.016 | 0.00154 |
| commercial driver's license | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| e-verify employment verification check | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| insurance verification | domain | 0.001 | 0.011 | +0.010 | 0.00195 |
| medical surveillance programs | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| on-call work | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| pre-employment drug test | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| pre-employment physical evaluation | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| probationary period service | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| recommendations | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| regulatory compliance knowledge | domain | 0.000 | 0.010 | +0.010 | 0.00195 |
| rotating shifts | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| sf50 submission | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| therapeutic relationships | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| travel on military and commercial aircraft | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| valid state driver's license | domain | 0.010 | 0.000 | -0.010 | 0.00195 |
| safety compliance | domain | 0.005 | 0.021 | +0.016 | 0.00249 |
| communication skills | social | 0.007 | 0.021 | +0.014 | 0.00258 |
| independent work | character | 0.008 | 0.023 | +0.015 | 0.0026 |
| hand tools | domain | 0.013 | 0.002 | -0.011 | 0.00342 |
| work practices | domain | 0.018 | 0.007 | -0.011 | 0.00342 |
| computerized patient record system | customer_service | 0.010 | 0.001 | -0.009 | 0.00391 |
| personnel actions | domain | 0.010 | 0.001 | -0.009 | 0.00391 |
| evidence-based practice | domain | 0.015 | 0.028 | +0.013 | 0.00443 |
| problem identification | domain | 0.011 | 0.001 | -0.010 | 0.00635 |
| technical support | domain | 0.013 | 0.003 | -0.010 | 0.00635 |
| work planning | domain | 0.012 | 0.002 | -0.010 | 0.00635 |
| consultation | domain | 0.015 | 0.003 | -0.012 | 0.00754 |
| policy and procedure development | domain | 0.004 | 0.016 | +0.012 | 0.00754 |
| program planning | domain | 0.017 | 0.005 | -0.012 | 0.00754 |
| clinical consultation | domain | 0.002 | 0.010 | +0.008 | 0.00781 |
| crisis intervention | domain | 0.009 | 0.017 | +0.008 | 0.00781 |
| psychosocial assessments | domain | 0.010 | 0.001 | -0.009 | 0.0117 |
| quality improvement | domain | 0.011 | 0.021 | +0.010 | 0.0129 |
| medication administration | domain | 0.021 | 0.028 | +0.007 | 0.0156 |
| program development | domain | 0.022 | 0.010 | -0.012 | 0.0169 |
| resource management | domain | 0.005 | 0.015 | +0.010 | 0.0213 |
| budget execution | financial | 0.012 | 0.004 | -0.008 | 0.0215 |
| goal setting | domain | 0.012 | 0.003 | -0.009 | 0.0225 |
| case management | domain | 0.024 | 0.036 | +0.012 | 0.0227 |
| nursing licensure | domain | 0.018 | 0.007 | -0.011 | 0.0266 |
| administrative duties | domain | 0.011 | 0.005 | -0.006 | 0.0313 |
| budget formulation | financial | 0.013 | 0.007 | -0.006 | 0.0313 |

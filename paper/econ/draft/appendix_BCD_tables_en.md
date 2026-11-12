# Appendices B–D: full tables

> Assembled by `scripts/e31_appendix_tables.py --lang en` from the registered results; no new computation. Coefficients are in log points; 95% confidence intervals in brackets.

## Appendix B. Robustness: vendor switch − baseline (validation pool)

| Specification | Postings | Baseline: intermediate | Difference | Baseline: senior or above | Difference |
|---|---:|---:|---|---:|---|
| Main specification (M1) | 4,298 | 0.311 | -0.060 [-0.084, -0.037] | 0.759 | -0.129 [-0.157, -0.101] |
| Adding education and experience controls (M3) | 4,298 | 0.271 | -0.037 [-0.062, -0.012] | 0.674 | -0.106 [-0.143, -0.068] |
| Adding skill categories (M2) | 4,298 | 0.302 | -0.061 [-0.085, -0.037] | 0.740 | -0.136 [-0.170, -0.102] |
| Lower bound of the wage range | 4,298 | 0.303 | -0.058 [-0.081, -0.035] | 0.756 | -0.132 [-0.160, -0.104] |
| Upper bound of the wage range | 4,298 | 0.319 | -0.063 [-0.088, -0.038] | 0.762 | -0.126 [-0.156, -0.097] |
| Excluding postings with pay figures in the text | 3,861 | 0.343 | -0.073 [-0.097, -0.048] | 0.800 | -0.143 [-0.173, -0.114] |
| Only postings stating years of experience | 1,810 | 0.331 | -0.072 [-0.109, -0.035] | 0.739 | -0.117 [-0.156, -0.079] |
| Only postings not stating years | 2,488 | 0.298 | -0.051 [-0.082, -0.021] | 0.795 | -0.141 [-0.184, -0.098] |
| Only Guangzhou, Shenzhen and Shanghai | 1,755 | 0.291 | -0.044 [-0.079, -0.008] | 0.705 | -0.099 [-0.144, -0.054] |
| Excluding "remote hiring" postings | 4,094 | 0.310 | -0.062 [-0.086, -0.038] | 0.741 | -0.125 [-0.154, -0.096] |
| Main specification, standard errors clustered by firm | 4,298 | 0.311 | -0.060 [-0.084, -0.037] | 0.759 | -0.129 [-0.158, -0.100] |
| Main specification, paired bootstrap | 4,298 | 0.311 | -0.060 [-0.085, -0.037] | 0.759 | -0.129 [-0.157, -0.104] |
| M3, experience from the improved extraction (v2) | 4,298 | 0.259 | -0.032 [-0.058, -0.005] | 0.623 | -0.099 [-0.144, -0.055] |
| Only postings stating years (v2) | 2,356 | 0.315 | -0.074 [-0.106, -0.042] | 0.750 | -0.127 [-0.161, -0.093] |
| Only postings not stating years (v2) | 1,942 | 0.297 | -0.041 [-0.076, -0.005] | 0.748 | -0.123 [-0.182, -0.065] |

Notes: The first ten rows are the robustness checks listed in the analysis plan; the rows with firm-clustered standard errors and the paired bootstrap were added after the results had been seen; the last three rows rerun the three specifications that involve experience with the improved extraction (v2, E41).

## Appendix C. Premia of all eleven skill categories (validation pool, M2)

| Category | Baseline | Vendor switch | Distilled successor | Vendor switch − baseline | Distilled successor − baseline |
|---|---:|---:|---:|---|---|
| Social | +0.014 (0.014) | -0.004 (0.014) | +0.005 (0.014) | -0.019 [-0.040, +0.003] | -0.009 [-0.027, +0.008] |
| Character | -0.022 (0.012) | -0.030 (0.012) | -0.018 (0.012) | -0.007 [-0.032, +0.018] | +0.004 [-0.014, +0.022] |
| Cognitive | +0.023 (0.017) | +0.018 (0.016) | +0.027 (0.017) | -0.005 [-0.037, +0.026] | +0.004 [-0.024, +0.033] |
| Writing | +0.009 (0.016) | +0.001 (0.016) | +0.015 (0.016) | -0.008 [-0.033, +0.017] | +0.006 [-0.012, +0.023] |
| Customer service | +0.054 (0.015) | +0.055 (0.015) | +0.054 (0.014) | +0.001 [-0.027, +0.029] | -0.000 [-0.023, +0.022] |
| Project management | +0.139 (0.031) | +0.182 (0.034) | +0.113 (0.035) | +0.043 [-0.015, +0.101] | -0.026 [-0.087, +0.036] |
| People management | +0.004 (0.015) | +0.017 (0.016) | +0.004 (0.015) | +0.013 [-0.013, +0.040] | +0.000 [-0.022, +0.023] |
| Financial | -0.011 (0.021) | -0.004 (0.020) | -0.011 (0.019) | +0.008 [-0.028, +0.044] | +0.001 [-0.031, +0.032] |
| Computer (office software) | -0.116 (0.012) | -0.112 (0.012) | -0.108 (0.012) | +0.004 [-0.009, +0.017] | +0.008 [-0.002, +0.018] |
| Software (programming) | -0.018 (0.016) | +0.004 (0.015) | -0.011 (0.016) | +0.022 [+0.003, +0.041] | +0.007 [-0.008, +0.023] |
| Language | +0.049 (0.018) | +0.051 (0.019) | +0.056 (0.018) | +0.001 [-0.024, +0.026] | +0.007 [-0.011, +0.024] |

Notes: Robust standard errors in parentheses. Intervals are not adjusted for multiple testing.

## Appendix D. The ten rulers on the blind-coded sample

The 203 postings that every ruler reads, weighted by the sampling design.

| Ruler | Agreement with humans | κ | Intermediate | Intermediate: difference from humans | Senior or above | Senior or above: difference from humans | Rank-based gradient | R² |
|---|---:|---:|---:|---|---:|---|---:|---:|
| Blind human coding | — | — | 0.360 (0.090) | — | 0.611 (0.097) | — | 1.090 | 0.398 |
| Distilled successor | 0.744 | 0.607 | 0.369 (0.073) | +0.008 [-0.121, +0.137] | 0.648 (0.105) | +0.037 [-0.109, +0.183] | 1.086 | 0.408 |
| Baseline (DeepSeek, July archive) | 0.685 | 0.522 | 0.384 (0.071) | +0.023 [-0.107, +0.153] | 0.735 (0.110) | +0.124 [-0.035, +0.284] | 1.090 | 0.391 |
| Same name, November | 0.739 | 0.599 | 0.368 (0.074) | +0.008 [-0.111, +0.126] | 0.599 (0.094) | -0.011 [-0.140, +0.117] | 1.013 | 0.378 |
| Same name, November, no thinking | 0.759 | 0.617 | 0.360 (0.083) | -0.000 [-0.121, +0.120] | 0.672 (0.108) | +0.062 [-0.090, +0.214] | 1.129 | 0.405 |
| GLM-4.7, level definition | 0.675 | 0.512 | 0.356 (0.093) | -0.004 [-0.163, +0.154] | 0.568 (0.080) | -0.043 [-0.192, +0.106] | 1.116 | 0.413 |
| GLM-4.7 | 0.675 | 0.452 | 0.359 (0.087) | -0.002 [-0.197, +0.193] | 0.659 (0.105) | +0.049 [-0.155, +0.253] | 1.166 | 0.378 |
| GLM-5.3, level definition | 0.872 | 0.793 | 0.288 (0.090) | -0.072 [-0.144, +0.000] | 0.620 (0.090) | +0.010 [-0.091, +0.111] | 1.026 | 0.367 |
| GLM-5.3, new pipeline | 0.704 | 0.545 | 0.257 (0.079) | -0.104 [-0.257, +0.050] | 0.584 (0.097) | -0.027 [-0.182, +0.128] | 1.016 | 0.401 |
| GLM-5.3, run 1 | 0.670 | 0.503 | 0.326 (0.075) | -0.035 [-0.187, +0.117] | 0.685 (0.098) | +0.075 [-0.098, +0.247] | 1.103 | 0.390 |
| GLM-5.3, run 2 | 0.660 | 0.493 | 0.341 (0.073) | -0.020 [-0.159, +0.119] | 0.637 (0.100) | +0.026 [-0.136, +0.188] | 1.079 | 0.389 |

Notes: Difference between two runs of the same model (GLM-5.3 run 2 − run 1): intermediate +0.015 [-0.075, +0.105], senior or above -0.049 [-0.167, +0.070].

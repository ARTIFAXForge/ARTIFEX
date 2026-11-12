# Appendix E. Estimators and variances

> Translated from `draft/appendix_E_methods.md` (11-13). Corresponds to `scripts/elib.py`, `mecorr.py` and `e24`–`e27`. Notation: postings $i = 1, \dots, n$; $y_i$ is the log monthly wage; under ruler $m$ the regressors are $z_i^m$ (constant, level dummies, optionally skill categories, city and industry fixed effects). The fixed-effect columns are the same for every ruler.

## E.1 The regression for each ruler

$$\hat\beta^m = \Big(\sum_i z_i^m z_i^{m\prime}\Big)^{-1} \sum_i z_i^m y_i , \qquad \hat e_i^m = y_i - z_i^{m\prime}\hat\beta^m .$$

The influence of posting $i$ on the coefficients is

$$\hat\psi_i^m = \Big(\sum_j z_j^m z_j^{m\prime}\Big)^{-1} z_i^m \hat e_i^m ,$$

and the robust variance is $\widehat{V}(\hat\beta^m) = \frac{n}{n-k}\sum_i \hat\psi_i^m \hat\psi_i^{m\prime}$, where $k$ is the number of regressors.

$\hat\beta^m$ estimates the coefficients of the linear projection on the variables read by ruler $m$. This quantity is defined for every ruler and requires no assumption that any ruler is correct.

## E.2 Paired difference between two rulers

Rulers $a$ and $b$ read the same postings, so $y_i$ is the same. The influence function of the difference $\hat\Delta = \hat\beta^b - \hat\beta^a$ is the difference of the two influence functions, so

$$\widehat{V}(\hat\Delta) = \frac{n}{n-k}\sum_i \big(\hat\psi_i^b - \hat\psi_i^a\big)\big(\hat\psi_i^b - \hat\psi_i^a\big)^{\prime} .$$

- This is equivalent to the sandwich variance of the two regressions stacked as one system and clustered by posting. The two estimates are strongly positively correlated, so the variance of the difference is far smaller than the sum of the two variances.
- Joint tests of several coefficients use $W = \hat\Delta_S^{\prime}\,\widehat{V}_S^{-1}\hat\Delta_S$, which is chi-squared with $|S|$ degrees of freedom.
- **Clustering by firm** (E26): sum $\hat\psi_i^b - \hat\psi_i^a$ within firm $g$ to obtain $D_g$; the variance is $\frac{G}{G-1}\cdot\frac{n-1}{n-k}\sum_g D_g D_g^{\prime}$.
- **Paired bootstrap** (E27): resample postings with replacement, re-estimate both regressions each time, and take percentile intervals of the difference. The standard errors of the two kinds of interval differ by less than 4%.

## E.3 Weighting (blind-coded sample)

The blind-coded sample is drawn stratified by industry; posting $i$ has inclusion probability $\pi_i$. If $n_h$ postings are drawn in industry stratum $h$ and $r_h$ of them receive a valid level, the weight is

$$w_i = \frac{1}{\pi_i \cdot r_h / n_h} ,$$

that is, choosing "insufficient evidence" is treated as nonresponse at random within the stratum. Regressions and influence functions are weighted: $\hat\beta = (\sum_i w_i z_i z_i^{\prime})^{-1}\sum_i w_i z_i y_i$ and $\hat\psi_i = (\sum_j w_j z_j z_j^{\prime})^{-1} w_i z_i \hat e_i$.

## E.4 Rank-based scores (ridits)

Let $p_k^m$ be the share of level $k$ under ruler $m$ ($k = 0, 1, 2, 3$ for intern, junior, intermediate and senior-or-above). The ridit score of level $k$ is

$$r_k^m = \sum_{j<k} p_j^m + \tfrac{1}{2}\,p_k^m ,$$

which lies between 0 and 1 and has sample mean $\tfrac12$. In the regression

$$y_i = \alpha + \theta^m\, r^m_{k(i)} + \text{fixed effects} + \varepsilon_i$$

$\theta^m$ is the difference in log monthly wages between the bottom and the top of the ranking. The difference between two rulers' $\hat\theta$ again uses the paired variance of E.2. The ridit scores are computed from the sample and their sampling error is not included; the bootstrap (E25) recomputes the scores in every replication.

**Why it does not move with the boundaries.** Suppose postings have a latent seniority ranking and wages are roughly linear in the position in this ranking. If two rulers merely cut the ranking into four segments at different places, the ridit score of each segment is the midpoint of the segment, and $\theta$ estimates the slope of the same line; the senior-over-junior premium, by contrast, is the wage difference between the midpoints of two segments and moves with where the segments are cut.

## E.5 Design-based correction with blind codes

Let $R_i$ indicate that a posting was sampled and received a valid level, $z_i$ contain the human level and $\hat z_i$ the model level (or the probabilities of the human level predicted from the model level). The estimating equation is

$$\sum_i \tilde m_i(\beta) = 0 , \qquad \tilde m_i(\beta) = \hat z_i\,(y_i - \hat z_i^{\prime}\beta) + \frac{R_i}{\pi_i}\Big[ z_i\,(y_i - z_i^{\prime}\beta) - \hat z_i\,(y_i - \hat z_i^{\prime}\beta) \Big] ,$$

with solution $\hat\beta = A^{-1} b$, where

$$A = \sum_i \Big[\hat z_i \hat z_i^{\prime} + \frac{R_i}{\pi_i}\big(z_i z_i^{\prime} - \hat z_i \hat z_i^{\prime}\big)\Big], \qquad b = \sum_i \Big[\hat z_i y_i + \frac{R_i}{\pi_i}\big(z_i y_i - \hat z_i y_i\big)\Big] ,$$

and variance $A^{-1}\big(\sum_i \tilde m_i \tilde m_i^{\prime}\big)A^{-\prime}$.

- Because $E[R_i/\pi_i] = 1$, $E[\tilde m_i(\beta)] = E[z_i (y_i - z_i^{\prime}\beta)]$ however accurate $\hat z$ is: the estimate targets the coefficients that human levels would give.
- **PPI-type**: $\hat z$ is the model level itself.
- **DSL-type**: $\hat z$ is $P(\text{human level} \mid \text{model level}, \text{stated-years stratum})$, estimated on the blind-coded sample with weights $1/\pi$ (smoothed, shrinking towards the estimate that uses the model level only), with 5-fold cross-fitting: postings in the blind-coded sample use out-of-fold estimates.
- Self-check on synthetic data (`python mecorr.py`): both versions are approximately unbiased, with 95% interval coverage of 0.94–0.95.

## E.6 Multiple testing and sample size

- **Holm adjustment**: order the three p-values as $p_{(1)} \le p_{(2)} \le p_{(3)}$; the adjusted values are $\max_{j \le i}\min\{1, (3-j+1)\,p_{(j)}\}$.
- **How many blind codes B1 needs**: the standard error of the paired difference shrinks as $1/\sqrt{n}$. A two-sided 5% test with 80% power requires $|d| / \text{se}_n \ge 2.80$, so $n = n_0\,(2.80\,\text{se}_0 / |d|)^2$. With $n_0 = 205$ and $\text{se}_0 = 0.081$, $d = 0.125$ gives $n \approx 680$.

## E.7 Dispersion across the ten rulers (E25)

For a statistic $T$ (the intermediate premium, the senior-or-above premium or the ridit slope), the relative dispersion is the sample standard deviation of $T$ across the ten model rulers divided by the human $|T|$. Intervals for the difference between two statistics' relative dispersions come from a paired bootstrap that re-estimates all eleven regressions in every replication.

## E.8 Simulation of moving boundaries (E36, synthetic data)

- Latent seniority $s_i \sim N(0,1)$; $y_i = 9 + \beta s_i + u_i$, $u_i \sim N(0, 0.35^2)$; $\beta = 0.34$, chosen so that the senior premium under the baseline cut is about the actual 0.76 (the only calibrated number).
- The reading of ruler $m$ is $r_i^m = s_i + e_i^m$ with $e_i^m \sim N(0, 0.5^2)$, so two independent rulers' readings correlate at about 0.8; the distilled successor reads $r_i^{4B} = r_i^{DS} + N(0, 0.1^2)$.
- Each reading is cut into four levels at the quantiles given by that ruler's level shares in the real data, and the same regression is run.
- Results: under the baseline cut, intermediate 0.396 and senior-or-above 0.766; under the vendor switch's cut, 0.328 and 0.625 (actual values 0.311, 0.759 and 0.250, 0.630); the rank-based gradient is 1.040 against 1.024. Moving the senior-or-above share from 5% to 35% lowers the senior premium from 0.913 to 0.618, while the gradient stays between 1.008 and 1.051; moving only the junior boundary (junior share from 20% to 55%) keeps the gradient between 1.026 and 1.084.
- Even in the simulation the gradient is not exactly constant: with few levels and many ties, ridit scores represent positions in the ranking only roughly.

## E.9 Extracting the stated years of experience (E40, E41)

The minimum years of experience are extracted from the text with regular expressions: ranges take the lower bound, the largest of several requirements is used, and statements marked as preferences are not requirements; postings that state no years but accept new graduates or students or state that no experience is required are coded 0; otherwise "not stated".
The registered analyses use the version in e04 (v1). v2 (`scripts/eexp2.py`) changes only experience and targets the misses that E40 found on the development set:

1. Up to 30 characters may separate "X years or more" from "experience" (8 in v1), without crossing a comma, full stop, semicolon or line break; the same for ranges;
2. Typos and omissions such as a missing "years" after a range; "half a year" is coded 0.5 (grouped with 1–2 years in the analyses); "at least X years", "X years (inclusive) or more", "X+ years", "experience + X years" and seniority in years;
3. The upper bound of a range is no longer counted as a separate requirement (v1 also picked up "3 years of work experience" inside "1–3 years of work experience" and then took the maximum);
4. Preference markers are looked for in the whole clause containing the requirement, and include "preferred", "a plus" and similar words; a marker that follows a new item in the clause does not apply to the requirement;
5. Further ways of saying "no experience required", excluding negative phrasings such as "no applicants without experience" or "no new graduates".

Evaluation: after v2 was frozen and registered, 100 postings were drawn at random from the analysis sample excluding the development set (seed 20261113). An AI read every clause containing "year" or an experience-related word, without seeing the extracted values, and judged each posting by a protocol written in advance; 5 postings with truncated text or ambiguous requirements are excluded. Comparing experience bands (0, 1–2, 3–4, 5 or more, not stated):

| | Band accuracy | Recall | Accuracy of extracted values |
|---|---:|---:|---:|
| v1 | 70% | 69% | 83% |
| v2 | 90% | 89% | 97% |

The education requirement (v1 only) was judged blind on the same 100 postings (E42; one posting missing the first items of its requirements is excluded): 98 of 99 are correct.

The judge is an AI that also knew the v2 rules; a manual check is still needed. The reruns with v2 are in `outputs/e41_years_robustness.md`.

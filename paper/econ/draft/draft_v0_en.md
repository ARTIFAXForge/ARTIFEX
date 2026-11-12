# Same Postings, Different Rulers: The Choice of LLM and the Estimated Returns to Seniority in Job Postings

> English draft v0.1, 2026-11-13, translated from the revised Chinese draft `draft_v0.md` (v0.1). Every number is the same as there and can be traced to `outputs/`; run `scripts/e33_check_draft_numbers.py` after editing. Sections 1, 2, 6 and 7 are first drafts written by the AI and must be rewritten by the authors. [Brackets] mark facts still to be confirmed.

## Abstract

A growing body of research uses large language models (LLMs) to turn job postings into variables such as seniority and skill requirements, and then estimates wage premia. We hold the postings and their wages fixed and change only the model that reads them. On 4,298 Chinese job postings, replacing one vendor's model with another's lowers the estimated wage premium of senior positions over junior ones from 0.76 to 0.63 log points and that of intermediate positions from 0.31 to 0.25, while the fit of the regression is unchanged; a small model distilled from the original one reproduces its coefficients. Premia for the presence of skill categories differ by no more than 0.022 log points between the two models, although the measured prevalence of character-related skills differs by 18 percentage points; the coefficient on the number of skills required, however, differs by a factor of two or more, and when seniority is used as a control, switching models also changes the coefficients on required years of experience. The differences in seniority premia arise mainly from where each model draws the boundaries between ordinal categories: once each posting is scored by its position in the model's own ranking, the wage gradient differs by only 3%. On 205 postings sampled with known probabilities and coded by humans who saw no model output, the original model's senior premium is 0.125 higher than the human-based one, but the difference cannot be established statistically, and two human coders agree on seniority for only 73% of postings. We recommend reporting estimates under at least two models, preferring rank-based gradients or facts stated in the text such as required years of experience, and writing the rules for ordinal categories into the prompt. The main tests were registered before the results were seen; the rank-based analysis was added afterwards and is exploratory.

**Keywords**: large language models; text-based measurement; measurement error; job postings; wage premia

**JEL codes**: J31; J24; C81; C55; C18

## 1 Introduction

> [AI first draft for the authors to rewrite. The economic argument and the assessment of the literature are the authors' responsibility.]

Job postings have become a central source for studying labour demand. Researchers use them to examine firms' skill requirements and their relation to wages (Deming and Kahn, 2018), the rise in skill requirements after recessions (Hershbein and Kahn, 2018), and the effects of artificial intelligence on hiring and pay (Acemoglu et al., 2022; Alekseeva et al., 2021). Postings are text and must be turned into variables before they can enter a regression. This step used to rely on keyword dictionaries; it is increasingly handed to large language models, which read a posting and return its seniority level, the skills it requires or the tasks it describes (Hansen et al., 2023; Adrjan et al., 2026; Chen et al., 2026; Chen, Han and Zhang, 2025).

The model is a measuring instrument here, a ruler, and the ruler does not stay fixed. Providers update the model behind a name, research teams upgrade prompts and pipelines, and teams switch to another vendor's model or to a smaller model they distil themselves to save cost. Ludwig, Mullainathan and Rambachan (2026) point out that seemingly innocuous choices, such as which model or which prompt, can produce very different parameter estimates, and that valid inference requires combining model outputs with a small validation sample; Baumann et al. (2025) re-ran annotation tasks from 21 social-science papers and found that changing the model or the prompt leads a considerable share of hypotheses to different conclusions. Yin, Vu and Persico (2026) re-score the AI exposure of occupations with three frontier models and find that individual-level difference-in-differences coefficients vary 2.4-fold across them. For the most common kind of estimate in labour economics, however, the seniority and skill premia in a hedonic wage regression, there is little direct evidence on how much a change of ruler matters and why. Seniority is also a frequent control in other estimates: in Indeed Hiring Lab's analysis of US postings, the advertised pay premium of occupations highly exposed to AI is 5.7% with occupation fixed effects but only 2.4%, and not significant at the 5% level, with occupation-by-seniority fixed effects (Kennedy, 2026). Seniority is also used to split samples: recent studies of generative AI compare how junior and senior postings evolve (Cerina, Nobili and Rosso, 2026). How seniority is measured carries over into such estimates.

Our design is simple: the postings and wages stay fixed and only the ruler changes. On 4,298 Chinese job postings with wages, we let three rulers read every posting, namely the original model, another vendor's model, and a small model distilled from the original one's output, and run the same wage regression with each. Because the postings and the dependent variable are identical, any difference between the coefficients can only come from measurement. We then use a sample drawn with known probabilities and coded blind by humans to compare model-based and human-based estimates. The main tests were registered before the results were seen, and each analysis was run once.

We report five findings. First, switching to another vendor's model lowers the premium of senior-or-above positions over junior ones from 0.76 to 0.63 log points and that of intermediate positions from 0.31 to 0.25, a difference of 17% to 20% in the estimated premia. Second, the usual checks do not reveal this: the two regressions fit almost equally well, and the coefficients have plausible signs and magnitudes under either ruler. Third, the difference arises mainly because the rulers draw the boundaries between levels in different places, not because they rank postings differently: among postings that state three to four years of experience, which the coding protocol assigns to intermediate, one ruler reads 13% as senior and the other 33%; once postings are scored by their position in each ruler's ranking, the wage gradient differs by only 3%. Fourth, human coding is itself a ruler: two coders agree on the level for only 73% of postings, and the difference between model-based and human-based estimates cannot be established on 205 postings. Fifth, estimates differ in their sensitivity: premia for the presence of skill categories differ by no more than 0.022 between the two rulers, the coefficient on the number of skills required differs by a factor of two or more, and the distilled model also reclassifies many postings, but its effects at the two boundaries offset each other and leave the seniority premia almost unchanged. Moreover, when seniority is used as a control, switching rulers carries over to other coefficients: the premium of positions requiring three to four years of experience over those requiring one to two is 0.074 when one ruler's seniority is controlled for and only 0.018 with the other's; even the distilled model, whose own coefficients match the original's, changes the coefficients on experience when used as a control (exploratory).

The paper makes three contributions. First, it offers a clean comparison: with postings and wages fixed, differences in coefficients reflect only the measuring instrument. Existing work mostly compares the classification accuracy of models (Zhu and Hardt, 2026) or compares indices from different models at the level of occupations and tasks (Henseke et al., 2025; Yin et al., 2026). Second, it identifies the boundaries between ordinal categories as the source of the sensitivity of premia to the instrument, and proposes a way of reporting that is much less affected by them (exploratory). Third, while using a small human-coded sample for correction (Egami et al., 2023; Battaglia et al., 2024), it reports the disagreement among human coders and the limits imposed by sample size.

The rest of the paper is organised as follows. Section 2 reviews the literature, Section 3 describes the data and measurement, Section 4 the methods, Section 5 the results, Section 6 discusses implications for empirical work, and Section 7 concludes.

## 2 Literature

> [AI first draft for the authors to rewrite. Every reference has been checked for authors, title and source; its assessment is the authors' responsibility.]

**Skills and wages in job-posting data.** Deming and Kahn (2018) group the skill requirements in US job postings (Burning Glass data) into ten general skills and find positive correlations with pay and firm performance; their classification has been widely adopted since. Hershbein and Kahn (2018) find that skill requirements rose in areas hit harder by the recession. Alekseeva et al. (2021) document the rapid growth of demand for AI skills between 2010 and 2019 and a wage premium for postings that require them; Acemoglu et al. (2022) find that firms more exposed to AI increase related hiring while reducing other hiring. Ao et al. (2023) compare skill-classification methods by how much wage variation they explain in wage regressions. The limits of posting data are also documented: Batra et al. (2023) show that only about 14% of US postings state a wage and that posted wages differ systematically from wages in official (BLS) data. Chinese postings state wages far more often; earlier studies used them to examine gender and age requirements (Kuhn and Shen, 2013; Helleseter et al., 2020), and recent studies use large-scale online posting data to examine the platform economy and the effects of LLMs on labour demand (Li and Huang, 2024; Liao, Guo and Zhao, 2026).

**LLMs as measuring instruments.** The step from posting to variable is increasingly handed to language models. Hansen et al. (2023) fine-tune a language model on about 30,000 human labels to identify remote-work postings, with an accuracy of about 99%; Zhu and Hardt (2026) compare the classification accuracy of LLMs and keyword methods on 986 hand-labelled Danish postings. On Chinese data, Chen et al. (2025) measure exposure to LLMs at the occupation level, Chen et al. (2026) compile a catalogue of requirements and tasks from more than 700 million postings, and Chen, Han and Zhang (2025) use an optimised Chinese-BERT-wwm model to classify listed firms' postings from 2013–2019 into routine and non-routine jobs. Adrjan et al. (2026) use an LLM to analyse millions of postings in six economies in Asia and the Pacific, track requirements for digital and AI skills, and estimate wage premia for digital and non-digital skills. These studies mostly report classification accuracy and rarely ask how much downstream estimates change when the model changes. Henseke et al. (2025) are an exception: they have nine models from three vendors score 1,100 task-occupation cells and build an index for British jobs. The models' rankings are fairly stable (pairwise rank correlations of 0.74 to 0.92) while their levels differ widely; the post-2022 pay gradient is negative under all nine, and the gradient in online vacancies varies across models. This echoes our finding that rulers agree on the ranking but not on where to cut, but their comparison is at the level of tasks and occupations and rests on disagreement among models. Yin, Vu and Persico (2026) also re-score exposure at the occupation level: three frontier models differ 3.6-fold in mean exposure, agree on as few as 57% of cases, give individual-level difference-in-differences coefficients that vary 2.4-fold, and turn county-level estimates from significantly negative to insignificantly positive; they formalise this as non-classical measurement error. Baumann et al. (2025) re-run 37 annotation tasks from 21 social-science papers and find that even with standard practice and the best current models, about 31% of hypotheses reach incorrect conclusions. Yang and Wang (2026) find that models with comparable benchmark accuracy disagree on 16% to 66% of items and that, in re-analyses of published studies in education and political science, switching the annotation model can change estimated treatment effects by more than 80%, sometimes reversing their sign. Messing (2026) shows that conventional standard errors ignore the variance from the choice of judge model and prompt wording and, in his applications, are 53% to 70% smaller than once that variance is included; Camuffo et al. (2026) find that small design choices such as prompt wording and model selection shift annotation outcomes in strategy research by 12 to 85 percentage points.

**Generated variables in regressions.** The methods literature shows that treating machine-learning or LLM predictions as observed variables in a regression biases estimates and makes confidence intervals too narrow (Fong and Tyler, 2021; TeBlunthuis et al., 2024; Battaglia et al., 2024; Ludwig et al., 2026). Corrections follow two broad approaches. One uses a human-coded sample drawn with known probabilities, as in design-based supervised learning (Egami et al., 2023), prediction-powered inference (Angelopoulos et al., 2023) and AI-PI, which combines several models (Duan and Pelger, 2026); the other needs no validation data (Christensen and Hansen, 2026, describe such bias corrections) or relies on instrumental variables (Gillen et al., 2019). Others propose ways to validate annotations when no human benchmark is available (Hansen, 2026). When a categorical variable such as seniority is misclassified, the error is correlated with the true value, that is, it is non-classical, and instrumental-variable estimates are generally inconsistent too (Kane et al., 1999; Black et al., 2000; Haider and Stephens, 2025).

This paper differs from the literature above in three ways: we fix the postings and wages and change only the instrument, which directly measures how much hedonic-regression coefficients move with the instrument, comparing variables read posting by posting on the same postings rather than occupation-level indices; we identify the position of the boundaries between ordinal categories as the source of this sensitivity and propose a way of reporting that is much less affected by it; and we use blind human codes drawn with known probabilities for comparison and correction while reporting the disagreement among the human coders themselves.

## 3 Data and measurement

### 3.1 Postings and wages

The data are Chinese-language job postings [source and collection period to be confirmed]. Each posting has a job title, a work location, an industry, a wage range and a job description. We use postings whose wage can be converted to a monthly figure: the range is given in thousands per month, ten thousands per month or ten thousands per year; annual wages are divided by 12; we take the geometric mean of the lower and upper bound and then its logarithm. Robustness checks use the lower and the upper bound instead.

The sample is formed as follows: 16,937 raw postings, of which 14,311 come from the main source; 14,160 with a wage convertible to a monthly figure; 14,158 that can be matched to an extraction; and **13,444** extracted by the same model with a valid seniority level. The median monthly wage is 7,746 yuan, and the 10th to 90th percentiles are 4,899 to 16,125 yuan. The postings come from 213 cities, 45% of them from Guangzhou, Shenzhen and Shanghai, and from 15 industries.

The minimum education and experience requirements stated in the text are extracted with regular expressions and pass through no model. A pre-check of 100 random postings (each judged by an AI reading the full text) shows that many experience requirements are missed. We improved the experience patterns (v2) to cover the phrasings the pre-check found, froze and registered them, and then evaluated both versions blind on another 100 random postings (the judge did not see the extracted values; 5 postings with truncated text or ambiguous requirements are excluded). The patterns used in the registered analyses (v1) put 70% of postings in the right experience band, extract 69% of the postings that do state years, and are right for 83% of the values they extract; for v2 the figures are 90%, 89% and 97%. A blind check of the education requirement on the same postings finds 98 of 99 correct. All checks were done by an AI; a manual check is pending. The registered analyses keep v1; every analysis that uses experience was rerun with v2 as a robustness check (Sections 5.1, 5.2, 5.5 and 5.7). Because the "not stated" category under v1 contains many postings that do state years, we interpret only the extracted categories and use "not stated" only as a control.

### 3.2 From postings to variables: rulers

An LLM reads each posting with a fixed prompt and output schema and returns a seniority level (intern, junior, intermediate, senior, expert) and a list of skills. We call the combination of model, version, prompt, output schema and validation-and-retry pipeline a **ruler**. Details of the extraction pipeline are in [companion paper, forthcoming].

- **Baseline ruler**: an extraction made in July 2026 with DeepSeek's model, whose output is archived. The provider has since updated the model behind the name, so the archived readings cannot be reproduced.
- **Vendor switch**: GLM-5.3, run through exactly the same July extraction pipeline.
- **Distilled successor**: a small local model (4 billion parameters) trained on the baseline ruler's output. None of the postings in the validation pool or the blind-coded sample were in its training set, so its comparison with the baseline is out of sample.
- **Seven further readings on the blind-coded sample**: the same model name in November (with and without thinking), GLM-4.7, a second run of GLM-5.3, an upgraded extraction pipeline, and two runs with a definition of the levels added to the prompt.

We merge the levels into four: intern, junior, intermediate and senior-or-above. Expert accounts for only 0.3% of postings and is merged into senior.

Skills are grouped into the categories of Deming and Kahn (2018), namely cognitive, social, character, writing, customer service, project management, people management, financial, computer (general office software) and software (programming and specialised software), plus language. The grouping rules look only at skill names, were fixed before the second ruler read the data, and apply equally to every ruler (Appendix C2). A posting "has" a category under a ruler if at least one skill the ruler reads belongs to that category.

### 3.3 Blind human coding

The blind-coded sample consists of 300 postings drawn from a sampling frame by industry strata with known probabilities. Coders saw only the posting, never any model output, and followed a written protocol to assign a level and list skills; "insufficient evidence" was one of the options. Of the 300, 209 carry a wage, and the first coder gave a valid level for **205**; 49 were coded independently by two coders.

The four postings coded as "insufficient evidence" are treated as non-response, and weights are adjusted for the response rate within industry strata.

### 3.4 Three analysis samples

| Sample | Postings | Use |
|---|---:|---|
| Validation pool | 4,298 | Read by all three rulers (baseline, vendor switch, distilled successor), with wages. Paired comparison across rulers |
| Blind-coded sample | 205 | Read by human coders and by ten rulers. Comparison with humans |
| Sampling frame | 715 | Population from which the blind-coded sample was drawn. Demonstration of correction with blind codes |

Neither the validation pool nor the sampling frame is a probability sample of all postings. The comparison across rulers is a paired comparison on the same postings and holds within the pool. The baseline ruler's premia on all 13,444 postings (intermediate +0.320, senior-or-above +0.748) are close to those in the pool (+0.311, +0.759). Appendix F compares the three samples: the validation pool has a somewhat lower median monthly wage (7,071 yuan against 7,746) and a smaller share in the three large cities (40.8% against 45.0%), while the composition of education requirements is similar.

The three rulers read different level distributions in the pool (Table 1).

**Table 1. Share of postings by level under each ruler, validation pool (%)**

| Ruler | Intern | Junior | Intermediate | Senior or above |
|---|---:|---:|---:|---:|
| Baseline (DeepSeek, July archive) | 1.6 | 35.5 | 48.4 | 14.5 |
| Vendor switch (GLM-5.3) | 4.4 | 42.7 | 31.3 | 21.6 |
| Distilled successor | 1.2 | 42.4 | 41.4 | 15.0 |

## 4 Methods

### 4.1 Hedonic wage regressions

For each ruler $m$ we estimate

$$\log w_i = \alpha^m + \sum_{k} \beta_k^m \, L_{ik}^m + \sum_{c} \gamma_c^m \, S_{ic}^m + \mu_{\text{city}} + \lambda_{\text{industry}} + \varepsilon_i^m ,$$

where $L_{ik}^m$ is the level read by ruler $m$ (intern, intermediate, senior-or-above, with junior as the base) and $S_{ic}^m$ indicates whether the posting has a skill of category $c$ under ruler $m$. City and industry come from the original fields of the posting and do not pass through any model. The main specification includes only the levels (M1); M2 adds the 11 skill categories; M3 adds the education and experience requirements extracted from the text. Coefficients are conditional associations, not causal effects.

### 4.2 Paired comparison

Two rulers read the same postings and the dependent variable is identical, so the difference between coefficients, $\hat\beta_k^{m} - \hat\beta_k^{m'}$, reflects only the difference in measurement. Its standard error cannot treat the two regressions as independent samples. We subtract the two regressions' influence functions posting by posting and sum the squares, which gives a robust variance of the difference (Appendix E).

### 4.3 Rank-based gradient

Seniority is an ordinal category. If two rulers rank postings by seniority in much the same order but draw the boundaries in different places, the premia by level will differ while the change in wages along the ranking should be about the same. We therefore convert each ruler's levels into ridit scores (Bross, 1958): the score of a level is the share of postings below it plus half the share at it, a number between 0 and 1. Regressing log wages on the ridit score instead of level dummies gives the difference in log wages between the bottom and the top of the ranking.

### 4.4 Correction with blind codes

Let $z_i$ be the regressors with the human level, $\hat z_i$ the regressors with the model level, $R_i$ an indicator for being blind-coded and $\pi_i$ the inclusion probability. The design-based correction (Egami et al., 2023) solves

$$\sum_i \Big\{ \hat z_i (y_i - \hat z_i'\beta) + \frac{R_i}{\pi_i}\big[ z_i (y_i - z_i'\beta) - \hat z_i (y_i - \hat z_i'\beta) \big] \Big\} = 0 .$$

As long as the inclusion probabilities are known, the estimate targets the coefficients one would obtain with human levels, however accurate the model is; a more accurate model makes it more precise. We report two versions: $\hat z$ uses the model's level directly, or the cross-fitted probability of each human level given the model's level and the stated years of experience.

### 4.5 Registration before analysis

The hashes of the analysis plan, the data files and all scripts were written into an append-only registry and pushed to the code repository before any result was produced. Until then the scripts had only been run on data with wages randomly shuffled. Three tests were registered, two-sided, with the family-wise level controlled at 5% by the Holm method:

- **A1**: in the validation pool, the senior-or-above coefficient in M1, vendor switch minus baseline;
- **A2**: in the validation pool, the intermediate coefficient in M1, vendor switch minus baseline;
- **B1**: in the blind-coded sample, the senior-or-above coefficient, baseline minus human.

We fixed in advance that a difference counts as large if its confidence interval excludes zero and it amounts to at least 10% of the reference coefficient. The decomposition across boundaries and the rank-based analysis in Section 5.2, the comparison of dispersion across ten rulers in Section 5.3, the analysis of skill counts in Section 5.4 and the analysis of controls in Section 5.5 were added after the results above had been seen; they were registered before being run and are exploratory (Appendix A). Clustering by firm, the paired bootstrap, the reruns with the improved experience extraction, dropping one industry at a time and merging intern into junior are robustness checks added afterwards, also registered before being run. Rerunning every registered analysis in a scratch directory reproduces all 36 result files byte for byte against their registered hashes (`scripts/ereproduce.py`).

## 5 Results

### 5.1 Switching vendors changes the seniority premium

**Table 2. Seniority premia: the same postings, three rulers (validation pool, 4,298 postings)**

| Ruler | Intermediate | Senior or above | R² |
|---|---:|---:|---:|
| Baseline (DeepSeek, July archive) | 0.311 (0.012) | 0.759 (0.021) | 0.396 |
| Vendor switch (GLM-5.3) | 0.250 (0.013) | 0.630 (0.017) | 0.394 |
| Distilled successor | 0.309 (0.012) | 0.756 (0.020) | 0.412 |
| Vendor switch − baseline | −0.060 [−0.084, −0.037] | −0.129 [−0.157, −0.101] | |
| Distilled successor − baseline | −0.002 [−0.020, +0.016] | −0.003 [−0.026, +0.020] | |

Notes: The dependent variable is the log monthly wage. Coefficients are relative to junior positions. Robust standard errors in parentheses; 95% confidence intervals of the paired differences in brackets. City and industry fixed effects included.

Under the baseline ruler, senior-or-above positions pay 0.759 log points more than junior ones, about 114%; under another vendor's model, the same postings give 0.630, about 88%. The intermediate premium falls from 0.311 to 0.250. Taking the median monthly wage of postings the baseline ruler reads as junior in the pool (6,000 yuan) as a reference, the two rulers imply senior wages of about 12,800 and 11,300 yuan, a gap of about 1,550 yuan a month. Neither confidence interval of the difference includes zero, both Holm-adjusted p-values are below 0.001, and the differences amount to 17% and 20% of the baseline coefficients, which counts as large by the rule fixed in advance (tests A1 and A2). For comparison, positions whose text requires five years of experience or more pay 0.553 log points more than those requiring one to two years (Section 5.7); the 0.129 caused by switching rulers is about a quarter of that gap.

Two points stand out. First, the two regressions fit equally well (R² 0.396 and 0.394). A researcher using either ruler would obtain a well-fitting regression with plausible signs and magnitudes, and nothing in the regression itself would reveal that another ruler gives a different number. Second, the small model distilled from the baseline ruler's output reproduces the baseline coefficients, although the level distribution it reads differs (Table 1). Figure 1 shows the three rulers' level shares, premia by level and rank-based gradients together.

The result is not sensitive to the specification. Across specifications that add education and experience requirements, use the lower or upper bound of the wage range, drop postings whose text mentions pay figures, use only postings that state (or do not state) years of experience, use only the three largest cities, or add skill categories, the difference ranges from −0.099 to −0.143 for senior-or-above and from −0.037 to −0.073 for intermediate, and no confidence interval includes zero (Appendix B).

The robustness checks added afterwards point the same way. Clustering standard errors by firm leaves the intervals almost unchanged ([−0.158, −0.100] and [−0.084, −0.037]); the 4,298 postings come from 4,164 firms, and no two of them have the same text. A paired bootstrap over postings with 2,000 replications gives [−0.157, −0.104] and [−0.085, −0.037]. Rerunning the three specifications that involve experience (adding education and experience, only postings that state years, only postings that do not) with the improved extraction (v2) gives senior-or-above differences of −0.099, −0.127 and −0.123 and intermediate differences of −0.032, −0.074 and −0.041, all with intervals excluding zero (last three rows of Appendix B). Dropping one industry at a time (15 runs) leaves the senior-or-above difference between −0.133 and −0.124 and the intermediate difference between −0.068 and −0.054, all with intervals excluding zero. The vendor switch reads more postings as intern (4.4% against 1.6%); merging intern into the junior base group gives −0.121 [−0.148, −0.093] for senior-or-above and −0.052 [−0.074, −0.030] for intermediate.

### 5.2 The difference comes from the boundaries, not the ranking

The second vendor's model draws both junior and senior-or-above more widely: junior rises from 35.5% to 42.7% of postings, senior-or-above from 14.5% to 21.6%, and intermediate falls from 48.4% to 31.3% (Table 1). The reclassified postings sit, in terms of wages, between the adjacent levels (Table 3).

**Table 3. Postings the baseline ruler reads as intermediate: their level under the vendor switch**

| Level under the vendor switch | Postings | Mean log wage |
|---|---:|---:|
| Junior | 509 | 8.899 |
| Intermediate | 1,188 | 9.033 |
| Senior or above | 375 | 9.236 |

Notes: Another six are read as intern. For reference, the 1,306 postings both rulers read as junior have a mean of 8.726, and the 553 both read as senior-or-above have 9.546.

The years of experience stated in the text provide a direct comparison (Figure 4). Of the 516 postings that state three to four years, the baseline ruler reads 13% as senior-or-above and the vendor switch 33%; of the 310 that state five years or more, 76% and 93%; of the 773 that state one to two years, 49% and 37% are read as intermediate. Among the 88 blind-coded postings that state years, human coders read 94% of those stating one to two years as junior, while the baseline ruler reads 46% of them as intermediate. Taking the year rule written in the coding protocol as a reference (new graduates or one to two years: junior; three to four years: intermediate; five to seven years: senior), the baseline ruler reads upwards at the one-to-two-year boundary and the vendor switch reads upwards at the three-to-four-year boundary: each departs from the rule at a different boundary. Rerunning with the improved experience extraction (v2, Section 3.1) leaves the pattern unchanged: of the 662 postings that state three to four years, the baseline ruler reads 13% as senior-or-above and the vendor switch 36%; of the 1,034 that state one to two years, 50% and 38% are read as intermediate.

In other words, the two rulers largely agree on which postings are more senior and differ on where to cut. The 509 postings moved into junior earn more than the original junior positions and raise the base group; the 375 moved into senior-or-above earn less than the original senior positions and lower that group. Squeezed from both ends, the premia shrink.

We can separate the roles of the two boundaries (exploratory, Table 3b). Starting from the baseline ruler's levels, we take over either only the new ruler's reclassifications among intern, junior and intermediate, or only its reclassifications into and out of senior-or-above, and compute the premia each time. Under the vendor switch both boundaries work in the same direction: of the 0.129 fall in the senior-or-above premium, the upper boundary accounts for 0.079 (about three fifths) and the lower boundary for 0.050 (about two fifths); of the 0.060 fall in the intermediate premium, the upper boundary accounts for 0.036 and the lower for 0.020.

**Table 3b. Decomposing the difference in premia (validation pool, starting from the baseline ruler)**

| New ruler | Component | Change in intermediate premium | Change in senior-or-above premium |
|---|---|---|---|
| Vendor switch | Lower boundary only (747 postings reclassified) | −0.020 [−0.041, −0.0004] | −0.050 [−0.062, −0.038] |
| | Upper boundary only (446 postings reclassified) | −0.036 [−0.045, −0.026] | −0.079 [−0.104, −0.055] |
| | Total | −0.060 [−0.085, −0.037] | −0.129 [−0.157, −0.104] |
| Distilled successor | Lower boundary only (444 postings reclassified) | +0.009 [−0.009, +0.025] | −0.018 [−0.028, −0.008] |
| | Upper boundary only (199 postings reclassified) | −0.009 [−0.016, −0.003] | +0.015 [−0.005, +0.035] |
| | Total | −0.002 [−0.021, +0.016] | −0.003 [−0.026, +0.020] |

Notes: 95% intervals from a paired bootstrap over postings (2,000 replications). The difference between the total and the sum of the two components is the interaction, at most 0.004.

The distilled model also reclassifies many postings, but its effects at the two boundaries go in opposite directions and are of similar size, so they cancel out: taking over only its reclassifications at the lower boundary lowers the senior-or-above premium by 0.018, taking over only those at the upper boundary raises it by 0.015, and together they change it by −0.003. It reclassifies as junior 345 postings that the baseline ruler reads as intermediate; their mean log wage of 8.865 lies between the junior and intermediate means, so the means of both groups rise together and the lower boundary barely affects the intermediate premium (+0.009). Its level distribution differs from the baseline while its coefficients do not (Tables 1 and 2) because the two effects offset each other.

If this explanation holds, the gradient along the ranking should be roughly the same across rulers (provided the rulers rank postings in much the same order and wages are roughly linear in the ranking; the rank correlation between the two rulers' levels is 0.78). The results are consistent with this (exploratory): from the bottom to the top of the ranking, log wages differ by 0.934 (standard error 0.023) under the baseline ruler and by 0.908 (0.023) under the vendor switch, a difference of −0.026 with a 95% confidence interval of [−0.056, +0.003], or 3%. The per-level slope, by contrast, differs by 17%.

A simple simulation illustrates the mechanism (Figure 5, synthetic data, Appendix E.8). Each posting has a latent seniority, wages rise linearly in it, and each ruler reads seniority plus its own reading error (the correlation between two rulers' readings is set to 0.8, close to the rank correlation of 0.78 in the real data) and cuts it into four levels at its own shares. We calibrate a single number so that the senior-or-above premium under the baseline cut equals the real 0.76; cutting at the vendor switch's shares then gives a simulated premium of 0.625 against the real 0.630, the intermediate premium also shrinks by about 17%, and the rank-based gradient changes by only 1.5%. Moving only the boundary between junior and intermediate leaves the intermediate premium almost unchanged, in line with the distilled model's lower boundary in Table 3b; the simulated senior-or-above premium for the distilled model (0.730) is somewhat below the real value (0.756) because the simulation lacks its opposite reclassifications at the upper boundary, so this simple model is only illustrative.

### 5.3 Comparison with blind human coding

**Table 4. Blind-coded sample: humans and models (weighted)**

| Ruler | Agreement with humans | Intermediate | Senior or above | Senior or above: difference from humans | Rank-based gradient |
|---|---:|---:|---:|---|---:|
| Blind human coding | — | 0.360 (0.090) | 0.611 (0.097) | — | 1.090 |
| Baseline (DeepSeek, July archive) | 0.685 | 0.384 (0.071) | 0.735 (0.110) | +0.124 [−0.035, +0.284] | 1.090 |
| Same name, November | 0.739 | 0.368 (0.074) | 0.599 (0.094) | −0.011 [−0.140, +0.117] | 1.013 |
| Same name, November, no thinking | 0.759 | 0.360 (0.083) | 0.672 (0.108) | +0.062 [−0.090, +0.214] | 1.129 |
| GLM-4.7 | 0.675 | 0.359 (0.087) | 0.659 (0.105) | +0.049 [−0.155, +0.253] | 1.166 |
| GLM-5.3, run 1 | 0.670 | 0.326 (0.075) | 0.685 (0.098) | +0.075 [−0.098, +0.247] | 1.103 |
| GLM-5.3, run 2 | 0.660 | 0.341 (0.073) | 0.637 (0.100) | +0.026 [−0.136, +0.188] | 1.079 |
| GLM-5.3, new pipeline | 0.704 | 0.257 (0.079) | 0.584 (0.097) | −0.027 [−0.182, +0.128] | 1.016 |
| GLM-5.3, level definition | 0.872 | 0.288 (0.090) | 0.620 (0.090) | +0.010 [−0.091, +0.111] | 1.026 |
| GLM-4.7, level definition | 0.675 | 0.356 (0.093) | 0.568 (0.080) | −0.043 [−0.192, +0.106] | 1.116 |
| Distilled successor | 0.744 | 0.369 (0.073) | 0.648 (0.105) | +0.037 [−0.109, +0.183] | 1.086 |

Notes: The 203 postings that every ruler reads. Industry fixed effects and city groups included. Registered test B1 uses all 205 postings and gives +0.125 [−0.034, +0.284].

On all 205 blind-coded postings, the baseline ruler's senior-or-above premium exceeds the one based on human levels by 0.125 log points, 20% of the human coefficient, in the expected direction; but the 95% confidence interval is [−0.034, +0.284], p = 0.124, and equality cannot be rejected (test B1). From the standard error of the paired difference, detecting a difference of 0.125 with 80% power would require about 680 blind-coded postings. We therefore draw no conclusion on whether the model-based estimate is biased relative to human coding.

Three facts help to read this result. First, human coding is not an error-free standard. Among the 41 postings coded independently by two coders who both gave a valid level, they agree on 73% (κ = 0.54), the same range as the agreement between models and humans (66% to 76%). Second, once the rules for the levels are written into the prompt, GLM-5.3's agreement with humans rises to 87%, and its senior-or-above coefficient differs from the human one by only 0.010, with the narrowest confidence interval. But the rule added to the prompt is the very year rule in the coding protocol, so when model and humans follow the same rule, high agreement is to be expected; this shows that written rules can align rulers with one another, not that this model is more accurate in itself. Rules also have to be followed to help: with the same definition added, GLM-4.7's agreement with humans does not change (67.5% in both cases). Third, two runs of the same model also give different coefficients (senior-or-above differs by −0.049, confidence interval [−0.167, +0.070]); at a scale of 200 postings, differences between rulers cannot be separated from this random variation.

Posting-level agreement and differences in coefficients are not the same thing (sample of Table 4). Two runs of the same model agree on the level for only 78.8% of postings (κ = 0.69), barely more than two human coders (73.2%); but the two runs read similar level distributions (intermediate 35.0% and 38.9%, senior-or-above 21.7% in both), so their disagreements have no clear direction. The distilled successor agrees with the baseline on 82.8%, the vendor switch on only 70.9%. What determines whether coefficients shift systematically is whether disagreements have a direction, not how many there are.

Across the ten rulers, the senior-or-above premium ranges from 0.568 to 0.735, while the rank-based gradient ranges from 1.013 to 1.166, against 1.090 for humans. Measured as the standard deviation across the ten rulers divided by the human value, the dispersion is 11.1% for the intermediate premium, 8.3% for the senior-or-above premium and 4.7% for the rank-based gradient (exploratory). That the gradient is more stable than the intermediate premium is supported by the bootstrap (difference 6.4 percentage points, 95% interval [0.9, 30.4]); that it is more stable than the senior-or-above premium does not meet the criterion fixed in advance (3.6 percentage points, [−0.8, 11.6]). Figure 2 plots each of the ten rulers relative to the human-based estimates.

### 5.4 Skills: presence premia differ little, counts differ a lot

**Table 5. Premia of the main skill categories (validation pool, M2)**

| Category | Baseline | Vendor switch | Difference | p |
|---|---:|---:|---:|---:|
| Cognitive | 0.023 (0.017) | 0.018 (0.016) | −0.005 | 0.731 |
| Social | 0.014 (0.014) | −0.004 (0.014) | −0.019 | 0.085 |
| Character | −0.022 (0.012) | −0.030 (0.012) | −0.007 | 0.571 |
| Computer (office software) | −0.116 (0.012) | −0.112 (0.012) | +0.004 | 0.590 |
| Software (programming) | −0.018 (0.016) | 0.004 (0.015) | +0.022 | 0.024 |

Notes: p-values not adjusted for multiple testing. All 11 categories are in Appendix C.

The two rulers read very different skill prevalences: the character category falls from 54.2% to 35.9% of postings. Yet the premia of the skill categories change little in absolute terms; among the five main categories the largest difference is 0.022. This has to be read against the small size of the coefficients themselves: except for computer skills (about −0.11), the category premia lie within ±0.03 and are mostly insignificant; relative to coefficients this small, the differences are not small, and the social coefficient even changes sign from +0.014 to −0.004. We expected in advance that judgement-based categories (social, character) would differ more between rulers than categories copied from the text (office software, specialised software). This expectation is not supported: the mean absolute difference is 0.013 in both groups, a difference of 0.000 with a bootstrap 95% interval of [−0.014, +0.016].

Count variables behave differently (exploratory). Many studies measure the skill intensity of a job by the number of skills a posting requires. After the vendor switch, the average number of skills read per posting falls from 9.24 to 6.93, and its standard deviation from 4.78 to 2.49. Adding the number of skills to M1, each additional skill is associated with 0.0027 log points higher wages under the baseline ruler and 0.0112 under the vendor switch, a difference of +0.0085 with a 95% interval of [+0.0042, +0.0127]. Standardised within each ruler, one standard deviation corresponds to 0.013 and 0.028, still a factor of two, and the interval of the difference, [+0.003, +0.027], excludes zero. The distilled successor does not differ clearly from the baseline. In short, whether a category is present is not very sensitive to the ruler; how many skills are listed is very sensitive.

### 5.5 Seniority as a control: switching rulers carries over to other coefficients

In many studies seniority is only a control and the coefficients of interest are others, as in the Hiring Lab example in Section 1. We take as the variables of interest the education and experience requirements stated in the text, which are extracted with regular expressions and pass through no model, and compare the three rulers in regressions that control for seniority, city and industry (exploratory, Table 6).

**Table 6. Coefficients on education and experience requirements when controlling for seniority (validation pool)**

| Variable | No seniority control | Baseline ruler's seniority | Vendor switch's seniority | Distilled successor's seniority |
|---|---:|---:|---:|---:|
| Bachelor's degree (vs. vocational college) | 0.235 | 0.159 | 0.168 | 0.154 |
| Master's or above (vs. vocational college) | 0.465 | 0.296 | 0.298 | 0.263 |
| 3–4 years of experience (vs. 1–2) | 0.219 | 0.074 | 0.018 | 0.043 |
| 5 years or more (vs. 1–2) | 0.481 | 0.091 | 0.083 | 0.038 |

Notes: The other categories of education and experience (including "not stated") and city and industry fixed effects are also included. Education and experience are extracted with regular expressions (v1, Section 3.1); v1 misses about three in ten stated experience requirements, so the "not stated" category contains postings that do state years, and the table lists only extracted categories. Full table in `outputs/e39_control_propagation.md`; the rerun with the improved extraction (v2) is in `outputs/e41_years_robustness.md`.

The education coefficients change little: controlling for any of the three rulers' seniority, the premium of a bachelor's degree over vocational college lies between 0.154 and 0.168; no education category differs across rulers by more than 0.035, and only single categories sit near the "affected" threshold (high school or below under the vendor switch with v1; master's or above under the distilled model with the improved extraction). The experience coefficients, by contrast, are very sensitive to the ruler. Controlling for the baseline ruler's seniority, positions requiring three to four years pay 0.074 more than those requiring one to two; controlling for the vendor switch's seniority instead, only 0.018, a difference of −0.056 with a 95% interval of [−0.078, −0.035]. The reason is the one in Section 5.2: the vendor switch reads a third of the postings stating three to four years as senior, so its seniority variable absorbs more of the information in the years. The distilled successor carries over too: its own seniority premia are almost identical to the baseline's, but controlling for its seniority lowers the coefficient on five years or more from 0.091 to 0.038 (difference −0.052, interval [−0.082, −0.023]). A new ruler that matches the old one in its own coefficients can still change other conclusions when it is used as a control. With the improved experience extraction (v2) both differences are essentially unchanged: −0.060 with an interval of [−0.080, −0.040] for three to four years under the vendor switch, and −0.053 with [−0.086, −0.021] for five years or more under the distilled model.

### 5.6 Correction with a small blind-coded sample

**Table 7. Senior-or-above premium in the sampling frame, before and after correction (715 postings, 205 of them blind-coded)**

| Ruler | Uncorrected | Corrected |
|---|---:|---:|
| Baseline (DeepSeek, July archive) | 0.916 (0.060) | 0.766 (0.085) |
| Vendor switch (GLM-5.3) | 0.711 (0.047) | 0.682 (0.088) |
| Distilled successor | 0.810 (0.058) | 0.765 (0.085) |
| Range across the three rulers | 0.205 | 0.084 |
| Blind codes only | 0.611 (0.098) | |

Notes: Corrected with the cross-fitted design-based moment correction. Descriptive; no tests.

Uncorrected, the three rulers' estimates differ by 0.205; corrected with the same 205 blind codes, by 0.084. The correction targets the coefficient one would obtain with human levels within the sampling frame, so corrected estimates should move towards the estimate from blind codes alone; after correction the three rulers give 0.682 to 0.766, above the 0.611 from blind codes alone by about one to one and a half standard errors, within sampling error. The corrected standard errors (about 0.085) are slightly smaller than with blind codes only (0.098). For the intermediate level the range falls from 0.076 to 0.036. The sampling frame is not a random subset of all postings, so this section only shows that the method is feasible and does not generalise the values to all postings. Figure 3 shows the estimates before and after correction.

### 5.7 A reference that does not depend on any model

Among the 1,810 postings that state a minimum number of years of experience, positions requiring three to four years pay 0.255 log points more than those requiring one to two years, positions requiring five years or more pay 0.553 more, and positions open to new graduates or without an experience requirement pay 0.135 less. This gradient does not pass through any model. The rulers also map levels to years differently: among senior-or-above postings that state years, the average requirement is 4.72 years under the baseline ruler and 4.36 years under the vendor switch. Years are extracted with regular expressions (Section 3.1); only postings with an extracted value are used here. With the improved extraction (v2) the number of postings stating years rises to 2,356 and the gradient barely moves: +0.261 for three to four years, +0.584 for five or more, −0.136 for new graduates or no requirement; among senior-or-above postings that state years, the average requirement is 4.76 years under the baseline ruler and 4.34 under the vendor switch.

## 6 Discussion and recommendations

> [AI first draft for the authors to rewrite.]

These results have four implications for empirical work that uses LLMs for text-based measurement.

**First, the choice of ruler is a researcher degree of freedom that should be reported.** On our data, two vendors' models give seniority premia that differ by 17% to 20%, and a researcher using only one ruler has no way of knowing this. An update of the model behind the same name, or an upgrade of the pipeline, amounts to a change of ruler. The choice of ruler also carries over through controls: with seniority as a control, the coefficients on required experience differ by a factor of more than three across rulers, while those on required education change little. Comparisons by seniority are affected as well: after the vendor switch, the share of junior postings in the pool rises from 35.5% to 42.7% and that of senior-or-above postings from 14.5% to 21.6%. We recommend reporting the main coefficients under at least two rulers; where this is not possible, reporting the model version, prompt and date of the run, and archiving the readings.

**Second, premia for ordinal categories cannot be compared directly across rulers or across studies.** How much more senior positions pay than junior ones depends on where the line between senior and junior is drawn, and different models and different coders draw it in different places. The wage gradient along the ranking of postings is much less affected by where the lines are drawn and differs from the baseline ruler's by only 2% to 3% under the other two rulers; it requires that the rulers rank postings in much the same order. Facts stated in the text, such as required years of experience, are another reference that does not depend on judgement. But such variables also have to be extracted: our regular expressions recover only 69% of stated experience requirements in a blind check, 89% after improvement, so the quality of the extraction should be checked before use. Count variables call for particular care: after the vendor switch the number of skills read per posting falls from 9.2 to 6.9, the coefficient on the number of skills quadruples, and it still differs by a factor of two after standardising within each ruler.

**Third, write the rules into the prompt and check them against blind codes.** After adding to the prompt the same year rule used in the coding protocol, the model's agreement with humans rises from 67% to 87%; but another model's agreement does not change when the same rule is added. Rules help only if they are followed, so prompts with written rules still need to be checked. Human codes used for checking should be drawn with known probabilities, and coders should not see model output; agreement among coders should be reported as well, since human coding is not free of disagreement. On our sample, confirming a difference of 0.125 log points with 80% power would require about 680 blind-coded postings. Judges should not see the values being checked either: when we first checked the experience extraction while seeing the extracted values, about 98% of the extracted years looked right; judged blind on another set of postings, only 83% were (Fisher exact test, p = 0.03). The two sets differ, so not all of this gap need come from seeing the values, but the blind figure is the more credible one.

**Fourth, neither goodness of fit nor agreement with another model can tell a good ruler from a bad one.** Two rulers that give different premia fit equally well. Posting-level agreement does not help either: two runs of the same model agree on only 79% of postings and their coefficients differ only randomly, whereas the vendor switch agrees on 71% and its coefficients shift systematically. What matters is whether disagreements have a direction. The distilled model's coefficients match the original's because its reclassifications at the two boundaries offset each other, which does not show that the original model's lines are drawn correctly.

These conclusions have a limited scope. The large-sample evidence comes from a single pair of models; the other rulers have readings for only about 200 postings, and at that scale differences between rulers cannot be separated from the random variation between two runs of the same model. The premia for skill categories are small in our data to begin with, so the finding that presence premia change little may not carry over to settings where these premia are large.

## 7 Conclusion and limitations

> [AI first draft for the authors to rewrite.]

Measuring job characteristics from postings with large language models has become common practice in labour economics. We show that, with postings and wages held fixed, switching to another vendor's model changes the estimated seniority premium by nearly a fifth, and that this change comes mainly from differences in the boundaries between ordinal categories; count variables such as the number of skills are more sensitive still, while the presence of skill categories is less so. Rank-based wage gradients, facts stated in the text and prompts with written rules can mitigate the problem; small human-coded samples drawn with known probabilities can be used for checking and correction, but they need to be large enough.

The paper has the following limitations. Wages are posted ranges, not realised wages. The sample comes from one point in time, is concentrated in three large cities and is not a probability sample of all postings. The large-sample evidence on switching rulers comes from a single pair of models, and there is no repeated run of the same model on the large sample. The comparison with humans covers only 205 postings, too few to tell whether the model-based estimate is biased. The experience extraction used in the registered analyses (v1) recovers only 69% of stated requirements in a blind check; rerunning the analyses that use experience with an improved extraction (v2) leaves the conclusions unchanged, with only single education categories moving across the "affected" threshold. All these checks were done by an AI that also knew the v2 rules; a manual check is still needed. The decomposition across boundaries, the rank-based analysis, the comparison of dispersion across ten rulers, the analysis of skill counts and the analysis of controls were added after the main results had been seen and are exploratory; clustering by firm, the paired bootstrap, the reruns with the improved experience extraction, dropping one industry at a time and merging intern into junior are robustness checks added afterwards.

**Data and code.** The analysis code, the registry and all aggregate results are in the paper's code repository [to be replaced by a public archive at submission]; `scripts/ereproduce.py` reproduces every registered result byte for byte. The posting texts and the posting-level readings are subject to the terms of the data source [to be confirmed] and are not released with the paper; aggregate results, hashes and the scripts needed for reproduction can be provided.

## Appendices

- A Registration timeline: `draft/appendix_A_registration_en.md` (Chinese version: `appendix_A_registration.md`)
- B Robustness, C all 11 skill categories, D the ten rulers: `draft/appendix_BCD_tables_en.md` (Chinese version: `appendix_BCD_tables.md`)
- C2 Rules for grouping skills: `draft/appendix_C2_skill_rules_en.md` (Chinese keywords with English glosses; Chinese version: `appendix_C2_skill_rules.md`)
- E Estimators and variances, including the simulation (E.8) and the extraction of stated experience (E.9): `draft/appendix_E_methods_en.md` (Chinese version: `appendix_E_methods.md`)
- F Descriptive statistics of the three samples: `draft/appendix_F_descriptives_en.md` (Chinese version: `appendix_F_descriptives.md`)
- Appendices A–F in one Word file: `draft/appendices_en.docx`
- Figures 1–5 in English: `figures/*_en.png` / `.pdf`

## References (to be completed)

See `draft/references.md`: every entry has been checked against its original page. Chinese-language references are listed there with their Chinese titles; their English journal titles are still to be checked.

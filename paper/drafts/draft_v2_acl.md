# Draft v2: ACL long-paper first draft (for internal review; not for circulation)

> **给审稿的你（中文说明）**：2026-11-03 按 19 号文档第三节的清单，把 v1（`draft_v1_reframed.md`，原样保留）重写成会议版初稿。
> - **改了什么**：题目和摘要改成通用问题（大模型标注换了尺子）；方法前置到第 2 节，写成「换尺子审计流程」算法框；结果按论点排（换尺子造假变化 → 动在哪 → 桥接压得住 → 同源的假安心）；正文一张登记结果总表，分主要主张和次级预测；建议压成讨论一段，清单放附录 C；总览图挪到引言当图 1。
> - **新加的结果**：魔搭 A（GoEmotions：A1、A2、A3 都成立）、B（英文补定义：D1 成立、D2 不成立）、C（Qwen3.5-9B 停在试跑，写进局限）。
> - **数字来源**：全部抄自 `artifacts/` 的结果文件和 v1。新加的五条参考文献（GoEmotions、Benjamini–Hochberg、vLLM、Qwen2.5、Qwen3）还没逐条核实。
> - **还没做**：换成 ACL LaTeX 模板后数页数（正文约 5,900 词，估计接近 8 页）；图 1 要重画（加英文补定义两行）；附录 A 的登记时间线表；作者栏最后定。

> Working title: *When the Ruler Changes: Instrument Switches in LLM Annotation Manufacture Spurious Change, and a Gold-Free Bridge*

---

## Abstract

Studies that use large language models (LLMs) as annotators increasingly compare their readings across time, yet the annotator itself keeps changing: hosted models are updated under the same name, extraction pipelines are upgraded, and teams move to cheaper or open models. We ask whether a series survives such an instrument switch. In pre-registered, one-look analyses of job postings in Chinese and English and of the GoEmotions benchmark, every switch we examine shifts the measured prevalence of many labels on identical texts, while two runs of one model shift none: 173 of 200 skills for a vendor switch, 13 of 39 for a silent same-name update, 20 of 44 for a pipeline upgrade with the model fixed, and 26 of 28 emotions for an open-weight upgrade whose accuracy against human labels is unchanged. A naive comparison across a switch reports false change in every placebo split, and more of it as windows grow. The large shifts fall on constructs that call for judgment, on which human annotators also disagree. We turn these checks into a switch audit and propose a design-based bridge that re-annotates a random subsample of the old window with the new model. It needs neither gold labels nor independent errors, and it keeps false change at or below 7% of placebo splits on every dataset we test.

---

## 1 Introduction

LLMs have become measurement instruments. Social scientists use them to code text for downstream regressions (Egami et al., 2023; Ludwig, Mullainathan & Rambachan, 2025), and labor economists use them to turn hundreds of millions of job postings into monthly skill indicators (Chen et al., 2026; Rony, 2026; De Santo et al., 2026). Many such uses are longitudinal: the substantive claim is a difference between windows. A difference needs a *constant* instrument rather than a *correct* one; a fixed annotator with stable errors measures change consistently even if its levels are off.

Instruments do not stay constant. The model that labeled our corpus in July 2026, `deepseek-v4-flash`, has been retired, but its name still works: the provider's change log records three changes of the model behind it by mid-October (DeepSeek, 2026), and no reply signals anything. Pipelines change too, as prompts gain taxonomies and schemas gain repair steps, and teams switch deliberately to cheaper distilled models or to open weights. A series that spans years will span several instruments. We ask: **when the instrument changes between two windows, can we still tell whether the measured quantity changed, and which indicators can we trust?**

We answer with a pre-registered measurement study. The main setting is skill extraction from 16,935 Chinese job postings, where an archived extraction forms the old window and a 4,774-posting pool is held out for confirmatory tests. We replicate on three English posting datasets and on a standard NLP annotation task, GoEmotions (Demszky et al., 2020). We examine six kinds of switch: a change of vendor, distillation into a small local model, a same-vendor version upgrade, a silent update behind an unchanged model name, an upgrade of the extraction pipeline with the model fixed, and an open-weight upgrade run with fixed weights. Figure 1 summarizes the category-level shifts. Every analysis plan was hashed before the new instrument read the data, each confirmatory analysis was run once, and Table 1 lists every registered test, including those that failed.

**Figure 1.** *Category-level shifts caused by the instrument alone (new minus old share of postings with at least one skill in the category, percentage points) for every skill comparison on shared postings: the Chinese pool and test set, and English SkillSpan, NYC Jobs and USAJOBS. Filled: significant (paired McNemar test, BH within the row); hollow: not significant; grey rows: the same model run twice. Named software never moves by more than 1.7 points; social and character skills move in most comparisons, in either direction. [`figures/fig7_category_shifts.pdf`]*

Our contributions are three:

1. **Switches manufacture change; reruns do not.** On identical texts, where the truth cannot differ, every switch shifts many labels, whereas two runs of one model shift none (Table 2). Several findings concern the models themselves: a silent same-name update moves more skills than a change of vendor, upgrading our own pipeline moves more than any model switch, and two open-weight models with the same accuracy against human labels disagree on the prevalence of 26 of 28 emotions. A naive comparison across a switch reports false change in every placebo split, and more of it as windows grow (§4).
2. **The change concentrates in judgment-dependent constructs.** Small shifts are everywhere, but the large ones fall on constructs whose application requires judgment: character traits and seniority among skills, neighboring negative emotions in GoEmotions. The categories human annotators disagree on are the ones instruments disagree on (Spearman 0.82 across skill categories, 0.64 across emotions), a verbatim-rate screen computed before a switch partly predicts which labels will move, and a definition in the prompt narrows a gap only as far as the model obeys it (§5).
3. **A switch audit and a gold-free bridge.** We combine rerun baselines, placebo splits, fragility screens and a design-based bridge into a task-independent audit (Algorithm 1). The bridge re-annotates a random subsample of the old window with the new instrument, needs neither gold labels nor independent errors, comes with a closed-form rule for its size, and controls false change in placebo tests on real data in all four datasets where we run them (§2, §6). Related instruments are no shortcut: a distilled successor that reproduces its teacher on a 300-posting audit fails at scale (§7).

---

## 2 Problem and method

**Setting.** Window W1 was annotated by the old instrument A, whose readings are archived; A may no longer be available. Window W2 is annotated by the new instrument B. For each label (a skill, a category, an emotion) the quantity of interest is its prevalence, the share of texts to which it applies. An *instrument* is everything between the text and the label: weights, served version, prompt and schema, decoding, and the validation-and-retry pipeline.

**Why naive comparison must fail.** Let p_w be a label's true prevalence in window w, and let instrument m report a present label with probability s_m and an absent one with probability f_m, so its expected reading is q_{m,w} = f_m + (s_m − f_m) p_w. If A reads W1 and B reads W2, the expected difference under no true change is (f_A − f_B) + (s_A − s_B − f_A + f_B) p, which vanishes only if the instruments coincide. This is differential misclassification (Bross, 1954; Copeland et al., 1977). The bias does not shrink with sample size while the test statistic grows with √n, so every label whose readings differ eventually becomes a "significant change". Without a gold standard (§4.1), the remedy cannot be to correct both instruments toward the truth; it must put both windows on one instrument's scale.

**The bridge.** Draw a simple random sample S of n texts from W1 (N_1 texts) and annotate it with B. For each label, estimate what B would read on all of W1 by the two-phase regression estimator (Neyman, 1938; Cochran, 1977)

  θ̂ = B̄_S + β̂ (Ā_{W1} − Ā_S),  β̂ = cov_S(A, B) / var_S(A),

which is the power-tuned prediction-powered estimator (PPI++; Angelopoulos, Duchi & Zrnic, 2023) with the new instrument, rather than human labels, as the target. We compare θ̂ with B's reading of W2 by a z statistic with variance σ̂²[(1 − ρ̂²)/n + ρ̂²/N_1] + σ̂²/N_2 and control the false discovery rate across labels (Benjamini & Hochberg, 1995). Labels seen fewer than ten times in S are compared by Fisher's exact test between B's counts in S and in W2, which keeps emerging labels testable. The bridge assumes only that S is a probability sample, which the analyst controls, and that B's error rates are the same in both windows, the assumption of any same-instrument comparison. It does not assume few false positives, stable errors of A, independence between instruments or human labels; for fixed β it is design-unbiased for B's reading of W1.

**How much to re-annotate.** Relative to re-annotating all of W1, the bridge inflates the variance by at most a factor 1 + ε when n/N_1 ≥ (1 − ρ²)/(1 + ε − ρ²), where ρ is the text-level correlation between the two instruments' readings of a label. A bridge of fraction f is worth an effective fraction e(f) = 1/(ρ² + (1 − ρ²)/f) of a full re-annotation.

**Algorithm 1: Switch audit.** *Input:* A's archived readings of W1; the new instrument B; optionally a small doubly annotated sample.

1. *Rerun baseline.* Annotate a calibration set twice with B and test every label for a rate difference (exact McNemar, BH). This is the noise floor; in all our data it is zero labels.
2. *Switch effect.* Compare B's readings of the calibration set with A's archived readings of the same texts, and the number of shifted labels with the rerun baseline (one-sided Fisher). The bridge sample S can serve as the calibration set.
3. *Placebo split.* Split W1 at random into two pseudo-windows, read one with A and the other with B, and count the changes the production test reports; repeat. Every reported change is false.
4. *Fragility screens.* Rank labels by their verbatim rate under A (the share of A's mentions copied verbatim from the text) and, where a doubly annotated sample exists, by human agreement; expect low-ranked labels to move.
5. *Bridge.* Size f by the rule above for the fragile labels and compare the windows on B's scale.

*Output:* per-label switch effects, a list of fragile labels, and a bridged comparison.

**Pre-registration.** For every confirmatory test, the analysis plan, scripts and launch files were hashed (SHA-256, timestamped) into an append-only log before the new instrument read the data; amendments were logged the same way before the analyses they govern. Each text gets at most two attempts, and analyses count only successes within them. Each confirmatory analysis was run once, by scripts that refuse incomplete data, and no prompt or parameter was tuned after a result had been seen. Tests added after related results had been seen are marked post hoc (Table 1).

---

## 3 Data and instruments

**Chinese job postings.** We collected 30,045 Chinese job postings, deduplicated them and balanced them across 17 industries, leaving 16,935. In July 2026 they were extracted with prompt and schema 1.2.0, 16,149 by `deepseek-v4-flash`; we use only these. A blind test set of 300 postings, stratified by industry and unseen by the distilled model, was annotated without any model output on screen following a written protocol; 67 were annotated independently by two annotators. A validation pool of 4,774 postings in a fixed random order is reserved for the registered tests. For pool analyses we froze the 200 most frequent skills from the archive alone and assigned each to a category following Deming & Kahn (2018): social, character, cognitive, computer, software and others.

**English job postings.** SkillSpan (263 postings with expert span annotations; Zhang et al., 2022), NYC Jobs (1,315 New York City government postings, mostly from September and October 2026) and USAJOBS (500 federal postings each from March 2025 and March 2026).

**GoEmotions.** From the raw release (Demszky et al., 2020) we drew 10,000 Reddit comments with at least two valid ratings, in the order of a salted hash. Annotation is multi-label over 28 categories (27 emotions and neutral), with a prompt that lists each category with a one-line gloss written for this study. Labels given by at least two raters serve as gold only for a descriptive accuracy check.

**Instruments.**
- *DeepSeek*: `deepseek-v4-flash`, July 2026, the archived extraction. It cannot be rerun: the name now serves another model.
- *Distilled 4B*: Qwen3.5-4B with a LoRA adapter trained on DeepSeek's extractions of 11,642 corpus postings, run locally in 4-bit with greedy decoding; two runs are byte-identical.
- *GLM-4.7-Flash and GLM-5.3-Flash*: hosted, run through the exact July extractor code (prompt, schema, validation, retries and normalization), greedy, lowest reasoning effort. GLM-5.3's first reply passes the format check for only 3.1% of pool postings and the validation-guided second reply passes, so we treat the model *with* its pipeline as the instrument.
- *Same-name successor*: the July code rerun in November 2026 under the same model name.
- *Current pipeline*: GLM-5.3-Flash through our September 2026 pipeline (a skill taxonomy and naming rule in the prompt, length limits and a repair step in the schema, JSON output instead of a tool call).
- *Qwen2.5-7B-Instruct and Qwen3-8B*: official open weights (Qwen Team, 2024, 2025) served by vLLM 0.32.0 (Kwon et al., 2023) in bf16 on one 24 GB GPU, greedy, thinking off.
- *Humans*: the blind annotations (Chinese), expert spans (SkillSpan) and rater labels (GoEmotions).

---

## 4 Switches manufacture change

### 4.1 There is no gold standard to correct towards

On the 67 doubly annotated Chinese postings, two trained annotators share a quarter of their skills (mean per-posting Jaccard 0.25 after normalization), and at every matching level from identical strings to skill categories they agree with each other no more than two independent models do (Appendix B). Free-form skill lists require choosing names and granularity; span annotation, which only marks text that is there, reaches Fleiss' κ 0.70–0.75 in SkillSpan. Accuracy does not rank instruments either. GLM-5.3 has the lowest agreement with the first annotator at the normalized level (0.17 vs. 0.22) but matches DeepSeek once containment is allowed (0.33 vs. 0.35), and on GoEmotions the two Qwen models are equally accurate against labels given by at least two raters (macro-F1 0.293 vs. 0.298). What a trend needs is a constant instrument.

### 4.2 Shifts on identical texts

When two instruments read the same texts, the true prevalence is identical by construction, so every significant difference between their readings is an instrument effect, and exactly what a naive cross-window comparison would report as change.

| Same texts | Texts | Labels tested | Shifted |
|---|---:|---:|---:|
| *Same instrument twice* | | | |
| GLM-5.3, July pipeline (Chinese test set) | 300 | 30 | 0 |
| Distilled 4B (Chinese test set; byte-identical) | 300 | 31 | 0 |
| Qwen3-8B (NYC Jobs) | 1,315 | 146 | 0 |
| Qwen3-8B (GoEmotions) | 10,000 | 28 | 0 |
| *Switches on the Chinese test set* | | | |
| DeepSeek → distilled 4B | 299 | 36 | 0 |
| DeepSeek → GLM-5.3 (vendor switch) | 299 | 38 | 10 |
| GLM-4.7 → GLM-5.3 (same-vendor upgrade) | 300 | 36 | 10 |
| DeepSeek, July → same name, November | 299 | 39 | 13 |
| July → current pipeline (GLM-5.3 fixed) | 299 | 44 | 20 |
| *Switches at scale* | | | |
| DeepSeek → GLM-5.3 (Chinese pool) | 4,774 | 200 | 173 |
| DeepSeek → distilled 4B (Chinese pool) | 4,774 | 200 | 28 |
| GLM-4.7 → GLM-5.3 (SkillSpan / NYC Jobs / USAJOBS) | 263 / 1,315 / 1,000 | 64 / 461 / 247 | 14 / 290 / 168 |
| Qwen2.5-7B → Qwen3-8B (NYC Jobs) | 1,315 | 218 | 125 |
| Qwen2.5-7B → Qwen3-8B (GoEmotions) | 10,000 | 28 | 26 |

*Table 2. Labels whose prevalence differs significantly when two instruments read the same texts (exact McNemar test, BH at 5% within each row). Texts: dataset size; texts whose reading failed twice are excluded (e.g., 9,883 of 10,000 GoEmotions comments are read by both Qwen models).*

Two runs of one model never shift a label, although they disagree on many individual texts (two GLM-5.3 runs: per-posting Jaccard 0.41): within-instrument error is random and averages out. Every switch shifts labels, and the kinds of switch differ less than one might expect.

*Silent same-name update.* In November we reran the July code unchanged under the same model name and endpoint (registered as U2). Every reply now reports a different served model (`deepseek-flash`), and 290 of 299 carry a reasoning trace, which no July reply did; nothing signaled an error. The rerun shifts 13 of 39 skills (rerun baseline 0 of 30, one-sided Fisher p = 0.0002), more than the change of vendor on the same postings. A descriptive arm with thinking switched off separates the parts: the new weights alone shift 5 of 37 skills, thinking alone 3 of 36.

*Pipeline upgrade.* With GLM-5.3 and decoding fixed, moving from the July pipeline to the current one shifts 20 of 44 skills (registered as P1; p = 3 × 10⁻⁶ against the rerun), more than any model switch on the same postings. Postings gain three skills on average, and the share with a character trait rises from 34.1% to 54.5%. The new naming rule illustrates itself with trait examples, so this direction is plausibly a side effect of the prompt.

*Open-weight upgrade.* Open weights cannot change behind an API, so we repeated the comparison with Qwen2.5-7B → Qwen3-8B. On NYC Jobs the upgrade shifts 125 of 218 skills against 0 of 146 between two runs of Qwen3-8B (registered as T55; p < 10⁻³⁶). On GoEmotions it shifts 26 of 28 categories against 0 of 28 between two runs (registered as A1; p = 6 × 10⁻¹⁴; the rerun gives byte-identical labels for 9,713 of 9,997 comments), although the two models are equally accurate (§4.1). Validation by accuracy would pass this switch.

### 4.3 Naive comparisons report false change, and more with more data

We split the pool at random into two windows that differ in nothing, read window 1 with archived DeepSeek and window 2 with GLM-5.3, and ran the statistical core of a production change detector (two-proportion tests, BH over 200 skills; registered as H1). Every split reports change, and false changes per split grow from 5 to 33, 88 and 138 as the windows grow from 400 to 1,000, 2,000 and 4,774 postings in total; reading both windows with one instrument reports change in at most 2% of splits. The same holds within each of nine industries, and for the full production gate, whose 10-point materiality threshold still lets about three false changes per split through (registered secondary analyses). On GoEmotions the naive comparison across the Qwen upgrade reports false change in every split at every size, flagging 6.2, 11.3, 15.4, 19.6 and 22.2 of 28 categories per split as the windows grow from 400 to 9,883 comments (A2); on NYC Jobs and USAJOBS it does so in 96–100% of splits for both upgrades.

The switch becomes visible early. For each skill, the window size at which a two-sided test flags its switch-induced shift δ with probability one half is n* = 2p̄(1 − p̄)(1.96/δ)². The median n* is 911 postings per window, at 1,000 postings per window 54% of skills would be flagged, and "sense of responsibility" needs only 26 (Appendix F). The shifts are also large in the units economists use. Switching moves the share of postings with a character requirement by 18.4 points (Chinese pool) and the share with a social requirement by up to 15.7 points (USAJOBS); across occupation–city cells, one standard deviation of social-skill demand is 12 points and goes with a 5% wage difference (Deming & Kahn, 2018).

---

## 5 Where the change concentrates

**Small shifts everywhere, large shifts in judgment-dependent constructs.** The vendor switch moves almost every skill a little (median 0.6 points), but the large shifts fall on constructs that call for judgment rather than transcription. "Sense of responsibility" falls from 17.6% to 1.6% of pool postings although the phrase appears verbatim in 94% of the postings where DeepSeek lists it: the instruments disagree on whether a generic trait in boilerplate is a skill requirement. Seniority, which must be inferred from cues, is hollowed out ("intermediate" 46.8% → 30.9%, κ = 0.57), whereas the occupational field, usually named by the posting, moves by less than one point in every category (κ = 0.84), and Python's posting-level correlation across instruments is 0.97. Python or SQL demand, the natural indicators for checking a new instrument, are therefore the least informative about the damage. On GoEmotions the largest shifts swap neighboring negative emotions: "disappointment" falls from 31.5% to 6.2% of comments while "annoyance" rises from 3.1% to 23.0% and "disapproval" from 7.8% to 17.1%. In federal postings the largest skill shifts are conditions of employment, such as a background investigation (29.5% of postings → 0), which one model lists as requirements and the other never does. Each is a question of what counts.

**What humans cannot agree on, instruments do not agree on.** Across 11 skill categories, the agreement between the two Chinese annotators correlates with the median cross-instrument correlation at Spearman 0.82 (descriptive). Across the 28 GoEmotions categories, the raters' positive specific agreement correlates with the two models' at 0.64 (registered as A3; one-sided permutation p = 0.0004): "disappointment" and "annoyance" have the lowest rater agreement (0.16 and 0.18) and are where the models part. The relation concerns agreement on individual texts. The size of a category's rate shift relates to rater agreement only weakly (Spearman 0.26), and "gratitude", the category raters agree on most, still falls by 6.2 points. A small double annotation is therefore a practical screen for where a bridge must be large, not a guarantee that other labels are safe.

**A verbatim screen flags fragile labels before a switch.** From the old instrument alone, before any new instrument read the pool, we computed each skill's verbatim rate. It predicts the cross-instrument correlation (Spearman 0.32 over 128 skills, one-sided permutation p = 0.0003; registered as H9), and more strongly for the distilled pair (0.41) and the same-name update (0.53). The exceptions are informative: generic traits are copied verbatim yet unstable, because the dispute is about whether they are skills at all.

**Soft versus technical is a coarse description.** The registered soft-versus-technical tests give a mixed picture that the judgment account explains (Table 1). The posting-level correlation between instruments is lower for social and character skills than for computer and software skills (median 0.38 vs. 0.64, p = 1.5 × 10⁻⁶), but nearly every skill in both groups shifts on 4,774 postings. The registered category criterion, that social or character skills shift more than computer and software skills, fails on the pool (narrowly), on two Chinese test-set comparisons and on USAJOBS, and holds on SkillSpan and NYC Jobs for the hosted upgrade and on all three English datasets for the open-weight one. Across every comparison (Figure 1), named software never moves by more than 1.7 points, while whether character traits move, and in which direction, depends on the corpus. Some soft-skill shifts are pure naming ("communication skills" falls while "communication" rises), and a stratified homogeneity test finds field-dependent shifts for only 4 of 177 skills, mostly social near-synonyms, so a per-skill bridge suffices.

**A definition helps only an instrument that follows it.** If the disagreement comes from judgment, defining the construct should narrow it. Adding one sentence to the prompt, stating that character and general-ability requirements written in the posting count as skills, shrinks the character-trait gap between GLM-4.7 and GLM-5.3 on the Chinese test postings from −14.0 to −1.3 points and the number of shifted skills from 10 of 36 to 3 of 44 (registered after the upgrade had been seen). In English, the same sentence shrinks the pooled social and character gap of the Qwen upgrade across the three datasets from 0.146 to 0.047 (one-sided 95% bound of the change −0.077; T60), and both models list character traits more often. Yet the number of significantly shifted English skills does not fall (231 of 368 with the definition vs. 200 of 369 without): the definition aligns what counts, not how it is named. For seniority, adding the level rules of our annotation guideline raises per-posting agreement (κ 0.42 → 0.54) but does not significantly narrow the distribution gap (total variation 0.275 → 0.215; T57), because only one model follows the rules: on postings decided by an internship or a stated experience requirement, GLM-5.3 follows them far more often (63% → 84% agreement with the rule) while GLM-4.7 does not (67% → 65%). Obedience is a property of the instrument. Definitions complement a bridge but do not replace it, and adding one partway through a series is itself a switch (per-posting Jaccard between the two prompts 0.35–0.51).

---

## 6 The bridge contains it

**Placebo splits on real data.** In the registered pool placebo, the regression bridge with 30% of window 1 re-annotated reports a false change in at most 1.5% of splits at every window size (registered decision threshold 8.1%), against 100% for the naive comparison (H2); for the distilled pair it stays at or below 2.0%. On NYC Jobs and USAJOBS the bridge keeps false change at 1.0–4.5% of splits for the hosted upgrade and at most 7.0% for the open-weight one, and on GoEmotions at most 6.0% for re-annotation shares of 10–50% at every size (A2). Ratio equating, which rescales window 2 by Ā_S/B̄_S, has no such guarantee: it loses control in 2 of 12 pool cells and in 9 of 15 GoEmotions cells (up to 14.5%).

**Real months.** In NYC Jobs, September (560 postings) and October (726), both read by GLM-5.3, differ in no category and in 6 skills. A naive comparison across the hosted upgrade reports 3 changed categories and 79 changed skills, 75 of which the reference does not find; a 30% bridge matches the reference at the category level in 93% of draws. Between March 2025 and March 2026 in USAJOBS the naive comparison adds 54 skills, among them the conditions of employment above, which it reports as dropped from federal postings within a year; the bridge is closer to the reference at both levels (mean Jaccard 0.60 vs. 0.33 for categories, 0.31 vs. 0.035 for skills).

**Planted change.** To check that the bridge still detects real change, we planted known increases of twelve skills (5% or 10% of a 500-posting window) by inserting at most two sentences into postings (registered as T36). With DeepSeek → GLM-5.3, the naive comparison reports 36 false changes per run and a full re-annotation none (H7). The bridge's estimates are within about 1% of a full re-annotation, but detection needs about half of the old window: at 30% the bridge finds about a quarter of what a full re-annotation finds (H5 partly supported). Avoiding false change is cheap; detecting real change needs a larger bridge when the instruments differ more.

**Size and cost.** On the pool the median ρ is 0.38, so a 30% bridge is worth an effective 33% of a full re-annotation: the archived readings add little precision, and the bridge's value lies in removing the bias. For ε between 0.5 and 1 the rule asks for 46–63% of the old window for social and character skills and 37–54% for computer and software skills. At list prices a 30% bridge of a 1,000-posting window costs about CNY 4.5 with GLM-5.3 (Appendix H).

**Alternatives.** Prediction-powered inference with human labels (Angelopoulos et al., 2023) targets the truth but needs gold labels in both windows, and §4.1 shows that the available labels are not gold; with 150 perfect labels per window its power stays at 0.10–0.22 in simulation. Gold-free latent-class corrections (Egami & Shin, 2026) require conditionally independent errors; coupling two of three instruments the way distillation does biases the estimated prevalence by −10% to −20% in simulation.

---

## 7 Related instruments give false reassurance

A model distilled from the retiring instrument looks like the ideal successor. On the 300 test postings the 4B student shifts none of 36 skills relative to its teacher, and its per-posting agreement with the teacher (Jaccard 0.52) is nearly twice that of independent instruments (0.29). The agreement does not survive scale. On the pool 28 of 200 skills shift, the median critical window is 36,670 postings, and the "intermediate" seniority level falls by 6.6 points. A naive comparison is controlled at 400 and 1,000 postings (4.0% and 7.5% of splits) but fails at 2,000 (39.5%) and 4,774 (95.5%); because the registered criterion required failure from 1,000 postings on, H1 is not supported for this pair, and with planted change at 500 postings per window its bias rarely surfaces (H7 not supported). Freezing the teacher's scale also takes training: of three checkpoints, the one with the lowest validation loss still differs from the teacher on 3 of 34 skills, while the later two differ on none, at identical accuracy against humans (Appendix E).

Agreement is not validation. The student agrees with its teacher because it copies the teacher's errors; its agreement with humans equals the teacher's (0.219 at the normalized level). Validating a new instrument by its agreement with a related one, by per-text agreement, by the stability of anchored indicators or on a few hundred texts will therefore pass instruments that move the fragile constructs. Correlated errors also bias the gold-free corrections that assume independence, the failure Said & Villaneau (2026) report for consensus among LLMs in emotion annotation.

**Table 1.** *Every registered confirmatory test, each analyzed once. Primary claims carry the paper; secondary predictions test the mechanism. Post hoc: registered after related results had been seen, before the new runs. ✓ holds; ✗ fails; ½ partly. Plans, hashes and times: Appendix A.*

| Claim | Test (plan) | Data | Result | Holds |
|---|---|---|---|---|
| **Primary: switches manufacture change, reruns do not** | Vendor switch placebo (H1) | Chinese pool | naive false change in 100% of splits; 5 → 138 per split | ✓ |
| | Distilled successor placebo (H1) | Chinese pool | 4.0 / 7.5 / 39.5 / 95.5% of splits (400 → 4,774 postings) | ✗ (fails from 2,000 only) |
| | Same-vendor upgrade (U1) | Chinese test set | 10/36 skills vs. rerun 0/30 | ✓ |
| | Silent same-name update (U2) | Chinese test set | 13/39 vs. 0/30 | ✓ |
| | Pipeline upgrade, model fixed (P1) | Chinese test set | 20/44 vs. 0/30 | ✓ |
| | Open-weight upgrade (T55) | NYC Jobs | 125/218 vs. 0/146 | ✓ |
| | Open-weight upgrade (A1) | GoEmotions | 26/28 vs. 0/28 | ✓ |
| | Planted change: naive vs. full re-read (H7) | Chinese pool | GLM-5.3: 36 vs. 0 false per run; 4B: 1 vs. 1 | ✓ / ✗ |
| **Primary: the bridge contains it** | Bridge placebo (H2) | Chinese pool | ≤ 1.5% (GLM-5.3), ≤ 2.0% (4B) at 30% | ✓ |
| | Bridge placebo (T43, T55) | NYC Jobs, USAJOBS | ≤ 4.5% (GLM), ≤ 7.0% (Qwen) | ✓ |
| | Naive fails and worsens; bridge controls (A2) | GoEmotions | naive 100%, 6.2 → 22.2 per split; bridge ≤ 6.0% | ✓ |
| | Bridge detects planted change at 30% (H5) | Chinese pool | GLM-5.3 only at 50%; 4B at 30% | ½ / ✓ |
| **Secondary: where the change concentrates** | Verbatim rate predicts stability (H9) | Chinese pool | ρ = 0.32, p = 0.0003 | ✓ |
| | Rater and model agreement align (A3) | GoEmotions | ρ = 0.64, p = 0.0004 | ✓ |
| | Soft skills correlate less (H8a) / shift more often (H8b) | Chinese pool | p = 1.5 × 10⁻⁶ / not significant | ✓ / ✗ |
| | Category selectivity (H8c, English rule) | 9 comparisons | holds: SkillSpan, NYC Jobs (GLM); 3 English sets (Qwen). Fails: pool, U1, U2, USAJOBS (GLM) | ½ |
| | Ratio equating loses control (H4) | Chinese pool | 2 of 12 cells | ✗ |
| | Student misses unseen planted skills (H6) | Chinese pool | 91.6% vs. 99.1% extracted | ✓ |
| **Secondary, post hoc: definitions** | Character definition (T54) | Chinese test set | gap −14.0 → −1.3 points | ✓ |
| | Seniority rules: distribution / agreement (T57) | Chinese test set | TVD 0.275 → 0.215 (n.s.) / κ 0.42 → 0.54 | ✗ / ✓ |
| | English definition: soft gap / shifted skills (T60) | 3 English sets | 0.146 → 0.047 / 200 → 231 shifted | ✓ / ✗ |

---

## 8 Related work

**LLMs as measurement instruments.** LLM outputs vary with prompt, model and schema; "deterministic" settings are not reproducible across runs (Atil et al., 2025); hosted models change behavior under the same name (Chen, Zaharia & Zou, 2023); underspecified prompts degrade unpredictably across models (Yang et al., 2025); and LLM raters compress ordinal scales (Zhang et al., 2026). Messing (2026) shows that ignoring model and prompt variance makes confidence intervals undercover, and Baumann et al. (2025) that analyst choices of model and prompt can flip conclusions. Nakamura, Tan & Yean (2026) find that LLM–expert agreement matches expert–expert agreement on political-science coding tasks. Closest to us, Zhang & Yang (2026) show that replacing an LLM judge with its next version shifts its scores and propose an anchor audit. We study comparisons between windows read by different instruments, identify which constructs move and why, and provide an estimator with a cost rule.

**Inference with imperfect AI labels.** Prediction-powered inference (Angelopoulos et al., 2023; Angelopoulos, Duchi & Zrnic, 2023) and design-based supervised learning (Egami et al., 2023) correct downstream estimates with a small set of gold labels, and Ludwig, Mullainathan & Rambachan (2025) formalize when LLM outputs can stand in for measurements. Egami & Shin (2026) remove the gold labels by combining measurements that are conditionally independent given the truth, while Chen, Rambachan & Tamer (2026) show that prevalence is not identified when LLM errors are dependent. Our bridge borrows the PPI++ estimator but targets the new instrument's reading rather than the truth; this weaker target is what lets it dispense with gold labels and with independence.

**Measurement invariance and bridging.** An instrument switch is differential misclassification (Bross, 1954; Copeland et al., 1977; Jurek et al., 2005). Psychometrics asks whether an instrument functions the same way across groups (Meredith, 1993; Mantel & Haenszel, 1959; Holland & Thayer, 1988). Official statistics link series across redesigns by running instruments in parallel, as for the 1994 redesign of the US Current Population Survey (Polivka & Miller, 1998), and test equating links forms (Kolen & Brennan, 2014). Our bridge is the double-sampling version of that idea for LLM annotators.

**Skills from job postings.** Span-level datasets (Zhang et al., 2022; Li et al., 2026) and LLM pipelines (De Santo et al., 2026) extract skills, and economists measure skill demand from postings (Deming & Kahn, 2018; Rony, 2026). Chen et al. (2026) sidestep the problem by re-scanning the full history whenever their requirement catalog is revised: the expensive limit of our bridge, possible only while all raw postings remain available.

---

## 9 Discussion

**Implications for practice.** For anyone who compares LLM annotations across time, the instrument is the model together with its served version, prompt, schema, decoding and pipeline, and a change in any of them can change the series. Hold it fixed and record all of it, including the model name the API reports in every reply; prefer local weights (Palmer, Smith & Spirling, 2024). When the instrument must change, run the switch audit: a rerun baseline and per-label shifts on shared texts at scale, not agreement with a related model and not accuracy alone. Then bridge, with about 30% of the old window to stop false change and about half to detect real change. Write definitions of judgment-dependent constructs into the prompt from the start of a series, and check that each instrument follows them. Appendix C gives the checklist.

**What the evidence does and does not show.** Every primary claim was registered and analyzed once. They hold in every registered test of an independent, upgraded or silently updated instrument; the exceptions are the distilled successor, whose failure sets in at larger windows than registered, and the bridge's power to detect planted change, which needs about half of the old window for the independent pair (Table 1). Several secondary predictions failed: category-level selectivity on four of nine comparisons, a larger share of shifted soft skills, ratio equating's loss of control, the seniority rules' distribution criterion, and a fall in shifted skills after the English definition. They bound the judgment account rather than refute it: the large shifts concern what counts as a label, named tools are stable in every comparison, and the direction of the judgment-dependent shifts depends on the corpus and the prompt, which is why a bridge, not a fixed correction, is needed.

---

## Limitations

- **One main corpus.** The main results come from one Chinese corpus, one country and one period. The replications cover one hosted same-vendor upgrade (three English datasets and the Chinese test set), one open-weight upgrade (three English datasets and GoEmotions) and one silent same-name update (the 300 Chinese test postings).
- **Few instruments.** The independent pair is one vendor switch, and the pipeline arm compares one pair of pipeline versions without attributing the shift to its parts. The newer Qwen3.5-9B could not be used. Under the registered settings, vLLM ran out of memory on the 24 GB GPU at context lengths of 12,288 and 8,192 tokens. An exploratory arm limited to 16 concurrent sequences then started at 12,288 tokens and succeeded on all 32 pilot postings. At 16 seconds per posting, however, the planned runs would have taken 17.6 hours, above the 12-hour cap fixed in advance, so the arm stopped at the pilot. Two greedy passes over the pilot gave identical outputs for 20 of the 32 postings.
- **No gold standard by design.** We establish comparability and its failure, not accuracy. Human agreement in Chinese rests on 67 doubly annotated postings, so the analyses relating human agreement to instrument agreement on skills are descriptive; only the GoEmotions version (A3) is registered.
- **Hosted instruments are not reproducible byte for byte.** GLM-5.3 ran at its lowest available reasoning effort and needed a validation-guided second reply for nearly every Chinese posting. We archive all raw replies and treat the pipeline as part of the instrument.
- **Frozen vocabulary.** The pool analyses cover the 200 most frequent skills; rare skills rely on exact tests, whose power is low.
- **Post hoc elements.**
  - The judgment explanation was read off the pool results.
  - The three definition arms were registered after the upgrades they modify had been seen.
  - The GoEmotions replication was added after external reviewers asked for a general task, although it was registered before any model read the comments.
- **The bridge assumes the new instrument's error rates are the same in both windows**, as any same-instrument comparison does. It cannot repair drift within the new instrument itself.

## Ethics statement

Job postings are public advertisements; we analyze stated requirements, not applicants. The GoEmotions comments come from Reddit and may contain offensive language; we use the public release as distributed. The Chinese annotations were made by trained annotators following a written protocol. All models were used through their official APIs or official open weights under their licenses. A possible misreading of this work is that LLM-based indicators cannot be trusted at all. Our claim is narrower: comparisons are sound when the instrument is held constant or bridged, and unsound when it changes silently.

---

## References

> 2026-11-03：v1 的 34 条已核实（核实方法见 v1）；这一版删掉了正文不再引用的 Lightcast 报告，新加的 Benjamini & Hochberg、Demszky 等、Kwon 等、Qwen Team 两条还没逐条核实。

- Angelopoulos, A. N., Bates, S., Fannjiang, C., Jordan, M. I., & Zrnic, T. (2023). Prediction-powered inference. *Science*, 382(6671), 669–674.
- Angelopoulos, A. N., Duchi, J. C., & Zrnic, T. (2023). PPI++: Efficient prediction-powered inference. arXiv:2311.01453.
- Atil, B., Aykent, S., Chittams, A., Fu, L., Passonneau, R. J., Radcliffe, E., Rajagopal, G. R., Sloan, A., Tudrej, T., Ture, F., Wu, Z., Xu, L., & Baldwin, B. (2025). Non-determinism of "deterministic" LLM settings. arXiv:2408.04667 (v5).
- Baumann, J., Röttger, P., Urman, A., Wendsjö, A., Plaza-del-Arco, F. M., Gruber, J. B., & Hovy, D. (2025). Large language model hacking: Quantifying the hidden risks of using LLMs for text annotation. arXiv:2509.08825.
- Benjamini, Y., & Hochberg, Y. (1995). Controlling the false discovery rate: A practical and powerful approach to multiple testing. *Journal of the Royal Statistical Society: Series B*, 57(1), 289–300.
- Bross, I. (1954). Misclassification in 2 × 2 tables. *Biometrics*, 10(4), 478–486.
- Chen, L., Zaharia, M., & Zou, J. (2023). How is ChatGPT's behavior changing over time? arXiv:2307.09009.
- Chen, Q., Fang, Y., Wang, X., & Yang, L. Y. (2026). The pulse beneath the job title: Monthly readings of requirements and tasks from 750 million Chinese job ads. arXiv:2608.26924.
- Chen, X., Rambachan, A., & Tamer, E. (2026). Partial identification from LLM prompts. arXiv:2606.15031.
- Cochran, W. G. (1977). *Sampling Techniques* (3rd ed.), ch. 12 (double sampling). Wiley.
- Copeland, K. T., Checkoway, H., McMichael, A. J., & Holbrook, R. H. (1977). Bias due to misclassification in the estimation of relative risk. *American Journal of Epidemiology*, 105(5), 488–495.
- De Santo, A., Malandri, L., Mercorio, F., Mezzanzanica, M., & Nobani, N. (2026). SkiLLens: Recognising and mapping novel skills from millions of job ads across Europe using language models. In *Proceedings of EACL 2026 (Volume 5: Industry Track)*, 877–885.
- DeepSeek (2026). Change log, DeepSeek API documentation: entries of 31 July, 10 September and 17 October 2026. https://api-docs.deepseek.com/updates (accessed 3 November 2026).
- Deming, D., & Kahn, L. B. (2018). Skill requirements across firms and labor markets: Evidence from job postings for professionals. *Journal of Labor Economics*, 36(S1), S337–S369.
- Demszky, D., Movshovitz-Attias, D., Ko, J., Cowen, A., Nemade, G., & Ravi, S. (2020). GoEmotions: A dataset of fine-grained emotions. In *Proceedings of ACL 2020*, 4040–4054.
- Egami, N., Hinck, M., Stewart, B. M., & Wei, H. (2023). Using imperfect surrogates for downstream inference: Design-based supervised learning for social science applications of large language models. In *Advances in Neural Information Processing Systems 36* (NeurIPS 2023).
- Egami, N., & Shin, S. (2026). Debiased inference for AI-generated data without gold-standard labels: Identification via multiple imperfect measurements. arXiv:2608.18294.
- Holland, P. W., & Thayer, D. T. (1988). Differential item performance and the Mantel–Haenszel procedure. In H. Wainer & H. I. Braun (Eds.), *Test Validity* (pp. 129–145). Erlbaum.
- Jurek, A. M., Greenland, S., Maldonado, G., & Church, T. R. (2005). Proper interpretation of non-differential misclassification effects: Expectations vs observations. *International Journal of Epidemiology*, 34(3), 680–687.
- Kolen, M. J., & Brennan, R. L. (2014). *Test Equating, Scaling, and Linking: Methods and Practices* (3rd ed.). Springer.
- Kwon, W., Li, Z., Zhuang, S., Sheng, Y., Zheng, L., Yu, C. H., Gonzalez, J. E., Zhang, H., & Stoica, I. (2023). Efficient memory management for large language model serving with PagedAttention. In *Proceedings of SOSP 2023*.
- Li, G., Fu, Z., Li, J., Zhou, W., Wu, X., Yang, J., Gao, J., Huang, F., & Zhao, X. (2026). Chinese-SkillSpan: A span-level dataset for ESCO-aligned competency extraction from Chinese job ads. arXiv:2604.23009.
- Ludwig, J., Mullainathan, S., & Rambachan, A. (2025). Large language models: An applied econometric framework. NBER Working Paper 33344; arXiv:2412.07031.
- Mantel, N., & Haenszel, W. (1959). Statistical aspects of the analysis of data from retrospective studies of disease. *Journal of the National Cancer Institute*, 22(4), 719–748.
- Meredith, W. (1993). Measurement invariance, factor analysis and factorial invariance. *Psychometrika*, 58(4), 525–543.
- Messing, S. (2026). Hidden measurement error in LLM pipelines distorts annotation, evaluation, and benchmarking. arXiv:2604.11581.
- Nakamura, K., Tan, J. L., & Yean, G. (2026). Observational equivalence of LLM and human annotation. arXiv:2609.22133.
- Neyman, J. (1938). Contribution to the theory of sampling human populations. *Journal of the American Statistical Association*, 33(201), 101–116.
- Palmer, A., Smith, N. A., & Spirling, A. (2024). Using proprietary language models in academic research requires explicit justification. *Nature Computational Science*, 4(1), 2–3.
- Polivka, A. E., & Miller, S. M. (1998). The CPS after the redesign: Refocusing the economic lens. In J. Haltiwanger, M. E. Manser, & R. Topel (Eds.), *Labor Statistics Measurement Issues* (pp. 249–289). University of Chicago Press.
- Qwen Team (2024). Qwen2.5 technical report. arXiv:2412.15115.
- Qwen Team (2025). Qwen3 technical report. arXiv:2505.09388.
- Rony, S. (2026). LLM meets job advertisements: Unmasking skill premia in the UK. MERIT Working Paper 2026-010, UNU-MERIT.
- Said, F., & Villaneau, J. (2026). Multi-source emotion annotation in children's language: When LLM consensus diverges from human judgment. In *Proceedings of Computational Affective Science (CAS) @ LREC 2026*, 125–135.
- Yang, C., Shi, Y., Ma, Q., Liu, M. X., Kästner, C., & Wu, T. (2025). What prompts don't say: Understanding and managing underspecification in LLM prompts. arXiv:2505.13360.
- Zhang, G., & Yang, H. (2026). LLM-as-a-judge version shift: The instrument changed, not the standard. arXiv:2610.32986.
- Zhang, J., Elluri, S., Cherukuvada, B., Joffe, Y., Sena, J., Contreras, M., Siegel, S., Nerella, S., Price, C., & Rashidi, P. (2026). Auditing multimodal LLM raters: Central tendency bias in clinical ordinal scoring. arXiv:2605.16386.
- Zhang, M., Jensen, K. N., Sonniks, S., & Plank, B. (2022). SkillSpan: Hard and soft skill extraction from English job postings. In *Proceedings of NAACL 2022*.

---

## Appendix

### A Registration log

Every plan, script and launch file was hashed into an append-only log (`data/t33/plan_sha256.txt`) before the instrument it governs read any input. The log also records a pre-look note before each one-look analysis and the hashes of every result file afterwards. Table A1 will list each registered test with its registration time, run window and analysis time.

### B Agreement ladder

| Level | Human vs. human | Human vs. model (mean) | DeepSeek vs. GLM (independent) | DeepSeek vs. 4B (distilled) | Human–human minus independent pair [95% CI] |
|---|---:|---:|---:|---:|---|
| L0 identical | 0.160 | 0.160 | 0.205 | 0.512 | −0.045 [−0.099, 0.006] |
| L1 rules (main) | 0.246 | 0.210 | 0.295 | 0.523 | −0.049 [−0.099, 0.001] |
| L3 containment | 0.436 | 0.362 | 0.545 | 0.644 | −0.109 [−0.177, −0.046] |
| L4 semantic ≥ 0.70 | 0.526 | 0.423 | 0.636 | 0.710 | −0.110 [−0.169, −0.053] |
| L5 category | 0.820 | 0.805 | 0.882 | 0.908 | −0.062 [−0.125, 0.000] |

*Table B1. Mean per-posting Jaccard similarity of skill sets on the 67 doubly annotated postings. The semantic level (bge-m3 embeddings, threshold calibrated on 100 human-judged pairs) merges some distinct skills and is an upper bound.*

Humans agree with each other no more than two independent models do, and significantly less once matching is relaxed. The distilled pair agrees more than the independent pair, by 0.28 at L0 shrinking to 0.06 at L5. On categorical fields the models agree with each other more than the annotators do (occupational field κ 0.76–0.79 vs. 0.65; seniority 0.63–0.70 vs. 0.49).

### C Checklist for LLM-based monitoring

1. **Hold the instrument fixed and record all of it**: model and version string, the model name the API reports in every reply, whether the model reasons by default, prompt and schema version, decoding settings, the validation-and-retry pipeline with the commit of the extraction code, and dates. Archive raw replies. A pipeline upgrade is a switch.
2. **If the instrument must change, bridge it**: re-annotate a random subsample of the old window; about 30% stops false change and about half detects real change. Use the regression estimator for common labels and an exact test for sparse and emerging ones. Never compare readings of different instruments directly, however large the samples.
3. **Screen for fragile labels in advance**: rank labels by the old instrument's verbatim rate and use a small double annotation to find constructs people cannot agree on. Write definitions of such constructs into the prompt from the start, and check that every instrument follows them.
4. **Do not validate a new instrument** by its agreement with a related model, by per-text agreement, by accuracy alone, by the stability of anchored indicators or on a few hundred texts.
5. **Report the switch effect**: publish per-label prevalence differences on a shared calibration set (as in Table 2).

### D GoEmotions details

**Sample and runs.** We drew 10,000 comments with at least two valid ratings from the raw training release, ordered by a salted hash. Qwen2.5-7B-Instruct read every comment once and Qwen3-8B twice. Two attempts failed for 114 comments with Qwen2.5-7B and for 3 with Qwen3-8B in each run; 9,883 comments were read by both models. Models output any subset of the 28 categories; on average Qwen2.5-7B assigns 1.85 categories per comment, Qwen3-8B 1.77 (rerun 1.78).

**Largest shifts.**

| Category | Qwen2.5-7B | Qwen3-8B | Shift | Rater agreement (PSA) |
|---|---:|---:|---:|---:|
| disappointment | 0.315 | 0.062 | −0.253 | 0.158 |
| annoyance | 0.031 | 0.230 | +0.199 | 0.181 |
| disapproval | 0.078 | 0.171 | +0.093 | 0.197 |
| approval | 0.087 | 0.174 | +0.087 | 0.191 |
| disgust | 0.097 | 0.013 | −0.084 | 0.202 |
| desire | 0.036 | 0.101 | +0.065 | 0.204 |
| amusement | 0.176 | 0.113 | −0.063 | 0.414 |
| gratitude | 0.104 | 0.042 | −0.062 | 0.689 |
| anger | 0.151 | 0.090 | −0.061 | 0.259 |
| curiosity | 0.080 | 0.120 | +0.040 | 0.308 |

*Table D1. Share of comments assigned each category by the two models (9,883 comments read by both), the ten largest shifts; all significant. PSA: positive specific agreement between raters.*

**Placebo.** For window sizes of 400, 1,000, 2,000, 5,000 and 9,883 comments in total and 200 random splits each, the naive comparison reports at least one false change in every split. The regression bridge reports false change in at most 6.0% of splits at re-annotation shares of 10%, 30% and 50%, and a full re-annotation of window 1 in at most 5.0%. Ratio equating exceeds the 8.1% threshold in 9 of 15 cells.

### E Distillation checkpoints

A registered descriptive comparison of three checkpoints of the student on the test set shows how much training the preserved scale needs. After 0.8 epochs (step 600), 3 of 34 skills still differ from the teacher, among them a naming pair moving in opposite directions ("data analysis" 47.2% → 38.1%, "data analysis ability" 5.7% → 10.7%). After 2.9 and 3.0 epochs none do. Step 600 has the lowest validation loss of the three (0.066 vs. 0.072), so a loss-based choice would have picked the checkpoint that has not yet frozen the teacher's scale. Agreement with the human answers is the same at every checkpoint and the same as the teacher's (skill F1 0.34–0.35 vs. 0.34).

### F Critical windows and anchoring

**Figure F1.** *Share of skills whose switch-induced shift is flagged as a change, by postings per window (log scale), for social and character skills, computer and software skills, and all 200 frozen skills. Dotted line: 1,000 postings per window. Left: DeepSeek → GLM-5.3 (independent); right: DeepSeek → 4B (distilled). [`figures/fig5_critical_window.pdf`]*

**Figure F2.** *Verbatim rate under the old instrument (x) against the posting-level correlation between old and new instruments' readings (y), one point per frozen skill with enough mentions, colored by group. Left: DeepSeek → GLM-5.3 (128 skills); right: DeepSeek → 4B (200 skills). [`figures/fig6_anchoring.pdf`]*

For the distilled pair the median critical window is 36,670 postings per window; at 1,000 postings per window 2% of skills would be flagged, at 5,000 12%. Its most fragile skills are a naming pair ("data analysis ability" −4.0 points, n* = 444; "data analysis" +5.6, n* = 619).

### G English replications

**SkillSpan.** Per posting, experts mark 34 spans, GLM-4.7 lists 25.7 skills and GLM-5.3 18.0. Agreement with the experts follows the Chinese ladder (expert vs. GLM-4.7: 0.19 identical → 0.35 containment → 0.46 semantic → 0.74 category). The upgrade shifts 14 of 64 skills, many of them naming changes; social skills move by +10.6 points and character skills by +7.2, computer skills by −4.2 and software by 0.

**NYC Jobs.** The hosted upgrade shifts 290 of 461 skills. Social (+5.2) and character skills (+8.1) move, as do cognitive skills (+10.8) and people management (+9.0), while computer skills (−0.2), software (+0.2) and languages (0.0) do not. Many shifts are naming: GLM-4.7 lists "written communication" in 35.4% of postings, while GLM-5.3 prefers "written and verbal communication".

**USAJOBS.** The hosted upgrade shifts 168 of 247 skills. Social skills move by +15.7 points but character skills do not (24.4% vs. 24.5%), and computer skills shift by −2.2, so the registered category criterion fails. The largest skill-level shifts are federal conditions of employment that GLM-4.7 lists and GLM-5.3 never does: background investigation (29.5% → 0), selective service registration (21.2% → 0), probationary period (16.6% → 0).

**Open-weight upgrade.** Social skills move by +14.6, +6.3 and +12.6 points and character skills by +8.1, +4.0 and +5.6 (SkillSpan, NYC Jobs, USAJOBS), all significant, while software moves by at most 1.1 points and computer skills by 2.7–3.5. In NYC Jobs, 68% of postings receive identical skill lists in two runs of Qwen3-8B.

**English definition arm (T60).** Both Qwen models re-read the three datasets with the definition sentence of §5. The soft gap shrinks on every dataset (SkillSpan 0.225 → 0.089, NYC Jobs 0.104 → 0.013, USAJOBS 0.182 → 0.089). The share of postings with a character trait rises for both models (Qwen2.5-7B 28.3% → 33.5%, Qwen3-8B 33.3% → 34.9%), while the number of shifted skills rises on NYC Jobs (125/218 → 162/230) and falls slightly on USAJOBS (69/128 → 63/114).

### H Cost

Per 1,000 Chinese postings: GLM-5.3 about CNY 12 at list price (CNY 6 at the current promotion), DeepSeek's same-name successor about CNY 21 off-peak (CNY 41 at peak; a lower bound because the archive records only the final reply's usage), the free GLM-4.7 nothing, the local 4B model about 14 GPU-hours on a laptop GPU (electricity about CNY 1), and human annotation about 57 hours (official prices checked 2026-10-29 and 2026-10-30). The open-weight runs used a free cloud GPU (NVIDIA A10, 24 GB).

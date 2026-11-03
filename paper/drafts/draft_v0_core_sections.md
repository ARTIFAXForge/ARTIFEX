# Draft v0 — core sections (for internal review; not for circulation)

> Drafted 2026-10-29 overnight from the analyses in `paper/artifacts/` (T17, T32, T35, T37, T38, `bridge_equating.md`).
> Numbers are copied from those files; anything still running is marked **[TBD]**. Section numbers follow the revised outline in 论文筹备/17.
> Working title: *Same Postings, Different Skills: Instrument Switching and Spurious Change in LLM-Measured Labor Markets*

---

## Abstract

Large language models (LLMs) are increasingly used as measurement instruments that turn job postings into skill indicators, and labor-market studies compare these indicators across time. We study what happens when the instrument changes, as it does when an API model is deprecated, silently updated, or replaced by a cheaper distilled model. On 300 blind-annotated Chinese job postings, two trained annotators agree on only a quarter of the listed skills (mean Jaccard 0.25), and independent LLMs agree with each other about as much (0.29): free-form skill lists are a low-reliability construct for humans and models alike. Low reliability alone does not invalidate trend analysis; with the instrument held fixed, a standard two-proportion gate with false discovery rate (FDR) control stays valid on real data. Switching instruments, however, induces differential misclassification: on the very same postings, replacing one LLM with another significantly shifts the measured prevalence of about one in four common skills, and a naive cross-instrument comparison reports spurious change at a rate that grows with sample size. We propose a design-based bridge that re-extracts a random subsample of the old window with the new instrument and uses the archived readings as auxiliary data through a two-phase regression (PPI++) estimator, falling back to an exact test for sparse and newly emerging skills. The bridge needs neither human labels nor conditional independence between instruments, controls the FDR in simulation [TBD: and in a real-data placebo], and its cost follows a closed-form bridge-size rule. Error correlation, for example from distillation, makes the bridge cheaper while biasing gold-free latent-class corrections by up to 20%.

---

## 1 Introduction

Online job postings have become a primary data source for measuring labor demand, and LLMs have made it cheap to turn their unstructured text into structured skill indicators. Recent work reads hundreds of millions of Chinese postings month by month (Chen et al., 2026), estimates wage premia from skills extracted by GPT-4 (Rony, 2026), and monitors emerging skills across European labor markets with language-model pipelines (De Santo et al., 2026). In all of these designs the extractor plays the role of a measurement instrument, and substantive conclusions rest on comparing its readings across time or across groups.

Instruments change. Hosted models are deprecated or updated under the same name: the behavior of GPT-4 changed measurably within three months in 2023 (Chen, Zaharia & Zou, 2023), and the API model that extracted our own corpus can no longer be verified to be served unchanged. Teams also switch deliberately, for example to a smaller model distilled from the original to cut cost. A monitoring series that spans several years will almost certainly span several instruments. The question we ask is simple: **when the instrument changes between two windows, can we still tell whether skill demand changed?**

We answer it with a measurement study on a 16,935-posting Chinese corpus, a 300-posting blind-annotated test set, and four "instruments": the archived extraction of DeepSeek, a 4B model distilled from it and run locally, an independent model (GLM-5.3-Flash), and human annotators. Our findings:

1. **Low agreement is largely a property of the construct, not of LLMs.** Two trained annotators agree on a quarter of the skills in the same posting; humans agree with LLMs about as much as with each other; and independent LLMs agree slightly more. Span-level annotation reaches much higher human agreement, which points to the free-form list format that LLM pipelines use. This mirrors findings for political-science coding (Nakamura et al., 2026). Restricting skills to those stated verbatim in the posting raises precision from 0.65 to 0.78 at a cost of 0.01–0.02 in recall (Section 4).
2. **Switching instruments manufactures change.** On the same 299 postings, replacing DeepSeek by GLM significantly shifts the extracted prevalence of 10 of 38 common skills (FDR 5%); "communication skills" drops from 30% to 19%. A naive cross-window comparison inherits these shifts as false discoveries, and in simulation its FDR approaches 1 at every window size we consider (Section 6).
3. **A design-based bridge repairs the comparison.** Re-extracting a random subsample of the old window with the new instrument and combining it with the archived readings through a two-phase regression estimator yields a valid same-instrument comparison, without human labels or independence assumptions. Its cost is governed by the posting-level correlation ρ between instruments: 36–53% of the old window for independent instruments (ρ ≈ 0.67), 24–39% for a distilled successor (ρ ≈ 0.83) (Section 7).
4. **Distillation cuts both ways.** A distilled successor largely preserves its teacher's scale (on our 299 test postings no common skill differs significantly; [TBD: the 4,774-posting pool tests this with far more power]) and makes the bridge cheap, but the same error correlation violates the conditional-independence assumption of gold-free latent-class corrections, which underestimate prevalence by 10–20% in our simulations.

We also confirm on 8,792 postings, without annotation anchoring, that the corpus extractor compresses seniority toward the middle (Section 5), and we release [TBD: scripts, protocols, aggregated data].

**Contributions.** (i) Evidence that the observational equivalence of LLM and human coding found for categorical political-science tasks (Nakamura et al., 2026) extends to open-vocabulary skill extraction, where the free-form list format keeps human and model agreement alike low. (ii) Direct evidence that instrument switches create spurious change, with critical thresholds for when a change-detection gate loses FDR control. (iii) A design-based bridge for instrument switches with a closed-form cost rule, an exact-test regime for sparse and emerging skills, and a comparison with prediction-powered, ratio-based and latent-class alternatives. (iv) Operational rules for LLM-based labor-market monitoring.

---

## 2 Related work

**Skill extraction from job postings.** Span-level datasets annotate skills where they occur in the text (SkillSpan, Zhang et al., 2022; Chinese-SkillSpan), entity-linking work maps mentions to taxonomies such as ESCO, and recent systems use general-purpose LLMs as extractors (e.g., Skill-LLM). We do not compete on extraction accuracy. We treat the extractor as a measurement instrument and ask what its instability does to downstream comparisons.

**LLMs as measurement instruments.** A growing literature documents that LLM outputs vary with prompt, model and schema (e.g., structured extraction from clinical notes), that "deterministic" settings are not reproducible across runs (Atil et al., 2025), that hosted models change behavior under the same name (Chen, Zaharia & Zou, 2023), that underspecified prompts degrade unpredictably across models (Yang et al., 2026), and that LLM raters compress ordinal scales toward the middle (Zhang et al., 2026). Messing (2026) shows that ignoring model, prompt and temperature variance makes naive confidence intervals undercover, increasingly so as samples grow. These studies quantify the instability of a single measurement. Closest to us, Nakamura, Tan & Yean (2026) show on fourteen political-science coding tasks that LLM–expert agreement matches expert–expert agreement because the texts and codebooks are ambiguous; our Section 4 finds the same for open-vocabulary skill extraction. Zhang & Yang (2026) show that replacing an LLM judge with its next version can shift the location, criterion structure and resolution of its scores, that global recalibration repairs the mean but not object-level dispersion, and propose an anchor audit to diagnose the failure. We study comparisons between windows read by different extractors, under multiple testing, and provide an estimator with a cost rule rather than a diagnostic.

**Downstream inference with imperfect AI labels.** Prediction-powered inference (Angelopoulos et al., 2023; PPI++, Angelopoulos, Duchi & Zrnic, 2023) and design-based supervised learning (Egami et al., 2023) correct downstream estimates using a small set of gold labels; Audinet de Pieuchon et al. (2025) compare them. Egami & Shin (2026) remove the gold labels by combining several AI measurements that are conditionally independent given the truth, while Chen, Rambachan & Tamer (2026) show that without such restrictions prevalence is not identified when LLM errors are dependent, and Said & Villaneau (2026) find that LLM consensus overstated accuracy by 20 points because the models shared a bias. Our bridge borrows the PPI++ estimator but targets the new instrument's reading rather than the truth. That weaker target is what lets it dispense with both gold labels and conditional independence.

**Misclassification, multiple testing and bridging.** That differential misclassification can bias a comparison in either direction, while non-differential misclassification biases toward the null, is a classical epidemiological result; we identify an instrument switch as an instance of it and quantify its consequences under Benjamini–Hochberg control. Running old and new instruments in parallel on the same units to link two series is standard practice in official statistics (e.g., the 18-month parallel survey before the 1994 redesign of the US Current Population Survey) and in test equating (Kolen & Brennan). Our design-based bridge is the double-sampling version of that idea for LLM extractors.

**Measuring labor markets with text.** Economists measure skill requirements from postings (e.g., Deming & Kahn), and LLM-based pipelines now read hundreds of millions of postings month by month (Chen et al., 2026), estimate skill premia (Rony, 2026) and monitor emerging skills (De Santo et al., 2026). None of these abstracts discusses what a change of extractor would do to the series.

---

## 3 Data and instruments

**Corpus.** We collected 30,045 Chinese job postings, deduplicated them to 22,846 and balanced them across 17 industries, leaving 16,935 postings. In July 2026 the corpus was extracted with prompt and schema version 1.2.0: 16,149 postings by deepseek-v4-flash and 786 by qwen3.7-plus, the latter concentrated in finance. That model-by-industry confound is itself an instance of the problem studied here; all analyses below use DeepSeek-extracted postings only.

**Blind test set.** 300 postings stratified by industry, none of which appears in the 4B model's training or development data (verified by hashing the model-facing input), were annotated in Label Studio without any model output on screen, following a written protocol; 67 were annotated independently by two annotators. The first annotator's labels serve as the reference; the doubly annotated subset measures human agreement.

**Instruments.**
- **DeepSeek** (`deepseek-v4-flash`, July 2026): the archived corpus extraction. We could not rerun it.
- **4B**: Qwen3.5-4B with a LoRA adapter fine-tuned on DeepSeek's extractions of 11,642 corpus postings, run locally in 4-bit precision without merging the adapter, with greedy decoding and fixed batching. Two full runs are byte-identical.
- **GLM-5.3-Flash**: run through the exact July 2026 extractor code (same prompt, output schema, validation and normalization). The only changes concern the connection: the tool schema's `$ref` definitions are inlined because the API misreads them, which we verified leaves the schema semantically identical, and reasoning is set to its lowest effort because it cannot be disabled for this model. Greedy decoding. 300/300 postings succeeded.
- **Humans**: the blind annotations.

**Pool for real-data validation.** 4,774 DeepSeek-extracted postings that the 4B model never saw, in a fixed random order so that any prefix is a simple random sample. The analysis plans for the placebo and planted-change experiments were written and hashed before any model output on these postings existed.

---

## 4 How reliable is LLM skill extraction?

**Setup.** The test set contains 300 postings sampled from the corpus, stratified by industry, none of which was used to train the 4B model. Each was annotated blind (annotators never saw model output) following a written protocol; 67 postings were annotated independently by two annotators. Skill strings from all sources pass through the same deterministic normalizer before comparison. The instruments are (a) DeepSeek, the archived July-2026 extraction of the corpus (prompt and schema 1.2.0); (b) a 4B model fine-tuned on DeepSeek's corpus extractions and run locally in 4-bit precision; (c) GLM-5.3-Flash, run through the identical July extractor code (same prompt, schema and validation), with greedy decoding and reasoning effort set to "low" because thinking cannot be disabled for this model.

**Agreement.** Table 1 reports mean per-posting Jaccard similarity of skill sets on the 67 double-annotated postings, where every pair can be compared on the same documents.

| Pair (67 doubly annotated postings) | Mean Jaccard [95% CI] | Micro-F1 |
|---|---|---:|
| Annotator 1 vs. annotator 2 | 0.246 [0.208, 0.283] | 0.395 |
| Annotator vs. DeepSeek | 0.230–0.236 | 0.364–0.365 |
| Annotator vs. 4B | 0.232–0.235 | 0.374–0.375 |
| Annotator vs. GLM | 0.163–0.167 | 0.287–0.294 |
| DeepSeek vs. GLM (independent) | 0.295 [0.258, 0.334] | 0.435 |
| 4B vs. GLM (independent) | 0.294 [0.253, 0.335] | 0.431 |
| DeepSeek vs. 4B (distilled) | 0.523 [0.465, 0.581] | 0.652 |

*Table 1. Skill-set agreement. Ranges give the two annotators separately.*

Humans agree with each other about as much as they agree with DeepSeek or the 4B model, and two independent LLMs agree slightly more than two humans. On categorical fields the pattern is the same or stronger: occupational field κ is 0.65 between annotators and 0.76–0.79 between models; seniority level κ is 0.49 between annotators and 0.63–0.70 between models (all 300 postings for model pairs). The only pair that agrees much more is the 4B model and its teacher, which is expected from distillation and matters later (Section 7).

**The format, not the model.** Span-level skill annotation reaches substantially higher human agreement (Fleiss' κ 0.70–0.75 in SkillSpan, Zhang et al., 2022; strict span F1 0.53 in Chinese-SkillSpan). The difference is the unit: a span annotator marks text that is there, whereas a free-form list requires choosing names and granularity, which is exactly what LLM extraction pipelines output. Consistent with this, restricting each source's skills to those that appear verbatim in the posting raises the models' precision against the union of both annotators from 0.65 to 0.78 (DeepSeek), from 0.66 to 0.77 (4B) and from 0.53 to 0.72 (GLM), while recall falls by only 0.01–0.02.

**Accuracy is not a ranking.** Against the first annotator, no model dominates: GLM has the highest field accuracy (73.7%) but the lowest skill F1 (0.284 vs. 0.342 for DeepSeek and 0.347 for the 4B model). Leaving out each annotator in turn changes the field-accuracy ranking but not the level ranking, and the 4B model is equivalent to its teacher on per-posting skill F1 within ±0.015 (90% bootstrap interval of the difference [−0.015, +0.011]).

**A fixed instrument exists.** Two complete runs of the local 4B model on the 300 postings, a week apart, with identical weights (verified by a fingerprint of the loaded parameters), quantization, batching and hardware, produced byte-identical outputs on all 300 postings, even though the second run was interrupted and resumed in a new process. Hosted models offer no such guarantee [TBD: GLM same-model rerun].

---

## 5 Why instruments disagree

**Mechanism.** We decompose the skills on which two sources disagree, after normalization, with deterministic rules that only accept mechanically decidable relations: one name containing the other, names differing only by a generic suffix, character-level near-synonyms, and many-to-one regrouping. Anything else counts as a substantive disagreement. On the 67 doubly annotated postings, 56% of human–human disagreements are substantive, against 50% for DeepSeek vs. GLM and 61% for DeepSeek vs. its distilled student; on all 300 postings DeepSeek vs. GLM is at 54%. The mechanically explainable half is dominated by containment ("English" vs. "English listening, speaking, reading and writing"). Humans and models disagree in the same ways.

**Normalization helps little.** Rule-based normalization and our constrained merging step raise cross-model Jaccard only from 0.218 to 0.264 [from earlier chapters], and, as Section 6 shows, a deliberately loose normalization leaves most per-skill shifts in place.

**Seniority is compressed toward the middle, at scale and without anchoring.** For the 8,792 corpus postings that state an experience requirement, an internship or a fresh-graduate cue, we assign seniority by a deterministic rule that agrees with the blind first annotation on 79.9% of the test postings where it applies. Against this rule, DeepSeek rates 57.9% of postings requiring one to two years as more senior than the rule (mean +0.66 levels), and 81.8% of those requiring eight years or more as less senior (−0.91 levels). Among postings without any such cue, it assigns "intermediate" to 49%.

---

## 6 Instrument switching manufactures change

**Why.** Let p_w be the true prevalence of a skill in window w, and let instrument m detect a present skill with probability s_m and report an absent one with probability f_m. Its expected reading is q_{m,w} = f_m + (s_m − f_m) p_w. If window 1 is read by instrument A and window 2 by B, the expected difference under no true change is (f_A − f_B) + (s_A − s_B − f_A + f_B) p, which is not zero unless the instruments coincide. This is differential misclassification, a classical source of bias in epidemiology [cite]. Because the bias does not shrink with sample size while the test statistic grows with √n, every skill whose readings differ between instruments eventually becomes a "significant change". In our gate simulations (Section [A3]), FDR control is lost once the instruments' omission rates differ by more than 0.24, 0.18, 0.12 or 0.08 at 100, 200, 500 or 1,000 postings per window.

**Direct evidence on identical postings.** Because the true prevalence of every skill is identical when two instruments read the same postings, any significant difference between their readings is a pure instrument effect, and it is exactly what a naive cross-window comparison would report as change. Table 2 tests each common skill (≥10 occurrences under either instrument) with an exact McNemar test and controls the FDR at 5%.

| Same 299–300 postings | Skills tested | Significantly different | Examples |
|---|---:|---:|---|
| DeepSeek → GLM | 38 | **10 (26%)** | communication skills 30% → 19%; sense of responsibility 18% → 9%; learning ability 14% → 7% |
| 4B → GLM | 35 | 10 (29%) | communication skills 32% → 19% |
| DeepSeek → 4B (distilled) | 36 | 0 (0%) | — |

*Table 2. Per-skill prevalence shifts caused by switching instruments on the same postings.*

Average omission rates hide this: against human annotation, DeepSeek and GLM differ in recall by only 0.043, below every critical threshold above, yet a quarter of the skills shift significantly. The gate tests skills one at a time, so it is the per-skill differences that matter. Some shifts are naming conventions ("沟通" vs. "沟通能力"), but most are not: after a deliberately loose normalization that strips generic suffixes (能力 "ability", 意识 "awareness", 精神 "spirit", 素养, 素质) and unifies 协作/合作 ("collaboration"), 9 of 33 common skills still differ significantly between DeepSeek and GLM. GLM simply lists fewer soft skills such as a sense of responsibility (18% vs. 9%) or learning ability (14% vs. 7%), and fewer tools such as Excel (9% vs. 5%). These are judgments about which requirements are worth listing, which no string normalization can undo. Two runs of the local 4B model, the same-instrument control, differ on none of 31 skills.

**Consequence.** In simulation, a naive comparison with a 0.10 difference in average sensitivity reports a false change in every replication at 300, 1,000 and 3,000 postings per window (FDR 1.00), whereas re-reading both windows with the same instrument keeps the FDR at 0.015–0.045. The same happens on real data, and at small samples. In an exploratory placebo on the 300 test postings (not pre-registered), we split the postings at random into two windows of about 150, read window 1 with archived DeepSeek and window 2 with GLM, and test the 200 most common skills. In 91.5% of 200 random splits the gate reports at least one change, 2.0 on average, although nothing changed. Reading both windows with GLM reports none. [TBD: the pre-registered placebo on 4,774 postings never seen by the 4B model, `t33_analysis_plan.md`.]

---

## 7 Comparing windows across an instrument switch

**Design.** Window 1 was read by the old instrument A, whose readings are archived; A may no longer be available. Window 2 is read by the new instrument B. We draw a simple random sample S of n postings from window 1 (N_1 postings) and read it with B. For each skill we estimate what B would read on all of window 1 by the two-phase (double-sampling) regression estimator (Neyman, 1938; Cochran, 1977)

  θ̂ = B̄_S + β̂ (Ā_{W1} − Ā_S),  β̂ = cov_S(A, B) / var_S(A),

which is the power-tuned prediction-powered estimator (PPI++; Angelopoulos, Duchi & Zrnic, 2023) with the new instrument, rather than human labels, as the target. We then compare θ̂ with B's reading of window 2 using a z statistic with variance σ̂²[(1 − ρ̂²)/n + ρ̂²/N_1] + σ̂²/N_2, and apply the same Benjamini–Hochberg procedure across skills as the production gate.

**What it assumes.** Two things: S is a probability sample from window 1, which the analyst controls; and B's error rates are the same in both windows, the assumption on which any same-instrument comparison already rests. It does not assume few false positives, it does not require A's errors to be stable, it does not require the instruments' errors to be independent, and it uses no human labels. For fixed β the estimator is design-unbiased for B's reading of window 1, so the comparison is a same-instrument comparison by construction.

**Sparse and new skills.** For skills that occur fewer than ten times in the bridge sample under A or B, the regression estimator's normal approximation breaks down (in simulation the z statistic of the λ = 1 estimator has standard deviation up to 2.1 for skills with 2–5% prevalence). For these skills we compare B's count in the bridge sample with B's count in window 2 by Fisher's exact test. This matters most for emerging skills, which are absent from the old window; declaring them untestable instead would make the bridge blind to precisely the changes monitoring is meant to catch.

**How much to re-read.** The bridge inflates the variance relative to re-reading all of window 1 by at most a factor 1 + ε when

  n / N_1 ≥ (1 − ρ²) / (1 + ε − ρ²),

where ρ is the posting-level correlation between the two instruments' readings of a skill. On our test set the median ρ over common skills is 0.665 between DeepSeek and GLM (re-read 53% of the old window for ε = 0.5, 36% for ε = 1) and 0.828 between DeepSeek and its distilled successor (39% and 24%). Rare skills have noisier and possibly lower ρ, so these are lower bounds on the cost of a full-vocabulary bridge.

**Alternatives.**
- *Ratio equating* (convert window 2 to A's scale with k = Ā_S / B̄_S) is cheaper but valid only if the instruments' false-positive structures are proportional. With precisions 0.65 and 0.80 it overstates a true 10% → 15% change by 27% even with infinite bridge samples, and its ratio estimator adds small-sample bias; in simulation its FDR is 0.17–0.41 with half of window 1 re-read.
- *Prediction-powered inference with human labels* (Angelopoulos et al., 2023; Egami et al., 2023) estimates true prevalence and needs no assumption about either instrument, but it requires gold labels in both windows; with 150 perfectly accurate labels per window its power stays at 0.10–0.22 regardless of window size, and real annotations are far from perfect (Section 4).
- *Gold-free latent-variable correction* (Egami & Shin, 2026) combines several instruments under conditional independence given the true label. Correlated errors break it: in our simulation, coupling two of three instruments the way distillation does biases estimated prevalence by −10% (coupling 0.5) to −20% (coupling 0.8). Our 4B model and its teacher agree nearly twice as much as independent instruments do (Jaccard 0.52 vs. 0.29), the same failure mode Said & Villaneau (2026) report for consensus among LLMs. Distillation therefore makes our bridge cheaper (higher ρ) while undermining latent-class corrections.

**Simulation.** With 200 skills per family, true prevalences between 2% and 40%, instruments differing by 0.10 in average sensitivity and with precisions 0.65 and 0.80, the regression bridge keeps the FDR at 0.010–0.070 across 300–3,000 postings per window and bridge fractions of 10–50%, versus 1.00 for the naive comparison. With half of window 1 re-read it recovers 70–80% of the power of a full re-read at 3,000 postings per window.

**Real data.** [TBD: (i) cross-instrument placebo on the 4,774-posting pool with DeepSeek → 4B and DeepSeek → GLM; (ii) planted-change experiment with twelve skills, six unseen by the 4B model, pre-registered in `t36_analysis_plan.md`.]

---

## 8 Recommendations for LLM-based labor-market monitoring

1. **Hold the instrument fixed and record it**: model, version string, prompt and schema version, decoding settings and dates. Prefer locally hosted weights; ours reproduce byte-identically.
2. **If the instrument must change, bridge it.** Re-read a random subsample of the old window with the new instrument, sized by the rule above, and use the two-phase regression estimator for common skills and an exact test for sparse and emerging ones. Never compare readings of different instruments directly, however large the samples.
3. **Evidence-anchored skill definitions help accuracy, not comparability.** Counting only skills stated verbatim in the posting raises agreement with human annotation, but it does not remove the switch effect: restricted this way, DeepSeek and GLM still differ significantly on 10 of 27 common skills, because they disagree about which stated requirements are worth listing. Anchoring is no substitute for a bridge.
4. **Do not validate an instrument by its agreement with a related model.** A distilled model agrees with its teacher because it copies its errors.
5. **Report the switch effect.** When changing instruments, publish per-skill prevalence differences on a shared calibration set, as in Table 2.

---

## References used in these sections (to be formatted)

- Angelopoulos, Bates, Fannjiang, Jordan, Zrnic (2023). Prediction-powered inference. *Science*.
- Angelopoulos, Duchi, Zrnic (2023). PPI++: Efficient prediction-powered inference. arXiv:2311.01453.
- Chen, Fang, Wang, Yang (2026). The Pulse Beneath the Job Title. arXiv:2608.26924.
- Chen, Zaharia, Zou (2023). How is ChatGPT's behavior changing over time? arXiv:2307.09009.
- Cochran (1977). *Sampling Techniques*, 3rd ed., ch. 12 (double sampling).
- De Santo, Malandri, Mercorio, Mezzanzanica, Nobani (2026). SkiLLens. EACL 2026 Industry Track.
- Egami, Hinck, Stewart, Wei (2023). Using imperfect surrogates for downstream inference (DSL). NeurIPS.
- Egami, Shin (2026). Debiased inference for AI-generated data without gold-standard labels. arXiv:2608.18294.
- Neyman (1938). Contribution to the theory of sampling human populations. *JASA* 33.
- Rony (2026). LLM meets job advertisements: Unmasking skill premia in the UK. UNU-MERIT WP 010.
- Said, Villaneau (2026). When LLM consensus diverges from human judgment. CAS @ LREC 2026.
- Zhang, Jensen, Sonniks, Plank (2022). SkillSpan. NAACL.
- Nakamura, Tan, Yean (2026). Observational equivalence of LLM and human annotation. arXiv:2609.22133.
- Zhang, Yang (2026). LLM-as-a-judge version shift: The instrument changed, not the standard. arXiv:2610.32986.
- [Chinese-SkillSpan, Messing 2026, Chen–Rambachan–Tamer 2026, differential misclassification references: see `artifacts/literature_review.md`.]

# Appendix A. Registration timeline

> Translated from `draft/appendix_A_registration.md` (as of 2026-11-13 05:35). Based on `registry/plan_sha256.txt` (append-only) and the commit history of branch `paper/econ`. Times are 2026-11-12 unless marked 11-13, UTC+8.
> Procedure: the SHA-256 hashes of the analysis plan, data files and scripts are written to the registry and pushed to the remote repository before any final result is produced; result files are registered after they are produced. The remote holds hashes and code; the full plan text is kept locally and its hash can be checked.

## A.1 What had been seen before the plan was fixed

| Seen | Content |
|---|---|
| Preliminary results of 2026-10-04 and 10-09 | Wage regressions with the baseline ruler only (DeepSeek, July archive); comparison of model levels with 1,267 levels from an interface review in which coders could see the model's answer |
| Inventories of 2026-11-10 and 11-12 | Each ruler's level distribution, pairwise cross-tabulations, agreement with the blind human codes, prevalence of skill categories; none involves wages |
| Dry runs of 2026-11-12 | Each analysis script run once on data with wages randomly shuffled, only to check the code |

Not seen: any wage regression using the vendor switch, the distilled successor, the other readings on the blind-coded sample, or the blind human levels.

## A.2 Timeline

| Time | Event | Commit pushed to the remote |
|---|---|---|
| 03:41:15 | Registered: analysis plan v2, hashes of the analysis sample and the panel, scripts e20–e23 and shared modules | 56bf1093 (pushed 03:41:27, before any final result) |
| 03:41:55 | Wrote the "note before seeing results" | pushed with the next commit |
| 03:42:25 | Final results of E21, E22, E23, each run once; hashes of the result files registered | 531c5bcf |
| 03:44:38 | Plan change 1: registered E24 (rank-based wage gradient, exploratory), reading rules in the script header | 531c5bcf (pushed before E24's final result) |
| 03:44:42 | E24 final result, run once | 764a02c5 |
| 03:45:43 | Plan change 2: registered E25 (dispersion across ten rulers, exploratory) | 764a02c5 (pushed before E25's final result) |
| 03:45:50 | E25 final result, run once | 11ef4f90 |
| 08:23:11 | Registered the summary and plotting scripts (read existing results only, no new regressions) | 11ef4f90 |
| 08:29:13 | Plan change 3: registered E26 (standard errors clustered by firm, robustness) | 881fcefa (pushed before E26's final result) |
| 08:29:17 | E26 final result, run once | a0b5767e |
| 08:31:36 | The script that builds the analysis sample merged into the branch; the two data files it and e20 rebuild match the hashes registered at 03:41 byte for byte | a0b5767e |
| 08:33:11 | Plan change 4: registered E27 (paired bootstrap check of the analytic intervals, robustness) | 02b36946 (pushed before E27's final result) |
| 08:33:32 | E27 final result, run once | fdb4af9e |
| 11-13 00:13:12 | Registered E34 (reliability of the rulers themselves, no wages); plan change 5: registered E35 (skill counts, exploratory) | 387dbe0e (pushed before E35's final result) |
| 11-13 00:13:16 | E35 final result, run once | 82e988ea |
| 11-13 00:18:18 | Registered E36 (simulation of the mechanism, synthetic data) and Figure 5 | 81502c23 |
| 11-13 00:26:33 | Documents pushed after self-review (authorised by the user on 11-13) | 7884f37c |
| 11-13 00:28:14 | Plan change 6: registered E38 (decomposing the difference in premia across the two boundaries, exploratory) | 98f21270 (pushed before E38's final result) |
| 11-13 00:28:56 | E38 final result, run once | 3ee175b2 |
| 11-13 00:34:35 | elib.py: a self-test appended at the end of the file (existing functions unchanged) | 82e3bacc |
| 11-13 00:36:12 | Plan change 7: registered E39 (seniority as a control, exploratory) | 1ca469f3 (pushed before E39's final result) |
| 11-13 00:36:16 | E39 final result, run once | 5587ef1c |
| 11-13 00:45:17 | Registered E40 (AI pre-check of the extraction of stated requirements, no wages) | 9e879286 |
| 11-13 00:58:32 | Plan change 8: registered E41 (experience extraction v2, blind evaluation on a fresh sample, reruns of the analyses using experience, robustness); the fresh sample had not been drawn yet | b8fd973b (pushed before E41's blind evaluation and final result) |
| 11-13 01:02:49 | E41a blind evaluation (no wages; the hash of the local item-level judgments registered as well) | c3c7e38b |
| 11-13 01:03:30 | E41b final result, run once | c3c7e38b |
| 11-13 01:09:51 | Registered E42 (blind evaluation of the education extraction, no wages); the education clauses of the sample had not been read yet | 6f0c3d04 (pushed before the evaluation) |
| 11-13 01:11:08 | E42 blind evaluation (hash of the local item-level judgments registered as well) | 861038ef |
| 11-13 04:56:15 | Registered E43 (tools and instructions for the manual check; no manual results yet) | 7f8cb74b |
| 11-13 05:08:51 | E41a scoring extended by one item: Fisher exact test of the development set against the fresh sample (reads only texts and local judgments; the rest of the report unchanged word for word) | 848404e1 |
| 11-13 05:09:41 | E44, two data checks (no overlap of the training set with the pool or the blind-coded sample; no duplicate postings in the pool) | a0423685 |
| 11-13 05:16:48 | Registered the reproduction tool `ereproduce.py` | 3dfd5565 (pushed before the check) |
| 11-13 05:17 | Reproduction check: every registered analysis rerun in a scratch directory; 30 result files match their registered hashes byte for byte (`outputs/reproduce_check.md`) | 7b8f3a24 |
| 11-13 05:22:31 | Registered E45 (descriptive statistics of the three samples) | df10a3ed (pushed before E45's results) |
| 11-13 05:31:30 | Plan change 9: registered E46 (dropping one industry at a time, robustness) | 24aa4ca0 (pushed before E46's final result) |
| 11-13 05:32:06 | E46 final result, run once; reproduction check of E45 and E46: 4 files match (34 in total) | 31abbfb0 |
| 11-13 05:44:35 | Plan change 10: registered E47 (intern merged into the junior base group, robustness) | 233661aa (pushed before E47's final result) |
| 11-13 05:45:11 | E47 final result, run once; reproduction check: 2 files match (36 in total) | c7033bff |
| 11-13 06:03:33 | Registered E48 (premia converted into yuan per month, descriptive) | 50bf53d8 (pushed before E48's results) |
| 11-13 06:04:24 | E48 results; reproduction check: 2 files match (38 in total) | cdf29b86 |

## A.3 Which analyses are registered tests and which are not

| Analysis | Status |
|---|---|
| A1, A2 (E21), B1 (E22) | Registered tests, two-sided, Holm adjustment |
| The rest of E21 (distilled successor, skill categories, robustness, stated years, full sample), the rest of E22 (ten rulers, repeated run of the same model, added level definition), E23 (correction with blind codes) | Secondary or descriptive analyses listed in the plan |
| E24, E25 | Exploratory analyses added after the results above had been seen; registered before being run, reading rules written in the scripts in advance |
| E26, E27 | Robustness analyses added after the results had been seen (clustering by firm; paired bootstrap); registered before being run. Point estimates unchanged, only the interval method differs |
| E34 | Descriptive: pairwise level agreement among rulers, no wages |
| E35 | Exploratory analysis added after the results had been seen (skill counts); registered before being run, reading rules written in advance |
| E36 | Simulation on synthetic data, no real wages |
| E38 | Exploratory analysis added after the results had been seen (decomposition across the two boundaries); registered before being run, expectations written in advance |
| E39 | Exploratory analysis added after the results had been seen (seniority as a control); registered before being run, reading rules written in advance |
| E40 | Descriptive: AI pre-check of the extraction of stated requirements (not blind), no wages |
| E41 | Robustness analysis added after the results had been seen: improved experience extraction (v2), blind evaluation on a fresh sample, reruns with v2 of the analyses that use experience; registered before being run, reading rules written in advance |
| E42 | Descriptive: blind evaluation of the education extraction, no wages |
| E44, E45, E48 | Descriptive: data checks (training-set overlap, duplicate postings); descriptive statistics of the three samples; premia converted into yuan per month |
| E46, E47 | Robustness analyses added after the results had been seen (dropping one industry at a time; merging intern into junior); registered before being run, reading rules written in advance |

## A.4 Expectations that did not hold, and statements that were corrected

- "Skill categories that require judgement differ more between the two rulers": did not hold (S = +0.000, interval [−0.014, +0.016]).
- B1, "the baseline ruler's premium is higher than the human one": in the expected direction, but not significant.
- "With the level definition added, the coefficients move closer to the human ones": the point estimate moves in the expected direction (senior or above), but the interval includes zero.
- "The rank-based gradient is less affected by the ruler than the senior-or-above premium" (E25): did not meet the criterion set in advance.
- "Count variables become comparable after standardising within each ruler" (one of E35's reading rules): did not hold; they still differ by a factor of two after standardising.
- Draft v0 said "the distilled small model keeps the original model's boundaries"; the self-review changed this to "it moves only one boundary"; E38 then showed that it reclassifies postings at both boundaries with offsetting effects. Both corrections are recorded in `draft/self_review.md`.
- E40 reported that "about 98% of the extracted years are correct": the judge could see the extracted values, so this may be too high; E41's blind evaluation on another set of postings gives 83% for v1's extracted values (Fisher exact test, p = 0.03; the two sets differ, so not all of the gap need come from seeing the values).
- e04's documentation says "ranges take the lower bound", but another pattern also counted a range's upper bound as a requirement and then took the maximum ("1–3 years of work experience" coded as 3 years). v2 fixes this, and E41b's reruns include the fix.
- The draft said "the education coefficients are essentially unaffected": in the rerun with v2, the distilled successor's "master's or above" just crosses the "affected" threshold (reading rule R2 is recorded as "changed", as fixed in advance), so the statement became "change little".

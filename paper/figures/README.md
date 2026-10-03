# 论文插图

> 由 `scripts/s5_figures.py` 生成。PDF 为矢量版（投稿用），PNG 为预览版。
> 配色经 dataviz 验证器在白色背景上验证通过（色盲安全、对比度达标）。
> 静态论文插图：无交互、无暗色模式。每张图的数据表见对应的 `artifacts/*.md`。

---

## Figure 1 · `fig1_agreement_vs_matching.pdf`

**建议图注（英文）**：

> **Cross-model agreement is low under every matching criterion that does not over-merge.**
> Mean Jaccard between the skill sets that two LLMs extract from the *same* job posting
> (same prompt, schema and normalizer), under six matching criteria. Blue: criteria whose
> false-merge rate on 100 human-labelled skill pairs is ≤ 5%; orange: > 5%. The grey band
> marks cross-model agreement reported in other domains (0.53–0.94). Only criteria that
> merge a large share of human-judged *different* skills reach the band.
> Values are on the 10 replay examples with stored skill lists; exact-match agreement on
> all 29 replay pairs is 0.249.

**要点**：所有可信口径（蓝）都停在 0.40–0.50，落在文献区间左侧；能伸进灰带的只有误合并严重的口径（橙）。

**数据**：`artifacts/matching_sensitivity.md`、`artifacts/semantic_matching.md`

---

## Figure 2 · `fig2_fdr_vs_asymmetry.pdf`

**建议图注（英文）**：

> **Differential extraction error breaks FDR control, and more data makes it worse.**
> Monte-Carlo false-discovery proportion of the count-free change gate (two-proportion
> z-test + Benjamini–Hochberg at q = 0.05) when no skill truly changes, as a function of
> the difference in miss rates between the two time windows. Each curve is a window size.
> Equal miss rates (non-differential error) keep FDR controlled; any difference
> (differential error) inflates it, faster for larger windows. Dotted line: the asymmetry
> implied by our measured cross-model agreement (≈ 0.060).
> Simulation calls the repository's own test and BH implementations.

**要点**：实测 0.060 处四条曲线都还接近零，但 n=1000 的曲线紧接着在 0.06–0.08 之间越过 q=0.05——**我们就在临界线边上**。

**数据**：`artifacts/fdr_under_noise.md`、`artifacts/fdr_threshold.md`、`artifacts/jaccard_to_epsilon.md`

> ⚠️ 正文必须引用流行病学的**差异性 vs 非差异性错分**——这条曲线是那个经典结论在
> 多重检验下的量化体现，不是我们发现的新原理。见 `artifacts/literature_review.md` §2.4。

---

## 配色

| 图 | 用途 | 颜色 | 验证结果 |
|---|---|---|---|
| 图 1 | 两态分类 | `#2a78d6` / `#eb6834` | 全部通过（CVD ΔE 24.7，正常视觉 ΔE 33.6） |
| 图 2 | 有序色阶（n） | `#86b6ef` `#3987e5` `#1c5cab` `#0d366b` | 全部通过（单一色相、亮度单调、浅端对比 2.11:1） |

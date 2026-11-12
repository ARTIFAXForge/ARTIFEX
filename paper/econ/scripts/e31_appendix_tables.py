# -*- coding: utf-8 -*-
"""E31 · 把已登记结果里的全表拼成附录 B、C、D（只读 outputs/ 里的 JSON，不做新的计算）。

附录 B  稳健性全表（E21 的十种设定，加按企业聚类和配对自助法；有 E41 的结果时，再加经验年限用 v2 重算的三行）
附录 C  十一个技能类别的溢价（E21 的 M2）
附录 D  盲标样本上的十把尺子（E22、E25）
用法：python e31_appendix_tables.py
"""
from __future__ import annotations

import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402

LABELS = {"M1": "主设定（M1）", "M3": "加学历、经验年限控制（M3）", "M2": "加技能类别（M2）", "M1_y_lo": "工资用区间下限",
          "M1_y_hi": "工资用区间上限", "M1_no_pay_number": "去掉正文写了薪酬数字的广告", "M1_exp_stated": "只用原文写明年限的广告",
          "M1_exp_not_stated": "只用原文没写年限的广告", "M1_big3_cities": "只用广州、深圳、上海", "M1_no_remote_hire": "去掉「异地招聘」"}


def load(tag: str) -> dict:
    return json.load(io.open(os.path.join(epaths.OUT, tag + ".json"), encoding="utf-8"))


def ci(v) -> str:
    return f"{elib.fmt(v['d'], sign=True)} [{elib.fmt(v['lo'], sign=True)}, {elib.fmt(v['hi'], sign=True)}]"


def main() -> int:
    e21, e22, e25, e26, e27 = (load(t) for t in ("e21_pool_rulers", "e22_t5_blind", "e25_ruler_dispersion", "e26_cluster_by_firm", "e27_bootstrap_check"))
    f, N = elib.fmt, epaths.RULER_NAMES
    L = ["# 附录 B–D　全表\n", "> 由 `scripts/e31_appendix_tables.py` 从已登记的结果拼出，不含新的计算。系数是对数点；方括号里是 95% 置信区间。\n",
         "## 附录 B　稳健性：换厂商 − 基准（验证池）\n",
         "| 设定 | 条数 | 基准的「中级」 | 差 | 基准的「高级及以上」 | 差 |", "|---|---:|---:|---|---:|---|"]
    for key, lab in LABELS.items():
        b, d = e21[key]["rulers"]["ds_jul"], e21[key]["diff_vs_ds_jul"]["glm53_pool"]
        L.append(f"| {lab} | {e21[key]['n']:,} | {f(b['intermediate']['b'])} | {ci(d['intermediate'])} | {f(b['senior_plus']['b'])} | {ci(d['senior_plus'])} |")
    c, b_ = e26["pool"]["glm53_vs_ds_jul"], e27["pool_glm53_vs_ds_jul"]
    m1 = e21["M1"]["rulers"]["ds_jul"]
    L.append(f"| 主设定，标准误按企业聚类 | {e26['pool']['n']:,} | {f(m1['intermediate']['b'])} | {ci(c['intermediate']['clustered'])} | {f(m1['senior_plus']['b'])} | {ci(c['senior_plus']['clustered'])} |")
    L.append(f"| 主设定，配对自助法 | {e26['pool']['n']:,} | {f(m1['intermediate']['b'])} | {f(b_['intermediate']['d'], sign=True)} [{f(b_['intermediate']['ci_boot'][0], sign=True)}, {f(b_['intermediate']['ci_boot'][1], sign=True)}] | "
             f"{f(m1['senior_plus']['b'])} | {f(b_['senior_plus']['d'], sign=True)} [{f(b_['senior_plus']['ci_boot'][0], sign=True)}, {f(b_['senior_plus']['ci_boot'][1], sign=True)}] |")
    v2_note = ""
    if os.path.exists(os.path.join(epaths.OUT, "e41_years_robustness.json")):
        e41 = load("e41_years_robustness")
        for key, lab in (("M3", "加学历、经验年限控制（M3），年限用 v2"), ("M1_exp_stated", "只用原文写明年限的广告（年限用 v2）"),
                         ("M1_exp_not_stated", "只用原文没写年限的广告（年限用 v2）")):
            b, d = e41[key]["rulers"]["ds_jul"], e41[key]["diff_vs_ds_jul"]["glm53_pool"]
            L.append(f"| {lab} | {e41[key]['n']:,} | {f(b['intermediate']['b'])} | {ci(d['intermediate'])} | {f(b['senior_plus']['b'])} | {ci(d['senior_plus'])} |")
        v2_note = "；最后三行用改进的经验年限提取（v2，E41）重算与年限有关的三个设定"
    L += ["", f"注：前十行是分析计划里列明的稳健性检验；按企业聚类、配对自助法两行是看过结果之后追加的{v2_note}。", "",
          "## 附录 C　十一个技能类别的溢价（验证池，M2）\n",
          "| 类别 | 基准 | 换厂商 | 蒸馏的后继 | 换厂商 − 基准 | 蒸馏的后继 − 基准 |", "|---|---:|---:|---:|---|---|"]
    for cat in elib.DK:
        r = e21["M2"]["rulers"]
        L.append(f"| {elib.DK_CN[cat]} | " + " | ".join(f"{f(r[m][cat]['b'], sign=True)} ({f(r[m][cat]['se'])})" for m in ("ds_jul", "glm53_pool", "b4_pool"))
                 + f" | {ci(e21['M2']['diff_vs_ds_jul']['glm53_pool'][cat])} | {ci(e21['M2']['diff_vs_ds_jul']['b4_pool'][cat])} |")
    L += ["", "注：括号里是稳健标准误。区间未作多重检验校正。", "",
          "## 附录 D　盲标样本上的十把尺子\n", f"每把尺子都读出等级的 {e22['multiverse']['n']} 条，按抽样设计加权。\n",
          "| 尺子 | 与人工一致率 | κ | 中级 | 中级：与人工的差 | 高级及以上 | 高级及以上：与人工的差 | 按排序换算的梯度 | R² |", "|---|---:|---:|---:|---|---:|---|---:|---:|"]
    mv = e22["multiverse"]
    for m in ["human"] + [k for k in mv["rulers"] if k != "human"]:
        r, d = mv["rulers"][m], mv["diff_vs_human"].get(m)
        L.append(f"| {N[m]} | {f(d['agreement']) if d else '—'} | {f(d['kappa']) if d else '—'} | {f(r['intermediate']['b'])} ({f(r['intermediate']['se'])}) | {ci(d['intermediate']) if d else '—'} | "
                 f"{f(r['senior_plus']['b'])} ({f(r['senior_plus']['se'])}) | {ci(d['senior_plus']) if d else '—'} | {f(e25['rulers'][m]['ridit_slope'])} | {f(r['r2'])} |")
    rb = e22["rerun_baseline"]
    L += ["", f"注：同一个模型运行两次（GLM-5.3 第 2 次 − 第 1 次）的差：中级 {ci(rb['intermediate'])}，高级及以上 {ci(rb['senior_plus'])}。"]
    out = os.path.join(epaths.ECON, "draft", "appendix_BCD_tables.md")
    elib.write_text(out, "\n".join(L))
    print("写出", os.path.relpath(out, epaths.ECON))
    return 0


LABELS_EN = {"M1": "Main specification (M1)", "M3": "Adding education and experience controls (M3)", "M2": "Adding skill categories (M2)",
             "M1_y_lo": "Lower bound of the wage range", "M1_y_hi": "Upper bound of the wage range",
             "M1_no_pay_number": "Excluding postings with pay figures in the text", "M1_exp_stated": "Only postings stating years of experience",
             "M1_exp_not_stated": "Only postings not stating years", "M1_big3_cities": "Only Guangzhou, Shenzhen and Shanghai",
             "M1_no_remote_hire": "Excluding \"remote hiring\" postings"}
DK_EN = {"social": "Social", "character": "Character", "cognitive": "Cognitive", "computer": "Computer (office software)",
         "software": "Software (programming)", "writing": "Writing", "customer_service": "Customer service",
         "project_management": "Project management", "people_management": "People management", "financial": "Financial", "language": "Language"}
RULER_EN = {"human": "Blind human coding", "ds_jul": "Baseline (DeepSeek, July archive)", "glm53_pool": "Vendor switch (GLM-5.3)",
            "b4_pool": "Distilled successor", "glm53_r1": "GLM-5.3, run 1", "glm53_r2": "GLM-5.3, run 2", "glm47_r1": "GLM-4.7",
            "ds_nov": "Same name, November", "ds_nov_nothink": "Same name, November, no thinking", "glm53_newpipe": "GLM-5.3, new pipeline",
            "glm53_deflevel": "GLM-5.3, level definition", "glm47_deflevel": "GLM-4.7, level definition", "b4_r1": "Distilled successor"}


def main_en() -> int:
    """与 main() 同样的表，英文标签，写到 draft/appendix_BCD_tables_en.md（中文版不受影响）。"""
    e21, e22, e25, e26, e27 = (load(t) for t in ("e21_pool_rulers", "e22_t5_blind", "e25_ruler_dispersion", "e26_cluster_by_firm", "e27_bootstrap_check"))
    f = elib.fmt
    L = ["# Appendices B–D: full tables\n",
         "> Assembled by `scripts/e31_appendix_tables.py --lang en` from the registered results; no new computation. Coefficients are in log points; 95% confidence intervals in brackets.\n",
         "## Appendix B. Robustness: vendor switch − baseline (validation pool)\n",
         "| Specification | Postings | Baseline: intermediate | Difference | Baseline: senior or above | Difference |", "|---|---:|---:|---|---:|---|"]
    for key, lab in LABELS_EN.items():
        b, d = e21[key]["rulers"]["ds_jul"], e21[key]["diff_vs_ds_jul"]["glm53_pool"]
        L.append(f"| {lab} | {e21[key]['n']:,} | {f(b['intermediate']['b'])} | {ci(d['intermediate'])} | {f(b['senior_plus']['b'])} | {ci(d['senior_plus'])} |")
    c, b_ = e26["pool"]["glm53_vs_ds_jul"], e27["pool_glm53_vs_ds_jul"]
    m1 = e21["M1"]["rulers"]["ds_jul"]
    L.append(f"| Main specification, standard errors clustered by firm | {e26['pool']['n']:,} | {f(m1['intermediate']['b'])} | {ci(c['intermediate']['clustered'])} | {f(m1['senior_plus']['b'])} | {ci(c['senior_plus']['clustered'])} |")
    L.append(f"| Main specification, paired bootstrap | {e26['pool']['n']:,} | {f(m1['intermediate']['b'])} | {f(b_['intermediate']['d'], sign=True)} [{f(b_['intermediate']['ci_boot'][0], sign=True)}, {f(b_['intermediate']['ci_boot'][1], sign=True)}] | "
             f"{f(m1['senior_plus']['b'])} | {f(b_['senior_plus']['d'], sign=True)} [{f(b_['senior_plus']['ci_boot'][0], sign=True)}, {f(b_['senior_plus']['ci_boot'][1], sign=True)}] |")
    v2_note = ""
    if os.path.exists(os.path.join(epaths.OUT, "e41_years_robustness.json")):
        e41 = load("e41_years_robustness")
        for key, lab in (("M3", "M3, experience from the improved extraction (v2)"), ("M1_exp_stated", "Only postings stating years (v2)"),
                         ("M1_exp_not_stated", "Only postings not stating years (v2)")):
            b, d = e41[key]["rulers"]["ds_jul"], e41[key]["diff_vs_ds_jul"]["glm53_pool"]
            L.append(f"| {lab} | {e41[key]['n']:,} | {f(b['intermediate']['b'])} | {ci(d['intermediate'])} | {f(b['senior_plus']['b'])} | {ci(d['senior_plus'])} |")
        v2_note = "; the last three rows rerun the three specifications that involve experience with the improved extraction (v2, E41)"
    L += ["", f"Notes: The first ten rows are the robustness checks listed in the analysis plan; the rows with firm-clustered standard errors and the paired bootstrap were added after the results had been seen{v2_note}.", "",
          "## Appendix C. Premia of all eleven skill categories (validation pool, M2)\n",
          "| Category | Baseline | Vendor switch | Distilled successor | Vendor switch − baseline | Distilled successor − baseline |", "|---|---:|---:|---:|---|---|"]
    for cat in elib.DK:
        r = e21["M2"]["rulers"]
        L.append(f"| {DK_EN[cat]} | " + " | ".join(f"{f(r[m][cat]['b'], sign=True)} ({f(r[m][cat]['se'])})" for m in ("ds_jul", "glm53_pool", "b4_pool"))
                 + f" | {ci(e21['M2']['diff_vs_ds_jul']['glm53_pool'][cat])} | {ci(e21['M2']['diff_vs_ds_jul']['b4_pool'][cat])} |")
    L += ["", "Notes: Robust standard errors in parentheses. Intervals are not adjusted for multiple testing.", "",
          "## Appendix D. The ten rulers on the blind-coded sample\n", f"The {e22['multiverse']['n']} postings that every ruler reads, weighted by the sampling design.\n",
          "| Ruler | Agreement with humans | κ | Intermediate | Intermediate: difference from humans | Senior or above | Senior or above: difference from humans | Rank-based gradient | R² |",
          "|---|---:|---:|---:|---|---:|---|---:|---:|"]
    mv = e22["multiverse"]
    for m in ["human"] + [k for k in mv["rulers"] if k != "human"]:
        r, d = mv["rulers"][m], mv["diff_vs_human"].get(m)
        L.append(f"| {RULER_EN[m]} | {f(d['agreement']) if d else '—'} | {f(d['kappa']) if d else '—'} | {f(r['intermediate']['b'])} ({f(r['intermediate']['se'])}) | {ci(d['intermediate']) if d else '—'} | "
                 f"{f(r['senior_plus']['b'])} ({f(r['senior_plus']['se'])}) | {ci(d['senior_plus']) if d else '—'} | {f(e25['rulers'][m]['ridit_slope'])} | {f(r['r2'])} |")
    rb = e22["rerun_baseline"]
    L += ["", f"Notes: Difference between two runs of the same model (GLM-5.3 run 2 − run 1): intermediate {ci(rb['intermediate'])}, senior or above {ci(rb['senior_plus'])}."]
    out = os.path.join(epaths.ECON, "draft", "appendix_BCD_tables_en.md")
    elib.write_text(out, "\n".join(L))
    print("写出", os.path.relpath(out, epaths.ECON))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_en() if "--lang" in sys.argv and sys.argv[sys.argv.index("--lang") + 1] == "en" else main())

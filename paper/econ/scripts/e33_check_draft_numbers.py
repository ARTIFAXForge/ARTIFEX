# -*- coding: utf-8 -*-
"""E33 · 核对初稿里的数字：每个数字都从已登记的结果文件里重新取出、按初稿的写法取整，看初稿里有没有这个写法。

只读 outputs/ 的 JSON 和 draft/draft_v0.md，不做新的计算。打印每一项，最后报告对不上的条数。
用法：python e33_check_draft_numbers.py [稿子路径]
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epaths  # noqa: E402


def load(tag: str) -> dict:
    return json.load(io.open(os.path.join(epaths.OUT, tag + ".json"), encoding="utf-8"))


def s(x: float, nd: int = 3, sign: bool = False) -> str:
    """按初稿的写法：负号用 U+2212，正号可选。"""
    if 0 < abs(x) < 0.5 * 10 ** -nd:                       # 取整后会变成 0 的数，多写一位，免得看不出符号
        nd += 1
    t = f"{abs(x):.{nd}f}"
    if x < 0 and float(t) != 0:
        return "−" + t
    return ("+" + t) if sign else t


def ci(lo: float, hi: float, nd: int = 3) -> str:
    return f"[{s(lo, nd, True)}, {s(hi, nd, True)}]"


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(epaths.ECON, "draft", "draft_v0.md")
    text = io.open(path, encoding="utf-8").read().replace("-", "−") if False else io.open(path, encoding="utf-8").read()
    e21, e22, e23, e24, e25, e26, e27, e28, e29 = (load(t) for t in ("e21_pool_rulers", "e22_t5_blind", "e23_dsl_frame", "e24_rank_gradient",
                                                                    "e25_ruler_dispersion", "e26_cluster_by_firm", "e27_bootstrap_check",
                                                                    "e28_boundaries_by_years", "e29_summary"))
    cov = load("panel_coverage")
    r1, d1 = e21["M1"]["rulers"], e21["M1"]["diff_vs_ds_jul"]
    checks = [
        ("M1 基准 中级", s(r1["ds_jul"]["intermediate"]["b"])), ("M1 基准 高级", s(r1["ds_jul"]["senior_plus"]["b"])),
        ("M1 GLM 中级", s(r1["glm53_pool"]["intermediate"]["b"])), ("M1 GLM 高级", s(r1["glm53_pool"]["senior_plus"]["b"])),
        ("M1 4B 中级", s(r1["b4_pool"]["intermediate"]["b"])), ("M1 4B 高级", s(r1["b4_pool"]["senior_plus"]["b"])),
        ("R² 基准", s(r1["ds_jul"]["r2"])), ("R² GLM", s(r1["glm53_pool"]["r2"])), ("R² 4B", s(r1["b4_pool"]["r2"])),
        ("A1 区间", ci(d1["glm53_pool"]["senior_plus"]["lo"], d1["glm53_pool"]["senior_plus"]["hi"])),
        ("A2 区间", ci(d1["glm53_pool"]["intermediate"]["lo"], d1["glm53_pool"]["intermediate"]["hi"])),
        ("A1 差", s(d1["glm53_pool"]["senior_plus"]["d"])), ("A2 差", s(d1["glm53_pool"]["intermediate"]["d"])),
        ("4B 中级 区间", ci(d1["b4_pool"]["intermediate"]["lo"], d1["b4_pool"]["intermediate"]["hi"])),
        ("4B 高级 区间", ci(d1["b4_pool"]["senior_plus"]["lo"], d1["b4_pool"]["senior_plus"]["hi"])),
        ("百分比 基准 高级", f"{e29['premium_percent']['ds_jul']['senior_plus']:.0f}%"),
        ("百分比 GLM 高级", f"{e29['premium_percent']['glm53_pool']['senior_plus']:.0f}%"),
        ("企业聚类 A1", ci(e26["pool"]["glm53_vs_ds_jul"]["senior_plus"]["clustered"]["lo"], e26["pool"]["glm53_vs_ds_jul"]["senior_plus"]["clustered"]["hi"])),
        ("企业聚类 A2", ci(e26["pool"]["glm53_vs_ds_jul"]["intermediate"]["clustered"]["lo"], e26["pool"]["glm53_vs_ds_jul"]["intermediate"]["clustered"]["hi"])),
        ("企业数", f"{e26['pool']['firms']:,}"),
        ("自助法 A1", ci(*e27["pool_glm53_vs_ds_jul"]["senior_plus"]["ci_boot"])),
        ("自助法 A2", ci(*e27["pool_glm53_vs_ds_jul"]["intermediate"]["ci_boot"])),
        ("全样本 中级", s(e21["full_sample"]["M1"]["rulers"]["ds_jul"]["intermediate"]["b"])),
        ("全样本 高级", s(e21["full_sample"]["M1"]["rulers"]["ds_jul"]["senior_plus"]["b"])),
        ("ridit 基准", s(e24["pool"]["ridit"]["ds_jul"]["b"])), ("ridit GLM", s(e24["pool"]["ridit"]["glm53_pool"]["b"])),
        ("ridit 差 区间", ci(e24["pool"]["ridit"]["glm53_pool"]["diff_vs_ref"]["lo"], e24["pool"]["ridit"]["glm53_pool"]["diff_vs_ref"]["hi"])),
        ("每档斜率差占比", f"{100 * e24['pool']['step']['glm53_pool']['relative']:.0f}%"),
        ("B1 区间", ci(e22["primary"]["B1"]["lo"], e22["primary"]["B1"]["hi"])), ("B1 p", f"{e22['primary']['B1']['p']:.3f}"),
        ("B1 所需盲标", "680"),
        ("人工两两一致率", f"{100 * e22['human_human']['agreement']:.0f}%"), ("人工两两 κ", f"{e22['human_human']['kappa']:.2f}"),
        ("人工两两条数", str(e22["human_human"]["both_valid"])),
        ("补定义 一致率", f"{100 * e22['multiverse']['diff_vs_human']['glm53_deflevel']['agreement']:.0f}%"),
        ("补定义 高级 差", ci(e22["multiverse"]["diff_vs_human"]["glm53_deflevel"]["senior_plus"]["lo"], e22["multiverse"]["diff_vs_human"]["glm53_deflevel"]["senior_plus"]["hi"])),
        ("重跑 高级 差", ci(e22["rerun_baseline"]["senior_plus"]["lo"], e22["rerun_baseline"]["senior_plus"]["hi"])),
        ("离散度 中级", f"{100 * e25['relative_sd']['intermediate']:.1f}%"), ("离散度 高级", f"{100 * e25['relative_sd']['senior_plus']:.1f}%"),
        ("离散度 ridit", f"{100 * e25['relative_sd']['ridit_slope']:.1f}%"),
        ("高级溢价范围", f"{s(e25['range']['senior_plus'][0])} 到 {s(e25['range']['senior_plus'][1])}"),
        ("ridit 范围", f"{s(e25['range']['ridit_slope'][0])} 到 {s(e25['range']['ridit_slope'][1])}"),
        ("品格出现率 基准", f"{100 * cov['category_share_pool']['ds_jul']['character']:.1f}%"),
        ("品格出现率 GLM", f"{100 * cov['category_share_pool']['glm53_pool']['character']:.1f}%"),
        ("S 区间", ci(*e21["soft_vs_tech"]["glm53_pool"]["ci95"])),
        ("校正后 高级 极差", s(e23["spread_senior_plus"]["dsl"])), ("不校正 高级 极差", s(e23["spread_senior_plus"]["naive"])),
        ("只用盲标 高级", s(e23["gold_only"]["senior_plus"]["b"])),
        ("年限梯度 3–4", s(e21["years_gradient"]["3-4"]["b"])), ("年限梯度 5+", s(e21["years_gradient"]["5+"]["b"])),
        ("年限梯度 0", s(e21["years_gradient"]["0"]["b"])),
        ("3–4 年 判高级 基准", f"{100 * e28['pool']['by_years']['3-4']['rulers']['ds_jul']['senior_plus']:.0f}%"),
        ("3–4 年 判高级 GLM", f"{100 * e28['pool']['by_years']['3-4']['rulers']['glm53_pool']['senior_plus']:.0f}%"),
        ("5+ 年 判高级 基准", f"{100 * e28['pool']['by_years']['5+']['rulers']['ds_jul']['senior_plus']:.0f}%"),
        ("5+ 年 判高级 GLM", f"{100 * e28['pool']['by_years']['5+']['rulers']['glm53_pool']['senior_plus']:.0f}%"),
        ("1–2 年 判中级 基准", f"{100 * e28['pool']['by_years']['1-2']['rulers']['ds_jul']['intermediate']:.0f}%"),
        ("1–2 年 判中级 GLM", f"{100 * e28['pool']['by_years']['1-2']['rulers']['glm53_pool']['intermediate']:.0f}%"),
        ("盲标 1–2 年 人工判初级", f"{100 * e28['t5']['by_years']['1-2']['rulers']['human']['junior']:.0f}%"),
        ("盲标 1–2 年 基准判中级", f"{100 * e28['t5']['by_years']['1-2']['rulers']['ds_jul']['intermediate']:.0f}%"),
    ]
    # 11-13 自审后加进稿子的数字（E34、E35、蒸馏后继的改判）
    for tag in ("e34_ruler_reliability", "e35_skill_count"):
        if not os.path.exists(os.path.join(epaths.OUT, tag + ".json")):
            raise SystemExit(f"缺少 outputs/{tag}.json")
    e34, e35 = load("e34_ruler_reliability"), load("e35_skill_count")
    kp = {(p["a"], p["b"]): p for p in e34["key_pairs"]}
    b4c = e21["cell_means"]["b4_pool"]["by_cell"]
    c1, c2 = e35["C1_raw"], e35["C2_standardized"]
    checks += [
        ("重跑一致率", f"{100 * kp[('glm53_r1', 'glm53_r2')]['agreement']:.1f}%"), ("重跑 κ", f"{kp[('glm53_r1', 'glm53_r2')]['kappa']:.2f}"),
        ("换厂商一致率", f"{100 * kp[('ds_jul', 'glm53_r1')]['agreement']:.1f}%"), ("蒸馏一致率", f"{100 * kp[('ds_jul', 'b4_r1')]['agreement']:.1f}%"),
        ("人工两两一致率（一位小数）", f"{100 * e34['human_vs_human']['agreement']:.1f}%"),
        ("GLM-4.7 补定义前后与人工", f"{100 * e22['multiverse']['diff_vs_human']['glm47_deflevel']['agreement']:.1f}%"),
        ("排序相关", f"{e24['pool']['corr_with_ref']['glm53_pool']:.2f}"),
        ("4B 中级→初级 条数", str(b4c["intermediate|junior"]["n"])), ("4B 中级→初级 均值", f"{b4c['intermediate|junior']['mean_y']:.3f}"),
        ("4B 中级→高级", str(b4c["intermediate|senior_plus"]["n"])), ("4B 高级→中级", str(b4c["senior_plus|intermediate"]["n"])),
        ("技能数 基准", f"{e35['counts']['ds_jul']['mean']:.2f}"), ("技能数 GLM", f"{e35['counts']['glm53_pool']['mean']:.2f}"),
        ("技能数标准差 基准", f"{e35['counts']['ds_jul']['sd']:.2f}"), ("技能数标准差 GLM", f"{e35['counts']['glm53_pool']['sd']:.2f}"),
        ("每项技能 基准", f"{c1['rulers']['ds_jul']['count']['b']:.4f}"), ("每项技能 GLM", f"{c1['rulers']['glm53_pool']['count']['b']:.4f}"),
        ("每项技能 差", s(c1["diff_glm53_pool"]["d"], 4, True)), ("每项技能 差 区间", ci(c1["diff_glm53_pool"]["lo"], c1["diff_glm53_pool"]["hi"], 4)),
        ("标准化 基准", f"{c2['rulers']['ds_jul']['count']['b']:.3f}"), ("标准化 GLM", f"{c2['rulers']['glm53_pool']['count']['b']:.3f}"),
        ("标准化 差 区间", ci(c2["diff_glm53_pool"]["lo"], c2["diff_glm53_pool"]["hi"])),
        ("年限参照 5+", s(e21["years_gradient"]["5+"]["b"])),
    ]
    if os.path.exists(os.path.join(epaths.OUT, "e39_control_propagation.json")):
        e39 = load("e39_control_propagation")
        for k in ("edu_bachelor", "edu_master_plus", "exp_3_4", "exp_5_plus"):
            checks.append((f"表 6 {k} 不控制", s(e39["no_level_control"][k]["b"])))
            for m in ("ds_jul", "glm53_pool", "b4_pool"):
                checks.append((f"表 6 {k} {m}", s(e39["rulers"][m][k]["b"])))
        for m, k in (("glm53_pool", "exp_3_4"), ("b4_pool", "exp_5_plus")):
            d = e39["diff"][m][k]
            checks.append((f"控制变量传导 {m} {k}", f"{s(d['d'], 3, True)}"))
            checks.append((f"控制变量传导 {m} {k} 区间", ci(d["lo"], d["hi"])))
    if os.path.exists(os.path.join(epaths.OUT, "e41_years_robustness.json")):
        e41, ev = load("e41_years_robustness"), load("e41_extraction_eval")
        for v in ("v1", "v2"):
            for key, name in (("bucket_accuracy", "分档准确率"), ("recall", "召回率"), ("precision", "提取到的准确率")):
                checks.append((f"E41 盲评 {v} {name}", f"{100 * ev['fresh'][v][key]:.0f}%"))
        g = e41["years_gradient"]
        checks += [("E41 写明年限条数", f"{g['n']:,}"), ("E41 梯度 3–4", s(g["3-4"]["b"], 3, True)),
                   ("E41 梯度 5+", s(g["5+"]["b"], 3, True)), ("E41 梯度 0", s(g["0"]["b"]))]
        for m in ("ds_jul", "glm53_pool"):
            checks.append((f"E41 高级的平均年限 {m}", f"{e41['level_vs_years'][m]['senior_plus']['years_mean']:.2f}"))
        by = e41["boundaries"]["by_years"]
        checks += [("E41 写明 3–4 年条数", f"{by['3-4']['n']:,}"), ("E41 写明 1–2 年条数", f"{by['1-2']['n']:,}")]
        for m in ("ds_jul", "glm53_pool"):
            checks.append((f"E41 3–4 年判高级 {m}", f"{100 * by['3-4']['rulers'][m]['senior_plus']:.0f}%"))
            checks.append((f"E41 1–2 年判中级 {m}", f"{100 * by['1-2']['rulers'][m]['intermediate']:.0f}%"))
        for m, k in (("glm53_pool", "exp_3_4"), ("b4_pool", "exp_5_plus")):
            d = e41["propagation"]["diff"][m][k]
            checks.append((f"E41 传导 {m} {k}", s(d["d"])))
            checks.append((f"E41 传导 {m} {k} 区间", ci(d["lo"], d["hi"])))
        for key in ("M3", "M1_exp_stated", "M1_exp_not_stated"):
            for c in ("senior_plus", "intermediate"):
                checks.append((f"E41 {key} {c}", s(e41[key]["diff_vs_ds_jul"]["glm53_pool"][c]["d"])))
        if "v1_precision_dev_vs_fresh" in ev:
            checks.append(("E41 开发集对新样本 Fisher p", f"p = {ev['v1_precision_dev_vs_fresh']['fisher_p']:.2f}"))
    if os.path.exists(os.path.join(epaths.OUT, "e46_leave_one_industry.json")):
        e46 = load("e46_leave_one_industry")
        for key in ("A1", "A2"):
            checks += [(f"E46 {key} 最小", s(e46[key]["min"])), (f"E46 {key} 最大", s(e46[key]["max"]))]
    if os.path.exists(os.path.join(epaths.OUT, "e47_merge_intern.json")):
        e47 = load("e47_merge_intern")["diff_vs_ds_jul"]["glm53_pool"]
        for c in ("senior_plus", "intermediate"):
            checks += [(f"E47 {c}", s(e47[c]["d"])), (f"E47 {c} 区间", ci(e47[c]["lo"], e47[c]["hi"]))]
    if os.path.exists(os.path.join(epaths.OUT, "e45_descriptives.json")):
        e45 = load("e45_descriptives")
        for smp in ("full", "pool"):
            checks.append((f"E45 {smp} 月薪中位数", f"{e45[smp]['wage_median']:,}"))
            checks.append((f"E45 {smp} 三大城市占比", f"{100 * e45[smp]['big3']:.1f}%"))
    if os.path.exists(os.path.join(epaths.OUT, "e38_boundary_decomposition.json")):
        e38 = load("e38_boundary_decomposition")["rulers"]
        for m in ("glm53_pool", "b4_pool"):
            for c in ("intermediate", "senior_plus"):
                for part in ("lower_boundary", "upper_boundary", "total"):
                    v = e38[m][c][part]
                    checks.append((f"表 3b {m} {c} {part}", f"{s(v['d'], 3, True)} {ci(*v['ci95'])}"))
            for part in ("lower_boundary", "upper_boundary"):
                checks.append((f"表 3b {m} 改判条数 {part}", f"{e38[m]['moved_postings'][part]}"))
    for lv, name in (("intern", "实习"), ("junior", "初级"), ("intermediate", "中级"), ("senior_plus", "高级及以上")):
        for m in ("ds_jul", "glm53_pool", "b4_pool"):
            checks.append((f"表 1 {m} {name}", f"{100 * e21['level_vs_years'][m][lv]['share']:.1f}"))
    for cell, (n, y) in {"intermediate|junior": (509, None), "intermediate|intermediate": (1188, None), "intermediate|senior_plus": (375, None),
                         "junior|junior": (1306, None), "senior_plus|senior_plus": (553, None)}.items():
        v = e21["cell_means"]["glm53_pool"]["by_cell"][cell]
        checks.append((f"表 3 {cell} 条数", f"{v['n']:,}"))
        checks.append((f"表 3 {cell} 均值", f"{v['mean_y']:.3f}"))
    for c in ("cognitive", "social", "character", "computer", "software"):
        for m in ("ds_jul", "glm53_pool"):
            checks.append((f"表 5 {c} {m}", f"{s(e21['M2']['rulers'][m][c]['b'])} ({e21['M2']['rulers'][m][c]['se']:.3f})"))
    for m in ("human", "ds_jul", "ds_nov", "ds_nov_nothink", "glm47_r1", "glm53_r1", "glm53_r2", "glm53_newpipe", "glm53_deflevel", "glm47_deflevel", "b4_r1"):
        r = e22["multiverse"]["rulers"][m]
        checks.append((f"表 4 {m} 高级", f"{s(r['senior_plus']['b'])} ({r['senior_plus']['se']:.3f})"))
        checks.append((f"表 4 {m} ridit", f"{e25['rulers'][m]['ridit_slope']:.3f}"))
    for fam in ("ds_jul", "glm53", "b4"):
        for k in ("naive", "dsl"):
            v = e23["rulers"][fam][k]["senior_plus"]
            checks.append((f"表 6 {fam} {k}", f"{s(v['b'])} ({v['se']:.3f})"))
    checks += extra_checks(e21, e22, e25)
    bad = 0
    for label, want in checks:
        ok = any(c in text for c in [want] + variants(want))
        bad += not ok
        print(("  ok  " if ok else "  ✗✗  ") + f"{label:28s} {want}")
    print(f"\n共 {len(checks)} 项，初稿里找不到的 {bad} 项")
    return 0


def extra_checks(e21: dict, e22: dict, e25: dict) -> list:
    """11-13 补：稿子里原来没有核对的数（表 4、表 5、第 5.1、5.3、5.6、5.7、6 节，模拟，样本流失）。"""
    out = []
    mv = e22["multiverse"]
    for m, r in mv["rulers"].items():
        out.append((f"表 4 {m} 中级", f"{s(r['intermediate']['b'])} ({r['intermediate']['se']:.3f})"))
        d = mv["diff_vs_human"].get(m)
        if d:
            out.append((f"表 4 {m} 一致率", f"{d['agreement']:.3f}"))
            out.append((f"表 4 {m} 高级与人工的差", f"{s(d['senior_plus']['d'], 3, True)} {ci(d['senior_plus']['lo'], d['senior_plus']['hi'])}"))
    rob = [k for k in e21 if k.startswith("M1_") or k in ("M2", "M3")]
    for c in ("senior_plus", "intermediate"):
        ds = [e21[k]["diff_vs_ds_jul"]["glm53_pool"][c]["d"] for k in rob]
        out.append((f"第 5.1 节稳健性范围 {c}", f"{s(max(ds))} 到 {s(min(ds))}"))
    for key in ("D_intermediate_minus_ridit", "D_senior_minus_ridit"):
        D = e25[key]
        out.append((f"E25 {key}", f"{100 * D['D']:.1f}"))
        out.append((f"E25 {key} 区间", f"[{s(100 * D['ci95'][0], 1)}, {s(100 * D['ci95'][1], 1)}]"))
    c1, c2 = mv["rulers"]["glm53_r1"]["counts"], mv["rulers"]["glm53_r2"]["counts"]
    n1, n2 = sum(c1.values()), sum(c2.values())
    out += [("重跑 第 1 次 中级", f"{100 * c1['intermediate'] / n1:.1f}%"), ("重跑 第 2 次 中级", f"{100 * c2['intermediate'] / n2:.1f}%"),
            ("重跑 高级", f"{100 * c1['senior_plus'] / n1:.1f}%")]
    for c in ("cognitive", "social", "character", "computer", "software"):
        t = e21["M2"]["diff_vs_ds_jul"]["glm53_pool"][c]
        out += [(f"表 5 {c} 差", s(t["d"], 3, True)), (f"表 5 {c} p", f"{t['p']:.3f}")]
    e23 = load("e23_dsl_frame")
    out += [("第 5.6 节 中级极差 不校正", f"{e23['spread_intermediate']['naive']:.3f}"), ("第 5.6 节 中级极差 校正后", f"{e23['spread_intermediate']['dsl']:.3f}")]
    lv = e21["level_vs_years"]
    out += [("第 5.7 节 写明年限条数", f"{e21['years_gradient']['n']:,}"),
            ("第 5.7 节 高级的平均年限 DeepSeek", f"{lv['ds_jul']['senior_plus']['years_mean']:.2f}"),
            ("第 5.7 节 高级的平均年限 GLM", f"{lv['glm53_pool']['senior_plus']['years_mean']:.2f}")]
    e36 = load("e36_threshold_sim")["rulers"]
    out += [("模拟 GLM 高级", f"{e36['glm53_pool']['senior_plus']:.3f}"), ("模拟 4B 高级", f"{e36['b4_pool']['senior_plus']:.3f}"),
            ("模拟 梯度的变化", f"{100 * abs(e36['glm53_pool']['ridit_slope'] / e36['ds_jul']['ridit_slope'] - 1):.1f}%"),
            ("模拟 中级的变化", f"{100 * abs(e36['glm53_pool']['intermediate'] / e36['ds_jul']['intermediate'] - 1):.0f}%")]
    e35 = load("e35_skill_count")["counts"]
    e34 = load("e34_ruler_reliability")
    rerun = next(p for p in e34["key_pairs"] if {p["a"], p["b"]} == {"glm53_r1", "glm53_r2"})
    out += [("第 6 节 技能数 基准", f"{e35['ds_jul']['mean']:.1f}"), ("第 6 节 技能数 GLM", f"{e35['glm53_pool']['mean']:.1f}"),
            ("第 6 节 一致率 GLM-5.3", f"{100 * mv['diff_vs_human']['glm53_r1']['agreement']:.0f}%"),
            ("第 6 节 一致率 补等级定义", f"{100 * mv['diff_vs_human']['glm53_deflevel']['agreement']:.0f}%"),
            ("第 6 节 同模型重跑一致率", f"{100 * rerun['agreement']:.0f}%"),
            ("第 6 节 换厂商一致率", f"{100 * e34['matrix_agreement']['ds_jul']['glm53_r1']:.0f}%")]
    if os.path.exists(os.path.join(epaths.OUT, "e48_magnitude.json")):
        e48 = load("e48_magnitude")                          # 稿子里写约数：月薪取到百元，差额取到 50 元
        out += [("E48 初级月薪中位数", f"{e48['w0_median_junior']:,}"),
                ("E48 隐含高级月薪 基准", f"{round(e48['implied_senior_wage']['ds_jul'], -2):,}"),
                ("E48 隐含高级月薪 换厂商", f"{round(e48['implied_senior_wage']['glm53_pool'], -2):,}"),
                ("E48 每月差额", f"{int(round(e48['diff_glm53_vs_ds'] / 50.0) * 50):,}")]
    rid = load("e24_rank_gradient")["pool"]["ridit"]
    rel = sorted(abs(rid[m]["diff_vs_ref"]["d"]) / rid["ds_jul"]["b"] * 100 for m in ("glm53_pool", "b4_pool"))
    out.append(("第 6 节 梯度与基准的差", f"{rel[0]:.0f}% 到 {rel[1]:.0f}%"))
    flow = io.open(os.path.join(epaths.OUT, "sample_flow.md"), encoding="utf-8").read()
    for row in ("原始输入（两个来源）", "来源为数据分析.csv", "工资可解析为月薪（千/月、万/月、万/年）", "能对上语料快照（有大模型抽取结果）"):
        m = re.search(re.escape(row) + r" \| ([\d,]+) \|", flow)
        out.append((f"样本流失 {row}", m.group(1)))
    return out


def variants(want: str) -> list:
    """同一个数的等价写法：「A 到 B」也认「A to B」；负数 −x 也认「低 x」「x less」（稿子里说「低 0.135」「pay 0.135 less」）。"""
    out = []
    if " 到 " in want:
        out.append(want.replace(" 到 ", " to "))
    if want.startswith("−") and " " not in want:
        out += [f"低 {want[1:]}", f"{want[1:]} less"]
    return out


if __name__ == "__main__":
    raise SystemExit(main())

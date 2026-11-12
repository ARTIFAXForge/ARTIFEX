# -*- coding: utf-8 -*-
"""E30 · 画图（只读 outputs/ 里已登记的结果，不做新的计算）。

图 1  验证池：三把尺子的等级占比、分档溢价、按排序换算的梯度
图 2  盲标样本：十把尺子相对人工盲标的比值（中级溢价、高级及以上溢价、按排序换算的梯度）
图 3  T5 抽样框：三把尺子校正前后的溢价，和只用盲标的估计
图 4  原文写明同样年限的招聘，三把尺子各判成什么等级（只看读数）
图 5  模拟（合成数据）：只挪一条分界线时，分档溢价和按排序换算的梯度怎么变
配色：三把尺子固定用同一组颜色（蓝、橙、青绿；已用色盲模拟检查过两两可分），并配不同的标记形状和行标签，不只靠颜色区分。
用法（要 matplotlib；本机用 D:/python 3.13.1/python.exe）：python e30_figures.py [--lang zh|en]
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT, FIG = os.path.join(HERE, "outputs"), os.path.join(HERE, "figures")
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"          # 固定顺序：DeepSeek、GLM、蒸馏 4B
LEVEL_GREYS = ("#b0afa9", "#8a8983", "#5f5e5a", "#33322f")    # 实习 → 高级及以上（有序，单一色相）
FAMILY = {"ds_jul": (BLUE, "o"), "ds_nov": (BLUE, "o"), "ds_nov_nothink": (BLUE, "o"),
          "glm47_r1": (ORANGE, "s"), "glm53_r1": (ORANGE, "s"), "glm53_r2": (ORANGE, "s"), "glm53_newpipe": (ORANGE, "s"),
          "glm53_deflevel": (ORANGE, "s"), "glm47_deflevel": (ORANGE, "s"), "b4_r1": (AQUA, "^"),
          "glm53_pool": (ORANGE, "s"), "b4_pool": (AQUA, "^"), "glm53": (ORANGE, "s"), "b4": (AQUA, "^")}
T = {
    "zh": {
        "rulers": {"ds_jul": "DeepSeek（7 月存档）", "glm53_pool": "GLM-5.3", "b4_pool": "蒸馏 4B", "glm53": "GLM-5.3", "b4": "蒸馏 4B",
                   "ds_nov": "DeepSeek 同名（11 月）", "ds_nov_nothink": "DeepSeek 同名（11 月，不思考）", "glm47_r1": "GLM-4.7",
                   "glm53_r1": "GLM-5.3（第 1 次）", "glm53_r2": "GLM-5.3（第 2 次）", "glm53_newpipe": "GLM-5.3（新流程）",
                   "glm53_deflevel": "GLM-5.3（补等级定义）", "glm47_deflevel": "GLM-4.7（补等级定义）", "b4_r1": "蒸馏 4B"},
        "levels": ("实习", "初级", "中级", "高级及以上"), "inter": "中级", "senior": "高级及以上",
        "f1a": "各档招聘的占比", "f1b": "相对初级的工资溢价（对数点）", "f1c": "按排序换算的梯度（对数点）",
        "f2x": "相对人工盲标的比值（人工 = 1）", "f2a": "「中级」溢价", "f2b": "「高级及以上」溢价", "f2c": "按排序换算的梯度",
        "disp": "相对离散度", "f3x": "相对初级的工资溢价（对数点）", "naive": "不校正", "dsl": "用盲标校正（DSL 式）", "gold": "只用盲标（± 1.96 个标准误）",
        "fam": ("DeepSeek 系", "GLM 系", "蒸馏 4B"), "font": ["Microsoft YaHei", "SimHei", "DejaVu Sans"]},
    "en": {
        "rulers": {"ds_jul": "DeepSeek (July archive)", "glm53_pool": "GLM-5.3", "b4_pool": "Distilled 4B", "glm53": "GLM-5.3", "b4": "Distilled 4B",
                   "ds_nov": "DeepSeek same name (Nov.)", "ds_nov_nothink": "DeepSeek same name (Nov., no thinking)", "glm47_r1": "GLM-4.7",
                   "glm53_r1": "GLM-5.3 (run 1)", "glm53_r2": "GLM-5.3 (run 2)", "glm53_newpipe": "GLM-5.3 (new pipeline)",
                   "glm53_deflevel": "GLM-5.3 (level definition)", "glm47_deflevel": "GLM-4.7 (level definition)", "b4_r1": "Distilled 4B"},
        "levels": ("Intern", "Junior", "Intermediate", "Senior+"), "inter": "Intermediate", "senior": "Senior+",
        "f1a": "Share of postings by level", "f1b": "Wage premium over junior (log points)", "f1c": "Rank-based gradient (log points)",
        "f2x": "Ratio to the estimate from blind human labels (human = 1)", "f2a": "Intermediate premium", "f2b": "Senior+ premium",
        "f2c": "Rank-based gradient", "disp": "relative dispersion", "f3x": "Wage premium over junior (log points)", "naive": "Uncorrected",
        "dsl": "Corrected with blind labels (DSL-style)", "gold": "Blind labels only (± 1.96 s.e.)",
        "fam": ("DeepSeek family", "GLM family", "Distilled 4B"), "font": ["Arial", "DejaVu Sans"]},
}


def load(tag: str) -> dict:
    return json.load(io.open(os.path.join(OUT, tag + ".json"), encoding="utf-8"))


def style(ax, grid_axis="x"):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(INK2)
    ax.spines["bottom"].set_linewidth(0.6)
    ax.tick_params(axis="both", length=0, labelsize=8, colors=INK2)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def save(fig, name: str, lang: str):
    os.makedirs(FIG, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(FIG, f"{name}_{lang}.{ext}"), dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("写出", f"figures/{name}_{lang}.png / .pdf")


def fig1(L: dict, lang: str):
    e21, e24 = load("e21_pool_rulers"), load("e24_rank_gradient")
    rulers = ("ds_jul", "glm53_pool", "b4_pool")
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 2.2), sharey=True, gridspec_kw={"width_ratios": [1.05, 1.55, 0.9], "wspace": 0.1})
    unit = "（对数点）" if lang == "zh" else " (log points)"
    # (a) 等级占比：有序的灰阶，段间留白，段内标百分比
    ax = axes[0]
    for i, m in enumerate(rulers):
        left = 0.0
        for j, lv in enumerate(("intern", "junior", "intermediate", "senior_plus")):
            v = 100 * e21["level_vs_years"][m][lv]["share"]
            ax.barh(i, v, left=left, height=0.5, color=LEVEL_GREYS[j], edgecolor="white", linewidth=1.5)
            if v >= 8:
                ax.text(left + v / 2, i, f"{v:.0f}", ha="center", va="center", fontsize=7.5, color="white" if j >= 2 else INK)
            left += v
    ax.set_yticks(range(3), [L["rulers"][m] for m in rulers])
    ax.set_xlim(0, 100)
    ax.set_xlabel(L["f1a"] + ("（%）" if lang == "zh" else " (%)"), fontsize=8.5, color=INK)
    style(ax)
    ax.tick_params(axis="y", labelsize=8, colors=INK)
    ax.legend(handles=[Patch(facecolor=LEVEL_GREYS[j], label=L["levels"][j]) for j in range(4)], loc="lower left",
              bbox_to_anchor=(-0.02, 1.0), ncol=4, frameon=False, fontsize=7, handlelength=0.9, columnspacing=0.7, handletextpad=0.3,
              borderaxespad=0.2)
    # (b) 分档溢价：每把尺子一行，行内两个点（中级、高级及以上），同一条横轴
    ax = axes[1]
    for i, m in enumerate(rulers):
        color, mk = FAMILY[m]
        for col in ("intermediate", "senior_plus"):
            c = e21["M1"]["rulers"][m][col]
            ax.errorbar(c["b"], i, xerr=1.96 * c["se"], fmt=mk, color=color, markersize=6.5, elinewidth=1.8, capsize=0,
                        markeredgecolor="white", markeredgewidth=0.8)
            ax.text(c["b"], i + 0.3, f"{c['b']:+.2f}", ha="center", va="center", fontsize=7.5, color=INK)
    top = e21["M1"]["rulers"]["ds_jul"]
    ax.text(top["intermediate"]["b"], -0.52, L["inter"], ha="center", va="center", fontsize=8, color=INK2)
    ax.text(top["senior_plus"]["b"], -0.52, L["senior"], ha="center", va="center", fontsize=8, color=INK2)
    ax.set_xlim(0.1, 0.9)
    ax.set_xlabel(L["f1b"], fontsize=8.5, color=INK)
    style(ax)
    # (c) 按排序换算的梯度
    ax = axes[2]
    for i, m in enumerate(rulers):
        c = e24["pool"]["ridit"][m]
        color, mk = FAMILY[m]
        ax.errorbar(c["b"], i, xerr=1.96 * c["se"], fmt=mk, color=color, markersize=6.5, elinewidth=1.8, capsize=0,
                    markeredgecolor="white", markeredgewidth=0.8)
        ax.text(c["b"], i + 0.3, f"{c['b']:+.2f}", ha="center", va="center", fontsize=7.5, color=INK)
    ax.set_xlim(0.6, 1.2)
    ax.set_xlabel(L["f1c"].replace(unit, "") + chr(10) + unit.strip(), fontsize=8.5, color=INK)
    style(ax)
    axes[0].set_ylim(2.65, -0.8)
    for k, ax in enumerate(axes):
        ax.text(0.0 if k == 0 else 0.06, 1.16 if k == 0 else 1.03, "(" + "abc"[k] + ")", transform=ax.transAxes, fontsize=9, color=INK,
                fontweight="bold", ha="left", va="bottom")
    save(fig, "fig1_pool_rulers", lang)


def fig2(L: dict, lang: str):
    e25 = load("e25_ruler_dispersion")
    order = ("ds_jul", "ds_nov", "ds_nov_nothink", "glm47_r1", "glm53_r1", "glm53_r2", "glm53_newpipe", "glm53_deflevel", "glm47_deflevel", "b4_r1")
    h = e25["rulers"]["human"]
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 3.0), sharex=True, sharey=True, gridspec_kw={"wspace": 0.08})
    for k, (col, title) in enumerate((("intermediate", L["f2a"]), ("senior_plus", L["f2b"]), ("ridit_slope", L["f2c"]))):
        ax = axes[k]
        ax.axvline(1.0, color=INK2, linewidth=1.0)
        for i, m in enumerate(order):
            color, mk = FAMILY[m]
            ax.plot(e25["rulers"][m][col] / h[col], i, mk, color=color, markersize=6.5, markeredgecolor="white", markeredgewidth=0.8)
        ax.set_title(f"{title}\n{L['disp']} {100 * e25['relative_sd'][col]:.1f}%", fontsize=8.5, color=INK)
        style(ax)
    axes[0].set_yticks(range(len(order)), [L["rulers"][m] for m in order])
    axes[0].tick_params(axis="y", labelsize=7.5, colors=INK)
    axes[0].invert_yaxis()
    axes[0].set_xlim(0.65, 1.3)
    axes[1].set_xlabel(L["f2x"], fontsize=8.5, color=INK)
    fig.legend(handles=[Line2D([], [], marker=mk, color=c, linestyle="", markersize=6.5, label=lab)
                        for (c, mk), lab in zip(((BLUE, "o"), (ORANGE, "s"), (AQUA, "^")), L["fam"])],
               loc="lower center", bbox_to_anchor=(0.5, -0.1), ncol=3, frameon=False, fontsize=7.5)
    save(fig, "fig2_t5_rulers", lang)


def fig3(L: dict, lang: str):
    e23 = load("e23_dsl_frame")
    fams = ("ds_jul", "glm53", "b4")
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 2.6), sharey=True, gridspec_kw={"wspace": 0.08})
    for k, (col, title) in enumerate((("intermediate", L["inter"]), ("senior_plus", L["senior"]))):
        ax = axes[k]
        g = e23["gold_only"][col]
        ax.axvspan(g["b"] - 1.96 * g["se"], g["b"] + 1.96 * g["se"], color="#efeeea", zorder=0)
        ax.axvline(g["b"], color=INK2, linewidth=1.0, zorder=1)
        for i, f in enumerate(fams):
            color, mk = FAMILY[f]
            for j, kind in enumerate(("naive", "dsl")):
                c = e23["rulers"][f][kind][col]
                y = i * 3 + j
                ax.errorbar(c["b"], y, xerr=1.96 * c["se"], fmt=mk, color=color, markersize=6.5, elinewidth=1.8, capsize=0,
                            markerfacecolor="white" if kind == "naive" else color, markeredgecolor=color, markeredgewidth=1.3)
        ax.set_title(title, fontsize=8.5, color=INK)
        style(ax)
    ticks = [i * 3 + j for i in range(3) for j in range(2)]
    axes[0].set_yticks(ticks, [f"{L['rulers'][f]} · {L[kind]}" for f in fams for kind in ("naive", "dsl")])
    axes[0].tick_params(axis="y", labelsize=7.5, colors=INK)
    axes[0].invert_yaxis()
    fig.supxlabel(L["f3x"], fontsize=8.5, color=INK, y=-0.04)
    fig.legend(handles=[Line2D([], [], marker="o", color=INK2, linestyle="", markerfacecolor="white", markersize=6.5, label=L["naive"]),
                        Line2D([], [], marker="o", color=INK2, linestyle="", markersize=6.5, label=L["dsl"]),
                        Patch(facecolor="#efeeea", edgecolor=INK2, label=L["gold"])],
               loc="lower center", bbox_to_anchor=(0.5, -0.2), ncol=3, frameon=False, fontsize=7.5)
    save(fig, "fig3_correction", lang)


def fig4(L: dict, lang: str):
    """原文写明同样年限的招聘，三把尺子各判成什么等级（读 e28，只看读数）。"""
    e28 = load("e28_boundaries_by_years")["pool"]["by_years"]
    rulers = ("ds_jul", "glm53_pool", "b4_pool")
    buckets = ("0", "1-2", "3-4", "5+")
    titles = {"zh": {"0": "原文写 0 年（应届或不限）", "1-2": "原文写 1–2 年", "3-4": "原文写 3–4 年", "5+": "原文写 5 年及以上"},
              "en": {"0": "Text states 0 years", "1-2": "Text states 1–2 years", "3-4": "Text states 3–4 years", "5+": "Text states 5+ years"}}[lang]
    fig, axes = plt.subplots(1, 4, figsize=(7.4, 1.9), sharey=True, gridspec_kw={"wspace": 0.08})
    for k, b in enumerate(buckets):
        ax = axes[k]
        t = e28[b]
        for i, m in enumerate(rulers):
            left = 0.0
            for j, lv in enumerate(("intern", "junior", "intermediate", "senior_plus")):
                v = 100 * t["rulers"][m][lv]
                ax.barh(i, v, left=left, height=0.56, color=LEVEL_GREYS[j], edgecolor="white", linewidth=1.2)
                if v >= 12:
                    ax.text(left + v / 2, i, f"{v:.0f}", ha="center", va="center", fontsize=7, color="white" if j >= 2 else INK)
                left += v
        n = f"n = {t['n']:,}"
        ax.set_title(f"{titles[b]}\n{n}", fontsize=8, color=INK)
        ax.set_xlim(0, 100)
        ax.set_xticks([0, 50, 100], ["0", "50", "100" if k == len(buckets) - 1 else ""])   # 相邻两格的 100 和 0 不挤在一起
        style(ax)
    axes[0].set_yticks(range(3), [L["rulers"][m] for m in rulers])
    axes[0].tick_params(axis="y", labelsize=7.5, colors=INK)
    axes[0].invert_yaxis()
    fig.supxlabel(L["f1a"] + ("（%）" if lang == "zh" else " (%)"), fontsize=8.5, color=INK, y=-0.12)
    fig.legend(handles=[Patch(facecolor=LEVEL_GREYS[j], label=L["levels"][j]) for j in range(4)], loc="lower center",
               bbox_to_anchor=(0.5, -0.3), ncol=4, frameon=False, fontsize=7.5, handlelength=1.0, columnspacing=1.0)
    save(fig, "fig4_boundaries_by_years", lang)


def fig5(L: dict, lang: str):
    """模拟（读 e36，合成数据）：只挪一条分界线时，分档溢价和按排序换算的梯度怎么变。"""
    e36 = load("e36_threshold_sim")
    txt = {"zh": {"a": "只挪「高级及以上」的线", "b": "只挪「初级 / 中级」之间的线", "xa": "判为高级及以上的占比（%）", "xb": "判为初级的占比（%）",
                  "y": "相对初级的工资溢价（对数点）", "prem_s": "「高级及以上」溢价", "prem_i": "「中级」溢价", "ridit": "按排序换算的梯度"},
           "en": {"a": "Moving the senior-or-above boundary", "b": "Moving the junior/intermediate boundary", "xa": "Share read as senior or above (%)",
                  "xb": "Share read as junior (%)", "y": "Log points", "prem_s": "Senior-or-above premium", "prem_i": "Intermediate premium",
                  "ridit": "Rank-based gradient"}}[lang]
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 2.6), sharey=True, gridspec_kw={"wspace": 0.12})
    for ax, key, xkey, prem, plab, title, xlab, mark in ((axes[0], "sweep_senior", "senior_share", "senior_plus", txt["prem_s"], txt["a"], txt["xa"], (14.5, 21.6)),
                                                         (axes[1], "sweep_junior", "junior_share", "intermediate", txt["prem_i"], txt["b"], txt["xb"], (35.5, 42.7))):
        pts = e36[key]
        x = [100 * p[xkey] for p in pts]
        ax.plot(x, [p[prem] for p in pts], "-o", color=BLUE, markersize=4, linewidth=2)
        ax.plot(x, [p["ridit_slope"] for p in pts], "-s", color=ORANGE, markersize=4, linewidth=2)
        ax.text(x[-1], pts[-1][prem] - 0.07, plab, ha="right", va="top", fontsize=7.5, color=INK)
        ax.text(x[-1], pts[-1]["ridit_slope"] + 0.05, txt["ridit"], ha="right", va="bottom", fontsize=7.5, color=INK)
        for v in mark:
            ax.axvline(v, color=GRID, linewidth=1.2, zorder=0)
        ax.set_title(title, fontsize=8.5, color=INK)
        ax.set_xlabel(xlab, fontsize=8.5, color=INK)
        style(ax, grid_axis="y")
    axes[0].set_ylabel(txt["y"], fontsize=8.5, color=INK)
    axes[0].set_ylim(0.2, 1.25)
    save(fig, "fig5_threshold_sim", lang)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    a = ap.parse_args()
    L = T[a.lang]
    plt.rcParams["font.sans-serif"] = L["font"]
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["axes.unicode_minus"] = False
    fig1(L, a.lang)
    fig2(L, a.lang)
    fig3(L, a.lang)
    fig4(L, a.lang)
    fig5(L, a.lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

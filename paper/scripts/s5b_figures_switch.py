# -*- coding: utf-8 -*-
"""S5b · 论文插图（英文）：换了抽取模型会怎样、桥接要重抽多少

图 3：同一批 299 条岗位上，三个模型对最常见 20 个技能的抽取率（哑铃图）。DeepSeek 与 GLM 差异显著（配对 McNemar 精确检验，
      BH 5%，与 T35 同一实现）的技能名加粗并标星号。同一批岗位的真实出现率相同，所以差异全部来自换了模型。
图 4：设计型桥接要重抽旧窗口的比例 n/N ≥ (1 − ρ²)/(1 + ε − ρ²)，ε = 0.5、1 两条线；竖线标出 T35 测到的两对真实模型的 ρ 中位数。

配色：dataviz 参考配色的前三个分类槽位（#2a78d6 / #eb6834 / #1baf7a），已用验证器在浅色背景上按「所有两两」检查通过；
青色对比度不足 3:1，按规范配图例，并用点的形状作第二重编码。静态论文插图：无交互层、无暗色模式。

两步（读数据要后端的 Python，画图要装了 matplotlib 的 Python，本机两者不在同一个环境）：
  <后端 Python>      scripts/s5b_figures_switch.py --data    算出作图数据，写 figures/_fig3_fig4_data.json
  <有 matplotlib 的 Python> scripts/s5b_figures_switch.py      画图，写 figures/fig3_same_postings_shift.{pdf,png}、fig4_bridge_cost.{pdf,png}
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
ART = os.path.join(W, "artifacts")
FIG = os.path.join(W, "figures")
DATA = os.path.join(FIG, "_fig3_fig4_data.json")
TOP_N = 20

INK, INK2, GRID, CONNECT = "#0b0b0b", "#52514e", "#e6e5e1", "#c3c2b7"
SERIES = (("DeepSeek", "DeepSeek", "#2a78d6", "o"), ("GLM_r1", "GLM-5.3-Flash", "#eb6834", "D"),
          ("4B_r1", "4B (distilled from DeepSeek)", "#1baf7a", "s"))
GLOSS = {  # 图里用的英文名（规范化后的技能名 → 英文）
    "数据分析": "data analysis", "沟通能力": "communication skills", "责任心": "sense of responsibility",
    "抗压能力": "stress tolerance", "学习能力": "learning ability", "数据分析能力": "data analysis ability",
    "团队合作": "teamwork", "沟通协调能力": "communication & coordination", "c++": "C++", "python": "Python",
    "excel": "Excel", "执行力": "execution", "团队协作": "team collaboration", "办公软件": "office software",
    "协调能力": "coordination ability", "java": "Java", "c": "C", "项目管理": "project management",
    "逻辑思维能力": "logical thinking ability", "逻辑思维": "logical thinking",
}


def compute() -> int:
    spec = importlib.util.spec_from_file_location("t35", os.path.join(W, "scripts", "t35_instruments.py"))
    t35 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t35)                 # 复用 T35 的读入、规范化与配对检验，保证与报告一致
    preds = t35.t17.load_predictions()
    inst = {}
    for name, rows in preds.items():
        s = t35.short_name(name)
        if s in ("DeepSeek", "GLM_r1", "4B_r1"):
            inst[s] = {rid: r["_skills"] for rid, r in rows.items()}
    ids = sorted(set(inst["DeepSeek"]) & set(inst["GLM_r1"]) & set(inst["4B_r1"]))
    pp = t35.paired_prevalence(inst["DeepSeek"], inst["GLM_r1"], ids)
    sig = [r["skill"] for r in pp["top"][: pp["significant"]]]         # BH 拒绝的就是 p 最小的那几个
    keys = sorted({k for i in ids for k in inst["DeepSeek"][i]}, key=lambda k: -sum(k in inst["DeepSeek"][i] for i in ids))[:TOP_N]
    missing = [k for k in keys if k not in GLOSS]
    if missing:
        raise SystemExit(f"这些技能还没有英文名：{missing}")
    distilled = t35.paired_prevalence(inst["DeepSeek"], inst["4B_r1"], ids)
    rho = json.load(io.open(os.path.join(ART, "t35_instruments.json"), encoding="utf-8"))["rho"]
    o = {"n_postings": len(ids), "skills": keys, "significant_deepseek_vs_glm": sig,
         "tested_deepseek_vs_glm": pp["skills_tested"], "significant_deepseek_vs_4b": distilled["significant"],
         "tested_deepseek_vs_4b": distilled["skills_tested"],
         "rates_pct": {m: [round(100 * sum(k in inst[m][i] for i in ids) / len(ids), 2) for k in keys] for m, *_ in SERIES},
         "rho_median": {"DeepSeek vs GLM": rho["DeepSeek vs GLM_r1"]["rho_median"], "DeepSeek vs 4B": rho["4B_r1 vs DeepSeek"]["rho_median"]}}
    json.dump(o, io.open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"已写出 {os.path.relpath(DATA, W)}：{len(ids)} 条岗位，前 {TOP_N} 个技能里 {len(set(sig) & set(keys))} 个显著")
    return 0


def plot() -> int:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9,
        "axes.edgecolor": GRID, "axes.linewidth": 0.6, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0, "ytick.major.size": 0,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "grid.linestyle": "-",
        "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight",
    })
    d = json.load(io.open(DATA, encoding="utf-8"))
    keys, sig = d["skills"], set(d["significant_deepseek_vs_glm"])

    # 图 3
    y = np.arange(len(keys))[::-1]
    rates = {m: np.array(d["rates_pct"][m]) for m, *_ in SERIES}
    lo, hi = np.minimum.reduce(list(rates.values())), np.maximum.reduce(list(rates.values()))
    fig, ax = plt.subplots(figsize=(5.2, 5.0))
    ax.hlines(y, lo, hi, color=CONNECT, linewidth=1.2, zorder=1)
    for m, label, color, marker in SERIES:
        if m == "4B_r1":     # 蒸馏学生常与老师读数相同：空心方块套在蓝点外，不遮住它
            ax.scatter(rates[m], y, s=58, facecolors="none", edgecolors=color, marker=marker, linewidths=1.3, zorder=2, label=label)
        else:
            ax.scatter(rates[m], y, s=26, color=color, marker=marker, edgecolors="#fcfcfb", linewidths=0.8, zorder=3, label=label)
    ax.set_yticks(y)
    ax.set_yticklabels([GLOSS[k] + (" *" if k in sig else "") for k in keys])
    for tick, k in zip(ax.get_yticklabels(), keys):
        tick.set_color(INK if k in sig else INK2)
        tick.set_fontweight("bold" if k in sig else "normal")
    ax.set_xlabel("Share of postings in which the skill is extracted (%)")
    ax.set_xlim(0, hi.max() * 1.08)
    ax.grid(axis="y", visible=False)
    ax.set_title(f"Same {d['n_postings']} postings, three extractors: per-skill extraction rates", color=INK, loc="left")
    ax.legend(loc="lower right", fontsize=7, handletextpad=0.3, borderaxespad=0.2)
    ax.text(0, -0.10, f"* DeepSeek vs. GLM differ significantly (exact McNemar test, BH-FDR 5%):\n"
            f"   {len(sig)} of {d['tested_deepseek_vs_glm']} common skills; DeepSeek vs. its distilled 4B student: "
            f"{d['significant_deepseek_vs_4b']} of {d['tested_deepseek_vs_4b']}.\n"
            "   The true prevalence is the same for every extractor on the same postings.",
            transform=ax.transAxes, fontsize=6.5, color=INK2, va="top")
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"fig3_same_postings_shift.{ext}"))
    plt.close(fig)

    # 图 4
    rho = np.linspace(0, 0.95, 200)
    fig, ax = plt.subplots(figsize=(4.4, 2.9))
    for eps, color, label in ((0.5, "#2a78d6", "variance ≤ 1.5× full re-extraction (ε = 0.5)"),
                              (1.0, "#eb6834", "variance ≤ 2× full re-extraction (ε = 1)")):
        ax.plot(rho, 100 * (1 - rho ** 2) / (1 + eps - rho ** 2), color=color, linewidth=1.6, label=label)
    for text, r, ypos in (("DeepSeek vs. GLM\n(independent)", d["rho_median"]["DeepSeek vs GLM"], 4),
                          ("DeepSeek vs. 4B\n(distilled)", d["rho_median"]["DeepSeek vs 4B"], 70)):
        ax.axvline(r, color=CONNECT, linewidth=1.0, linestyle=(0, (3, 2)), zorder=0)
        ax.text(r - 0.012, ypos, f"{text}\nρ = {r:.2f}", ha="right", va="bottom", fontsize=6.5, color=INK2)
    ax.set_xlabel("Correlation ρ between old and new extractor readings, per skill")
    ax.set_ylabel("Share of old window to re-extract (%)")
    ax.set_ylim(0, 100)
    ax.set_xlim(0, 0.95)
    ax.set_title("Cost of a design-based bridge", color=INK, loc="left")
    ax.legend(loc="upper right", fontsize=6.5)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"fig4_bridge_cost.{ext}"))
    plt.close(fig)
    print("已写出 figures/fig3_same_postings_shift.{pdf,png}、figures/fig4_bridge_cost.{pdf,png}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", action="store_true", help="只算作图数据（要后端的 Python）")
    raise SystemExit(compute() if ap.parse_args().data else plot())

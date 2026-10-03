# -*- coding: utf-8 -*-
"""S5 · 论文主图（英文，投英文会议用）

图 1：跨模型一致性 vs 匹配口径（棒棒糖 + 文献区间带）
图 2：假发现比例 vs 漏抽率不对称度，按每窗样本量（有序蓝色阶）

配色已用 dataviz 验证器在白色背景上验证通过：
  图 1  #2a78d6 / #eb6834        分类两态，全部检查通过
  图 2  #86b6ef #3987e5 #1c5cab #0d366b   有序色阶，全部检查通过
静态论文插图：无交互层、无暗色模式（打印在白纸上）。
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
ART = os.path.join(W, "artifacts")
FIG = os.path.join(W, "figures")
os.makedirs(FIG, exist_ok=True)

# —— 复用 T8a 的字符口径定义，保证与报告一致 ——
spec = importlib.util.spec_from_file_location("t8a", os.path.join(W, "scripts", "t8a_matching_sensitivity.py"))
t8a = importlib.util.module_from_spec(spec)
_argv = sys.argv; sys.argv = [sys.argv[0]]
spec.loader.exec_module(t8a)
sys.argv = _argv

INK, INK2, GRID, BAND = "#0b0b0b", "#52514e", "#e6e5e1", "#f0efec"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9,
    "axes.edgecolor": GRID, "axes.linewidth": 0.6, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0, "ytick.major.size": 0,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "grid.linestyle": "-",
    "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight",
})


def gold_fm(pred_fn):
    gold = [json.loads(l) for l in io.open(os.path.join(paths.DATA, "dev_gold_recovered.jsonl"),
                                           encoding="utf-8") if l.strip()]
    fp = sum(1 for g in gold if not g["expected"] and pred_fn(g["left"], g["right"]))
    tn = sum(1 for g in gold if not g["expected"] and not pred_fn(g["left"], g["right"]))
    return fp / (fp + tn)


def fig1():
    ms = json.load(io.open(os.path.join(ART, "matching_sensitivity.json"), encoding="utf-8"))["summary"]
    sm = json.load(io.open(os.path.join(ART, "semantic_matching.json"), encoding="utf-8"))
    rs, cal = sm["replay_summary"], sm["calibration"]
    sweep = {round(r["t"], 2): r for r in cal["sweep"]}
    pick = lambda key: next(v["mean"] for k, v in rs.items() if key in k)
    rows = [
        ("Exact string", ms["exact"]["mean"], 0.0),
        ("Char: strip wrapper words", ms["stem"]["mean"], gold_fm(lambda a, b: t8a.stem(a) == t8a.stem(b))),
        ("Char: 2-gram Dice ≥ 0.5", ms["fuzzy50"]["mean"], gold_fm(lambda a, b: t8a.dice(a, b) >= 0.5)),
        ("bge-m3 cos ≥ 0.97 (zero FM on gold)", pick("零误合并"), sweep[0.97]["false_merge_rate"]),
        ("bge-m3 cos ≥ 0.85 (literature thr.)", pick("0.85"), sweep[0.85]["false_merge_rate"]),
        (f"bge-m3 cos ≥ {cal['best_f1']['t']:.2f} (best F1 on gold)", pick("最佳 F1"), cal["best_f1"]["false_merge_rate"]),
    ]
    valid_c, bad_c = "#2a78d6", "#eb6834"
    fig, ax = plt.subplots(figsize=(3.45, 2.35))
    ax.axvspan(0.53, 0.94, color=BAND, zorder=0, lw=0)
    ax.text(0.735, len(rows) + 0.15, "other domains\n(0.53–0.94)", ha="center", va="center",
            fontsize=6.2, color=INK2, linespacing=1.15)
    for i, (lab, v, fm) in enumerate(reversed(rows)):
        c = valid_c if fm <= 0.05 else bad_c
        ax.plot([0, v], [i, i], color=c, lw=1.6, solid_capstyle="round", zorder=2)
        ax.scatter([v], [i], s=34, color=c, edgecolor="white", linewidth=1.2, zorder=3)
        ax.text(v + 0.015, i, f"{v:.2f}  (FM {100*fm:.0f}%)", va="center", fontsize=6.5, color=INK)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in reversed(rows)], fontsize=6.8, color=INK)
    ax.set_xlim(0, 1.0)
    ax.set_ylim(-0.6, len(rows) + 0.65)
    ax.set_xlabel("Mean cross-model Jaccard (same JD, two LLMs)")
    ax.grid(axis="y", visible=False)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([], [], marker="o", color=valid_c, lw=1.6, ms=5, label="False-merge ≤ 5% on gold"),
                       Line2D([], [], marker="o", color=bad_c, lw=1.6, ms=5, label="False-merge > 5% on gold")],
              loc="lower center", bbox_to_anchor=(0.42, 1.0), ncol=2, fontsize=6.3,
              handlelength=1.4, columnspacing=1.2, borderaxespad=0.1)
    out = os.path.join(FIG, "fig1_agreement_vs_matching")
    fig.savefig(out + ".pdf"); fig.savefig(out + ".png", dpi=220)
    plt.close(fig)
    return rows


def fig2():
    d = json.load(io.open(os.path.join(ART, "fdr_threshold.json"), encoding="utf-8"))["results"]
    meas = json.load(io.open(os.path.join(ART, "jaccard_to_epsilon.json"), encoding="utf-8"))["rows"][-1]["asymmetry"]
    ramp = {"n100": "#86b6ef", "n200": "#3987e5", "n500": "#1c5cab", "n1000": "#0d366b"}
    fig, ax = plt.subplots(figsize=(3.45, 2.35))
    ax.axhline(0.05, color=INK2, lw=0.8, ls=(0, (3, 2)), zorder=1)
    ax.text(0.002, 0.075, "q = 0.05", fontsize=6.2, color=INK2, va="bottom")
    ax.axvline(meas, color=INK2, lw=0.8, ls=(0, (1, 1.5)), zorder=1)
    ax.text(meas + 0.005, 0.96, f"measured\n|ε₂−ε₁| ≈ {meas:.3f}", fontsize=6.2, color=INK2, va="top",
            linespacing=1.15)
    # 末端标签的纵向微调：n=100 的末端恰好落在 q=0.05 虚线上，上移避开
    nudge = {"n100": 0.055}
    for key, col in ramp.items():
        curve = d[key]["curve"]
        x = [c["asymmetry"] for c in curve]; y = [c["fdp"] for c in curve]
        ax.plot(x, y, color=col, lw=1.6, zorder=2, label=f"n = {key[1:]}")
        ax.scatter(x, y, s=10, color=col, edgecolor="white", linewidth=0.6, zorder=3)
        ax.text(x[-1] + 0.005, y[-1] + nudge.get(key, 0.0), f"n={key[1:]}", fontsize=6.2,
                color=INK, va="center")
    ax.set_xlim(0, 0.28); ax.set_ylim(0, 1.0)
    ax.set_xlabel("Miss-rate asymmetry between windows  |ε₂ − ε₁|")
    ax.set_ylabel("False discovery proportion")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.47, 1.0), ncol=4, fontsize=6.2,
              title="Postings per window", title_fontsize=6.2, handlelength=1.3,
              columnspacing=1.0, borderaxespad=0.1)
    out = os.path.join(FIG, "fig2_fdr_vs_asymmetry")
    fig.savefig(out + ".pdf"); fig.savefig(out + ".png", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    rows = fig1(); fig2()
    print("图 1 各行（值, 在 gold 上的误合并率）:")
    for lab, v, fm in rows:
        print("   %-40s %.4f  FM %.3f" % (lab, v, fm))
    print("已写出:", FIG)

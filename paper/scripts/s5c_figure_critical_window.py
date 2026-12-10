# -*- coding: utf-8 -*-
"""S5c · 论文插图（英文）图 5：窗口多大时，换模型就会被报成「变化」

数据是 T50（`artifacts/t50_critical_window_<pair>.json`）的逐技能临界窗口 n*：前后两窗各 n 条、窗 1 用旧尺子、窗 2 用新尺子时，
双侧 z 检验（α = 0.05，不做多重比较校正）把换尺子造成的偏移报成显著的概率达到 50% 所需的每窗条数。
画的是累积分布：横轴每窗条数（对数），纵轴 n* ≤ 横轴的技能占比，S 组（social、character）、T 组（computer、software）
和全部 200 个冻结技能各一条线，竖虚线标出每窗 1,000 条。4B 那一对（t50 --pair 4b）有了以后，自动加一个右栏。

配色：dataviz 参考配色的两个分类槽位（橙 #eb6834 = S、蓝 #2a78d6 = T），验证器在浅色背景上全部通过；全部技能用中性灰。
三条线在右上角汇到一起，线尾直接标名会重叠，所以只用图下的图例。静态论文插图：无交互层、无暗色模式。

用法（要装了 matplotlib 的 Python，如 D:\\interview-assistant\\.venv）：
  python scripts/s5c_figure_critical_window.py      → figures/fig5_critical_window.{pdf,png}
"""
from __future__ import annotations

import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
FIG = os.path.join(W, "figures")
CATS = os.path.join(W, "data", "t33", "skills_top200_categories.json")
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e6e5e1"
GROUPS = (("S", "soft skills (social, character)", "#eb6834", "-"), ("T", "technical (computer, software)", "#2a78d6", "-"),
          (None, "all 200 skills", INK2, (0, (3, 2))))
PAIRS = (("glm", "DeepSeek → GLM-5.3 (independent)"), ("4b", "DeepSeek → 4B (distilled)"))
MARK = 1000


def ecdf(values, grid):
    import numpy as np
    v = np.array([x if x is not None else np.inf for x in values], float)
    return np.array([100 * np.mean(v <= g) for g in grid])


def main() -> int:
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9,
        "axes.edgecolor": GRID, "axes.linewidth": 0.6, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0, "ytick.major.size": 0, "xtick.minor.size": 0,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "grid.linestyle": "-",
        "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight",
    })
    group_of = json.load(io.open(CATS, encoding="utf-8"))["group_of_skill"]
    pairs = [(p, t, json.load(io.open(os.path.join(W, "artifacts", f"t50_critical_window_{p}.json"), encoding="utf-8")))
             for p, t in PAIRS if os.path.exists(os.path.join(W, "artifacts", f"t50_critical_window_{p}.json"))]
    grid = np.logspace(1, 5, 400)
    fig, axes = plt.subplots(1, len(pairs), figsize=(4.6 * len(pairs), 3.0), sharey=True, squeeze=False)
    for ax, (pair, title, d) in zip(axes[0], pairs):
        rows = d["skills"]
        at_mark = {}
        for g, label, color, style in GROUPS:
            vals = [r["n_star"] for r in rows if g is None or group_of.get(r["skill"]) == g]
            y = ecdf(vals, grid)
            ax.plot(grid, y, color=color, linestyle=style, linewidth=1.6 if g else 1.2, label=f"{label} (n = {len(vals)})")
            at_mark[g] = float(ecdf(vals, [MARK])[0])
        ax.axvline(MARK, color=INK2, linewidth=0.8, linestyle=(0, (1, 2)), zorder=0)
        ax.text(MARK / 1.12, 97, f"{MARK:,} postings per window:\nsoft {at_mark['S']:.0f}%, all {at_mark[None]:.0f}%, "
                f"technical {at_mark['T']:.0f}%", fontsize=6.5, color=INK2, ha="right", va="top")   # 虚线左上角两栏都空着
        ax.set_xscale("log")
        ax.set_xlim(10, 1e5)
        ax.set_ylim(0, 100)
        ax.set_xlabel("Postings per window (log scale)")
        ax.set_title(title, color=INK, loc="left")
    axes[0][0].set_ylabel("Skills whose switch-induced shift\nis flagged as a change (%)")
    handles, labels = axes[0][0].get_legend_handles_labels()          # 线在右上角挤在一起：图例放到图下，不直接标线尾
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.02), ncol=3, fontsize=6.5, handlelength=2.2)
    fig.text(0.0, -0.08, "A skill counts once a two-sided z-test (α = 0.05, no correction for multiple tests) flags the shift with probability ≥ 0.5: "
             "n* = 2p̄(1−p̄)(1.96/δ)²,\nwhere δ is the change in prevalence caused only by switching the annotator (same 4,774 postings, "
             "200 skills frozen before the switch).", fontsize=6, color=INK2, va="top")
    os.makedirs(FIG, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"fig5_critical_window.{ext}"))
    plt.close(fig)
    print(f"已写出 figures/fig5_critical_window.{{pdf,png}}（{len(pairs)} 栏）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

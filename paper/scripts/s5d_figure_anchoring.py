# -*- coding: utf-8 -*-
"""S5d · 论文插图（英文）图 6：旧尺子的照抄率和换尺子后的稳定程度

数据是 T44（`artifacts/t44_h9_<pair>.json`，H9 预先登记）的逐技能两列：
  - 照抄率：旧尺子（DeepSeek 存档）抽到这个技能的岗位里，原文逐字出现的比例，换尺子之前就能算；
  - ρ：文档池 4,774 条上，新旧两把尺子对这个技能 0/1 读数的相关（两边各至少出现 10 次的 128 个技能）。
一个点一个技能，按 S 组（social、character）、T 组（computer、software）、其他着色；只给几个代表技能标名（英文译名写在 GLOSS 里）。
4B 那一对（t44 --pair 4b 的结果）有了以后，自动加一个右栏。

配色同图 5：dataviz 参考配色的两个分类槽位（橙 #eb6834 = S、蓝 #2a78d6 = T），其他用中性灰。点带一圈白边，重叠时分得开。
静态论文插图：无交互层、无暗色模式。

用法（要装了 matplotlib 的 Python，如 D:\\interview-assistant\\.venv）：
  python scripts/s5d_figure_anchoring.py      → figures/fig6_anchoring.{pdf,png}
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
INK, INK2, GRID, REST = "#0b0b0b", "#52514e", "#e6e5e1", "#8f8d87"
GROUPS = (("other", "other", REST), ("T", "technical: computer, software", "#2a78d6"),
          ("S", "soft: social, character", "#eb6834"))     # 先画其他，S、T 压在上面
PAIRS = (("glm", "DeepSeek → GLM-5.3 (independent)"), ("4b", "DeepSeek → 4B (distilled)"))
GLOSS = {"python": "Python", "责任心": "sense of responsibility", "沟通能力": "communication skills"}
# 标签相对点的位置（点）和对齐，每栏一套；右侧一列点很密，离点远的标签用细引线连回去。Word 等办公软件落在密集处，不标名。
# 4B 那栏的点整体偏上，两个标签放到顶上的空白处
LABEL_AT = {"glm": {"python": (-6, 0, "right", False), "责任心": (-12, -16, "right", True), "沟通能力": (4, 18, "left", True)},
            "4b": {"python": (-6, 0, "right", False), "责任心": (-36, 27, "right", True), "沟通能力": (-32, 37, "right", True)}}


def main() -> int:
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9,
        "axes.edgecolor": GRID, "axes.linewidth": 0.6, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0, "ytick.major.size": 0,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "grid.linestyle": "-",
        "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight",
    })
    group_of = json.load(io.open(CATS, encoding="utf-8"))["group_of_skill"]
    pairs = [(p, t, json.load(io.open(os.path.join(W, "artifacts", f"t44_h9_{p}.json"), encoding="utf-8")))
             for p, t in PAIRS if os.path.exists(os.path.join(W, "artifacts", f"t44_h9_{p}.json"))]
    fig, axes = plt.subplots(1, len(pairs), figsize=(4.6 * len(pairs), 3.4), sharey=True, squeeze=False)
    for ax, (pair, title, d) in zip(axes[0], pairs):
        rows = d["rows"]
        for g, label, color in GROUPS:
            pts = [r for r in rows if (group_of.get(r["skill"]) or "other") == g]
            ax.scatter([r["verbatim_rate"] for r in pts], [r["rho"] for r in pts], s=20, color=color,
                       edgecolors="white", linewidths=0.6, zorder=3 if g != "other" else 2, label=label)   # 两栏技能数不同，图例不写个数
        for r in rows:
            name = GLOSS.get(r["skill"].lower())
            if name:
                dx, dy, ha, line = LABEL_AT[pair][r["skill"].lower()]
                ax.annotate(name, (r["verbatim_rate"], r["rho"]), xytext=(dx, dy), textcoords="offset points",
                            ha=ha, va="center", fontsize=6.5, color=INK, zorder=4,
                            arrowprops=dict(arrowstyle="-", color=INK2, lw=0.5, shrinkA=1, shrinkB=3) if line else None)
        ax.set_xlim(0.1, 1.03)
        ax.set_ylim(0, 1.02)
        ax.set_xlabel("Verbatim rate under the old annotator")
        ax.set_title(f"{title}\nSpearman {d['spearman_verbatim_rho']:.2f}, one-sided permutation p = {d['p_one_sided']:.4f} "
                     f"({d['skills']} skills)", color=INK, loc="left", fontsize=8)
    axes[0][0].set_ylabel("Correlation between the readings\nof the old and new annotators (ρ)")
    handles, labels = axes[0][0].get_legend_handles_labels()
    order = [2, 1, 0]                                                    # 图例按 S、T、其他排
    fig.legend([handles[i] for i in order], [labels[i] for i in order], loc="upper center", bbox_to_anchor=(0.5, 0.0),
               ncol=3, fontsize=6.5, handletextpad=0.3)
    fig.text(0.0, -0.08, "Verbatim rate: share of the mentions of a skill by the old annotator that appear word for word in the posting,\n"
             "computed before the switch. ρ: correlation between the 0/1 readings of the skill by the two annotators on the same\n"
             "4,774 postings (skills mentioned at least 10 times by each annotator).", fontsize=6, color=INK2, va="top")
    os.makedirs(FIG, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"fig6_anchoring.{ext}"))
    plt.close(fig)
    print(f"已写出 figures/fig6_anchoring.{{pdf,png}}（{len(pairs)} 栏）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

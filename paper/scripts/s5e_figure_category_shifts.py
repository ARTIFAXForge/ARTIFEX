# -*- coding: utf-8 -*-
"""S5e · 论文插图（英文）图 7：所有换尺子对比的类别层变化（主图候选）

一行一组对比（同一批岗位、两边都成功的），一栏一个类别：social、character（软）、computer、software（技术）。
点 = 新尺子减旧尺子「抽到这一类技能的岗位比例」（百分点）；实心 = 这一行 13 个类别配对 McNemar + BH（q = 0.05）显著，
空心 = 不显著。数字全部取自已经看过的一次性分析结果，不重算：
  中文：文档池 DeepSeek → GLM-5.3（t42_h8_glm）、DeepSeek → 4B（t42_h8_4b，4B 那次分析做完后才有）、
        T5 上 GLM-4.7 → GLM-5.3（t46_u1）、同一对加了定义（t54 的 h8c_def）、
        7 月的 DeepSeek → 现在用同一个名字调用（t46_u2）和它关思考的附带一轮（t46_u2n）、
        同一个 GLM-5.3 从 7 月流程换成团队现行流程（t58_pipeline_switch，11-03 加）
  英文：GLM-4.7 → GLM-5.3、Qwen2.5-7B → Qwen3-8B，各在 SkillSpan、NYC Jobs、USAJOBS 上（t47_e2_*）；
        11-04 加：同一对 Qwen 加了定义（t60 的 per_data.*.def_e2，三份数据）、Qwen3-8B bf16 → 官方 AWQ 4 位（t62 的
        descriptive.nyc，只有 NYC）、Qwen3-8B → Qwen3.5-9B（t47_e2_*_qwen35，T61 改动 1，探索性，三份数据）
另有灰色参照：同一模型跑两遍（T5 上 GLM-5.3 r1 对 r2，NYC 上 Qwen3-8B r1 对 r2，11-04 加 NYC 上 Qwen3.5-9B r1 对 r2）。
这几行的类别差以前没算过，在这里用登记过的同一套代码（t42 的 h8()、t47 的 e2()）第一次算，只描述，不是检验。

分两步，因为算参照行要后端的 Python（artifex），作图要装了 matplotlib 的 Python：
  python scripts/s5e_figure_category_shifts.py --data   （后端 Python）→ figures/_fig7_data.json
  python scripts/s5e_figure_category_shifts.py          （如 D:\\interview-assistant\\.venv）→ figures/fig7_category_shifts.{pdf,png}
配色同图 5、图 6：软技能栏橙 #eb6834、技术栏蓝 #2a78d6，参照行中性灰。静态论文插图：无交互层、无暗色模式。
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import math
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
FIG = os.path.join(W, "figures")
DATA_JSON = os.path.join(FIG, "_fig7_data.json")
INK, INK2, GRID, REST = "#0b0b0b", "#52514e", "#e6e5e1", "#8f8d87"
SOFT, TECH = "#eb6834", "#2a78d6"
PANELS = (("social", "Social (soft)", SOFT), ("character", "Character (soft)", SOFT),
          ("computer", "Computer (technical)", TECH), ("software", "Software (technical)", TECH))
# (组, 这一对, 数据, 结果文件, 文件里类别表的位置, 种类[, 文件里岗位数的位置])；文件不在（4B 那次分析还没做）就先跳过这一行。
# 没写岗位数的位置就取顶层的 n_docs（是字典时取 "def"）。参照行没有结果文件，「位置」一栏写 reference_rows() 里的键。
ROWS = (
    ("zh", "DeepSeek → GLM-5.3", "pool", "t42_h8_glm.json", ("H8c", "categories"), "switch"),
    ("zh", "DeepSeek → 4B student (distilled)", "pool", "t42_h8_4b.json", ("H8c", "categories"), "switch"),
    ("zh", "GLM-4.7 → GLM-5.3", "test set", "t46_u1.json", ("h8", "H8c", "categories"), "switch"),
    ("zh", "GLM-4.7 → GLM-5.3, definitions stated", "test set", "t54_definition_arm.json", ("descriptive", "h8c_def"), "switch"),
    ("zh", "DeepSeek July → same name now", "test set", "t46_u2.json", ("h8", "H8c", "categories"), "switch"),
    ("zh", "DeepSeek July → same name, thinking off", "test set", "t46_u2n.json", ("h8", "H8c", "categories"), "switch"),
    ("zh", "GLM-5.3, July pipeline → current pipeline", "test set", "t58_pipeline_switch.json", ("descriptive", "h8", "H8c", "categories"),
     "switch"),
    ("zh", "GLM-5.3 run twice", "test set", None, "zh", "rerun"),
    ("en", "GLM-4.7 → GLM-5.3", "SkillSpan", "t47_e2_ss.json", ("E_H8c", "categories"), "switch"),
    ("en", "GLM-4.7 → GLM-5.3", "NYC Jobs", "t47_e2_nyc.json", ("E_H8c", "categories"), "switch"),
    ("en", "GLM-4.7 → GLM-5.3", "USAJOBS", "t47_e2_uj.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen2.5-7B → Qwen3-8B", "SkillSpan", "t47_e2_ss_qwen.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen2.5-7B → Qwen3-8B", "NYC Jobs", "t47_e2_nyc_qwen.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen2.5-7B → Qwen3-8B", "USAJOBS", "t47_e2_uj_qwen.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen2.5-7B → Qwen3-8B, definitions stated", "SkillSpan", "t60_english_definition.json",
     ("per_data", "ss", "def_e2", "categories"), "switch", ("per_data", "ss", "n_docs_def")),
    ("en", "Qwen2.5-7B → Qwen3-8B, definitions stated", "NYC Jobs", "t60_english_definition.json",
     ("per_data", "nyc", "def_e2", "categories"), "switch", ("per_data", "nyc", "n_docs_def")),
    ("en", "Qwen2.5-7B → Qwen3-8B, definitions stated", "USAJOBS", "t60_english_definition.json",
     ("per_data", "uj", "def_e2", "categories"), "switch", ("per_data", "uj", "n_docs_def")),
    ("en", "Qwen3-8B → 4-bit AWQ", "NYC Jobs", "t62_quantization.json", ("descriptive", "nyc", "categories"), "switch",
     ("Q2", "n_docs")),
    ("en", "Qwen3-8B → Qwen3.5-9B (exploratory)", "SkillSpan", "t47_e2_ss_qwen35.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen3-8B → Qwen3.5-9B (exploratory)", "NYC Jobs", "t47_e2_nyc_qwen35.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen3-8B → Qwen3.5-9B (exploratory)", "USAJOBS", "t47_e2_uj_qwen35.json", ("E_H8c", "categories"), "switch"),
    ("en", "Qwen3-8B run twice", "NYC Jobs", None, "en", "rerun"),
    ("en", "Qwen3.5-9B run twice", "NYC Jobs", None, "en35", "rerun"),
)
GROUPS = (("zh", "Chinese postings"), ("en", "English postings"))


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pick(cats: list) -> dict:
    keep = {c for c, _, _ in PANELS}
    return {r["unit"]: {"diff": r["diff"], "p": r["p"], "significant": r["significant"]} for r in cats if r["unit"] in keep}


def reference_rows() -> dict:
    """同一模型重跑的几行（只描述）：中文用 t46 的口径和 t42 的 h8()，英文用 t47 的 e2()，和对应的换尺子行同一套代码。
    英文两行：NYC 上 Qwen3-8B r1 对 r2（t47_e2_nyc_qwen 记着的那一对重跑），Qwen3.5-9B r1 对 r2（t47_e2_nyc_qwen35 记着的）。"""
    t46 = _load("t46", "t46_t5_pairs.py")
    t47 = _load("t47", "t47_english_pairs.py")
    if os.path.exists(t46.t42.CATS):
        preds = t46.t17.load_predictions()
        r1, r2 = t46.BASELINE
        ids = sorted(set(preds[r1]) & set(preds[r2]))
        group_of = json.load(io.open(t46.t42.CATS, encoding="utf-8"))["group_of_skill"]
        A = [t46.t42.t34.names(preds[r1][i].get("skills")) for i in ids]
        B = [t46.t42.t34.names(preds[r2][i].get("skills")) for i in ids]
        out = {"zh": {"n_docs": len(ids), "source": f"computed here: {r1} vs {r2}",
                      "categories": t46.t42.h8(A, B, group_of)["H8c"]["categories"]}}
    else:   # 冻结的 200 技能类别表是 t33 文档池数据，只在用户本机：沿用上一次 --data 在本机算出、11-01 已登记的那一行
        prev = next(r for r in json.load(io.open(DATA_JSON, encoding="utf-8"))["rows"] if r["group"] == "zh" and r["kind"] == "rerun")
        src = prev["source"]
        if "copied from" not in src:
            src += "; copied from the previous figures/_fig7_data.json (the frozen category file is only on the user's computer)"
        out = {"zh": {"n_docs": prev["n_docs"], "source": src, "categories": [{"unit": u, **v} for u, v in prev["categories"].items()]}}
    order = [json.loads(l)["record_id"] for l in io.open(os.path.join(t47.EN, t47.DATA["nyc"][0]), encoding="utf-8") if l.strip()]
    for key, file in (("en", "t47_e2_nyc_qwen.json"), ("en35", "t47_e2_nyc_qwen35.json")):
        q = json.load(io.open(os.path.join(paths.ARTIFACTS, file), encoding="utf-8"))
        (ra, _), (rb, _) = t47.readings(q["b"]), t47.readings(q["rerun"])
        eids = [i for i in order if i in ra and i in rb]
        out[key] = {"n_docs": len(eids), "source": f"computed here: {q['b']} vs {q['rerun']}",
                    "categories": t47.e2([ra[i] for i in eids], [rb[i] for i in eids])["E_H8c"]["categories"]}
    return out


def at(d, keys):
    for k in keys:
        d = d[k]
    return d


def collect() -> int:
    rows, pending, ref = [], [], reference_rows()
    for group, label, data, file, where, kind, *n_at in ROWS:
        if file is None:
            r = ref[where]
            rows.append({"group": group, "label": label, "data": data, "kind": kind, "n_docs": r["n_docs"],
                         "source": r["source"], "categories": pick(r["categories"])})
            continue
        p = os.path.join(paths.ARTIFACTS, file)
        if not os.path.exists(p):
            pending.append(file)
            continue
        d = json.load(io.open(p, encoding="utf-8"))
        if n_at:
            n = at(d, n_at[0])
        else:
            n = d["n_docs"]["def"] if isinstance(d["n_docs"], dict) else d["n_docs"]
        rows.append({"group": group, "label": label, "data": data, "kind": kind, "n_docs": n,
                     "source": f"artifacts/{file}: {'.'.join(where)}", "categories": pick(at(d, where))})
    out = {"rows": rows, "pending": pending, "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}}
    os.makedirs(FIG, exist_ok=True)
    json.dump(out, io.open(DATA_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已写出 figures/_fig7_data.json：{len(rows)} 行" + (f"；还没有：{', '.join(pending)}" if pending else ""))
    for r in rows:
        print(f"  {r['label']} · {r['data']} ({r['n_docs']})：" + "，".join(
            f"{c} {100 * v['diff']:+.1f}{'*' if v['significant'] else ''}" for c, v in r["categories"].items()))
    return 0


def draw() -> int:
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 7, "axes.titlesize": 7.5,
        "axes.edgecolor": GRID, "axes.linewidth": 0.6, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0, "ytick.major.size": 0,
        "legend.frameon": False, "figure.dpi": 200, "savefig.bbox": "tight",
    })
    d = json.load(io.open(DATA_JSON, encoding="utf-8"))
    items = []                                                           # (是不是组名, 文字, 行)
    for g, title in GROUPS:
        grp = [r for r in d["rows"] if r["group"] == g]
        if grp:
            items.append((True, title, None))
            items += [(False, f"{r['label']} · {r['data']} ({r['n_docs']:,})", r) for r in grp]
    ys = list(range(len(items)))[::-1]
    big = max(abs(v["diff"]) for r in d["rows"] for v in r["categories"].values())
    lim = 5 * math.ceil(100 * big / 5) + 2
    fig, axes = plt.subplots(1, len(PANELS), figsize=(7.2, 0.2 * len(items) + 0.9), sharey=True)
    for ax, (cat, title, color) in zip(axes, PANELS):
        ax.axvline(0, color=INK2, lw=0.6, zorder=1)
        for y, (head, _, r) in zip(ys, items):
            c = None if head else r["categories"].get(cat)
            if c is None:
                continue
            x, col = 100 * c["diff"], REST if r["kind"] == "rerun" else color
            ax.plot([0, x], [y, y], color=col, lw=1.0, zorder=2, solid_capstyle="butt")
            ax.scatter([x], [y], s=20, facecolor=col if c["significant"] else "white", edgecolor=col, linewidths=1.0, zorder=3)
        ax.set_xlim(-lim, lim)
        ax.set_xticks([t for t in range(-20, 21, 10) if abs(t) <= lim])
        ax.grid(axis="x", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        ax.set_title(title, color=INK, loc="left")
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels(["" if head else text for head, text, _ in items])
    for t, (head, _, r) in zip(axes[0].get_yticklabels(), items):
        if r is not None and r["kind"] == "rerun":
            t.set_color(REST)
            t.set_fontstyle("italic")
    axes[0].set_ylim(-0.7, len(items) - 0.3)
    fig.supxlabel("Change in the share of postings with at least one skill in the category (percentage points, new − old)",
                  fontsize=7, color=INK2, y=0.02)
    fig.canvas.draw()                                                    # 组名和最长的行名左对齐
    x0 = min(t.get_window_extent().x0 for t in axes[0].get_yticklabels() if t.get_text())
    fx = fig.transFigure.inverted().transform((x0, 0))[0]
    for y, (head, text, _) in zip(ys, items):
        if head:
            fy = fig.transFigure.inverted().transform(axes[0].transData.transform((0, y)))[1]
            fig.text(fx, fy, text, ha="left", va="center", fontsize=7, fontweight="bold", color=INK)
    handles = [Line2D([], [], ls="", marker="o", ms=4.5, mfc=INK2, mec=INK2, label="significant (paired McNemar, BH q = 0.05 within the row)"),
               Line2D([], [], ls="", marker="o", ms=4.5, mfc="white", mec=INK2, label="not significant"),
               Line2D([], [], ls="", marker="o", ms=4.5, mfc="white", mec=REST, label="grey: same model run twice (reference)")]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=3, fontsize=6.5, handletextpad=0.3)
    fig.text(fx, -0.1, "Each row compares two annotators on the same postings (count in brackets: postings both read). Categories follow "
             "Deming and Kahn; a posting\ncounts for a category if the annotator marked at least one skill in it. The grey rows "
             "are descriptive and were computed for this figure; the Qwen3.5-9B rows are exploratory.", fontsize=6, color=INK2, va="top")
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"fig7_category_shifts.{ext}"))
    plt.close(fig)
    print(f"已写出 figures/fig7_category_shifts.{{pdf,png}}（{len(d['rows'])} 行"
          + (f"；还没有 {', '.join(d['pending'])}" if d["pending"] else "") + "）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", action="store_true", help="汇总数字（要后端的 Python）；不加则按 _fig7_data.json 作图")
    return collect() if ap.parse_args().data else draw()


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""S5f · 「换尺子轻重」图（T65，只描述）：各种改动在同一批文本上让标签动了多少

按 artifacts/t65_switch_ladder_plan.md 执行。每一对读数（同一批文本、两边都成功的）算两个量：
  M1 = 被检验的标签里 BH 显著的比例（任一边出现 ≥ 10 次才检验；McNemar 精确检验，BH 0.05）
       GoEmotions 用 t46.full_paired（同表 2、T59 A1），NYC 用 t47.e2 的逐技能表（同 T55 Q1）
  M2 = 被检验的标签上 |出现率之差| 的平均（百分点），图的横轴
GoEmotions 的运行只认前两次尝试里的成功（t59_goemotions.load_labels）；NYC 用 t47.readings。
某一对的运行不存在就跳过，并记在 _ladder_data.json 的 missing 里。人工标注员那一档是看过 T59 以后加的参照：
两人都标过、且三次 T59 运行都读过的评论最多的 12 对（同 x01 第 1 项），画中位数和范围。

用法（在 paper/ 下，要后端能导入、要 matplotlib）：
  python scripts/s5f_figure_ladder.py              汇总数字 → figures/_ladder_data.json，再画 figures/fig_ladder.{pdf,png}
  python scripts/s5f_figure_ladder.py --self-test  合成数据
  python scripts/s5f_figure_ladder.py --compact    不重算，只按已有的 _ladder_data.json 画论文双栏版 fig_ladder_compact.{pdf,png}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import importlib.util
import io
import itertools
import json
import os
import random
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
GE = os.path.join(W, "data", "goemotions")
EN = os.path.join(W, "data", "english")
FIG = os.path.join(W, "figures")
DATA_JSON = os.path.join(FIG, "_ladder_data.json")
INK, INK2, GRID, REST, TECH = "#0b0b0b", "#52514e", "#e6e5e1", "#8f8d87", "#2a78d6"
TIERS = ("rerun", "quantization", "prompt edit", "version upgrade", "vendor switch", "human coder")
TIER_LABEL = {"rerun": "Same model run twice", "quantization": "Quantization (bf16 → 4-bit)", "prompt edit": "Prompt edit, same model",
              "version upgrade": "Version upgrade", "vendor switch": "Vendor switch", "human coder": "Swap one human coder (post hoc)"}
# (档, 图上的名字, 运行 a, 运行 b)；顺序即计划第三节的顺序
GE_PAIRS = [
    ("rerun", "Qwen3-8B", "ge_qwen3_8b_r1", "ge_qwen3_8b_r2"),
    ("rerun", "Qwen3-8B 4-bit", "ge_qwen3_8b_awq_r1", "ge_qwen3_8b_awq_r2"),
    ("quantization", "Qwen3-8B → 4-bit AWQ", "ge_qwen3_8b_r1", "ge_qwen3_8b_awq_r1"),
    ("prompt edit", "Qwen3-8B: + boundary rules", "ge_qwen3_8b_r1", "ge_qwen3_8b_def_r1"),
    ("prompt edit", "Qwen3-8B: + quote evidence", "ge_qwen3_8b_r1", "ge_qwen3_8b_evid_r1"),
    ("prompt edit", "Qwen2.5-7B: + boundary rules", "ge_qwen25_7b_r1", "ge_qwen25_7b_def_r1"),
    ("prompt edit", "Qwen2.5-7B: + quote evidence", "ge_qwen25_7b_r1", "ge_qwen25_7b_evid_r1"),
    ("version upgrade", "Qwen2.5-7B → Qwen3-8B", "ge_qwen25_7b_r1", "ge_qwen3_8b_r1"),
    ("version upgrade", "Qwen2.5-7B → Qwen3-8B, boundary rules", "ge_qwen25_7b_def_r1", "ge_qwen3_8b_def_r1"),
    ("version upgrade", "Qwen2.5-7B → Qwen3-8B, quote evidence", "ge_qwen25_7b_evid_r1", "ge_qwen3_8b_evid_r1"),
]
NYC_PAIRS = [
    ("rerun", "Qwen3-8B", "nyc_qwen3_8b_r1", "nyc_qwen3_8b_r2"),
    ("rerun", "Qwen3.5-9B", "nyc_qwen35_9b_r1", "nyc_qwen35_9b_r2"),
    ("quantization", "Qwen3-8B → 4-bit AWQ", "nyc_qwen3_8b_r1", "nyc_qwen3_8b_awq_r1"),
    ("prompt edit", "Qwen3-8B: + definition", "nyc_qwen3_8b_r1", "nyc_qwen3_8b_def_r1"),
    ("prompt edit", "Qwen2.5-7B: + definition", "nyc_qwen25_7b_r1", "nyc_qwen25_7b_def_r1"),
    ("version upgrade", "Qwen2.5-7B → Qwen3-8B", "nyc_qwen25_7b_r1", "nyc_qwen3_8b_r1"),
    ("version upgrade", "Qwen3-8B → Qwen3.5-9B", "nyc_qwen3_8b_r1", "nyc_qwen35_9b_r1"),
    ("version upgrade", "GLM-4.7 → GLM-5.3", "nyc_glm47_r1", "nyc_glm53_r1"),
    ("vendor switch", "GLM-5.3 → Qwen3-8B", "nyc_glm53_r1", "nyc_qwen3_8b_r1"),
    ("vendor switch", "GLM-4.7 → Qwen2.5-7B", "nyc_glm47_r1", "nyc_qwen25_7b_r1"),
]
HUMAN_PAIRS, HUMAN_REF_RUNS = 12, ("ge_qwen25_7b_r1", "ge_qwen3_8b_r1", "ge_qwen3_8b_r2")


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ge_metrics(t46, x: dict, y: dict, ids: list) -> dict:
    """GoEmotions：t46.full_paired 给出被检验的类别和显著与否；M2 用精确的比例算。"""
    out = t46.full_paired(x, y, ids)
    diffs = [abs(sum(r["skill"] in y[i] for i in ids) - sum(r["skill"] in x[i] for i in ids)) / len(ids) for r in out["rows"]]
    return {"n_docs": len(ids), "tested": out["tested"], "significant": out["significant"],
            "M1": round(out["significant"] / out["tested"], 4) if out["tested"] else None,
            "M2_pp": round(100 * statistics.fmean(diffs), 3) if diffs else None}


def nyc_metrics(t47, x: dict, y: dict, ids: list) -> dict:
    e = t47.e2([x[i] for i in ids], [y[i] for i in ids])
    diffs = [abs(r["diff"]) for r in e["skills"]]
    return {"n_docs": len(ids), "tested": e["skills_tested"], "significant": e["skills_significant"],
            "M1": round(e["skills_significant"] / e["skills_tested"], 4) if e["skills_tested"] else None,
            "M2_pp": round(100 * statistics.fmean(diffs), 3) if diffs else None}


def human_rows(t46, sample: list, ref: dict) -> list:
    """两人都标过、且三次 T59 运行都读过的评论最多的 12 对标注员（并列时按标注员编号）。"""
    rat = collections.defaultdict(dict)
    pairs = collections.Counter()
    for c in sample:
        for rt in c["ratings"]:
            rat[rt["rater_id"]][c["record_id"]] = set(rt["labels"])
        for a, b in itertools.combinations(sorted({rt["rater_id"] for rt in c["ratings"]}), 2):
            pairs[(a, b)] += 1
    top = sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))[:HUMAN_PAIRS]
    out = []
    for (a, b), _n in top:
        ids = [i for i in rat[a] if i in rat[b] and all(i in r for r in ref.values())]
        out.append({"pair": [a, b], **ge_metrics(t46, rat[a], rat[b], ids)})
    return out


def collect() -> dict:
    t59g = _load("t59_goemotions", "t59_goemotions.py")
    t46, t47 = t59g.t46, _load("t47", "t47_english_pairs.py")
    sample = [json.loads(l) for l in io.open(t59g.SAMPLE, encoding="utf-8") if l.strip()]
    order = [c["record_id"] for c in sample]
    ge_cache, missing = {}, []

    def ge_run(label):
        if label not in ge_cache:
            p = os.path.join(GE, "runs", f"{label}.jsonl")
            ge_cache[label] = {i: v["labels"] for i, v in t59g.load_labels(p)[0].items()} if os.path.exists(p) else None
        return ge_cache[label]
    ge_rows = []
    for tier, name, a, b in GE_PAIRS:
        x, y = ge_run(a), ge_run(b)
        if x is None or y is None:
            missing.append(f"{a} / {b}")
            continue
        ids = [i for i in order if i in x and i in y]
        ge_rows.append({"tier": tier, "label": name, "a": a, "b": b, **ge_metrics(t46, x, y, ids)})
    ref = {r: ge_run(r) for r in HUMAN_REF_RUNS}
    hum = human_rows(t46, sample, ref) if all(v is not None for v in ref.values()) else []
    nyc_order = [json.loads(l)["record_id"] for l in io.open(os.path.join(EN, t47.DATA["nyc"][0]), encoding="utf-8") if l.strip()]
    nyc_cache, nyc_rows = {}, []

    def nyc_run(label):
        if label not in nyc_cache:
            nyc_cache[label] = t47.readings(label)[0] if os.path.exists(os.path.join(EN, "runs", f"{label}.jsonl")) else None
        return nyc_cache[label]
    for tier, name, a, b in NYC_PAIRS:
        x, y = nyc_run(a), nyc_run(b)
        if x is None or y is None:
            missing.append(f"{a} / {b}")
            continue
        ids = [i for i in nyc_order if i in x and i in y]
        nyc_rows.append({"tier": tier, "label": name, "a": a, "b": b, **nyc_metrics(t47, x, y, ids)})
    return {"goemotions": ge_rows, "human_coder": hum, "nyc": nyc_rows, "missing": missing,
            "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "plan": "artifacts/t65_switch_ladder_plan.md"}}


def draw(d: dict, out_base: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7, "axes.titlesize": 7.5, "axes.edgecolor": GRID,
                         "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0,
                         "ytick.major.size": 0, "figure.dpi": 200, "savefig.bbox": "tight"})
    panels = [("GoEmotions (28 emotion labels, 10,000 comments)", d["goemotions"], d["human_coder"]),
              ("NYC Jobs (skills, 1,315 postings)", d["nyc"], [])]
    heights = [len(rows) + (1 if hum else 0) + len({r["tier"] for r in rows}) for _, rows, hum in panels]
    fig, axes = plt.subplots(len(panels), 1, figsize=(6.6, 0.19 * sum(heights) + 1.2), gridspec_kw={"height_ratios": heights})
    for ax, (title, rows, hum) in zip(axes, panels):
        items = []
        for tier in TIERS:
            grp = [r for r in rows if r["tier"] == tier]
            if tier == "human coder" and hum:
                grp = [{"tier": tier, "label": f"{len(hum)} rater pairs", "human": hum}]
            if grp:
                items.append(("head", TIER_LABEL[tier], None))
                items += [("row", r["label"], r) for r in grp]
        ys = list(range(len(items)))[::-1]
        for y, (kind, text, r) in zip(ys, items):
            if kind == "head":
                ax.text(-0.02, y, text, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=7, fontweight="bold", color=INK)
                continue
            if "human" in r:
                v = sorted(h["M2_pp"] for h in r["human"] if h["M2_pp"] is not None)
                ax.plot([v[0], v[-1]], [y, y], color=REST, lw=1.0)
                ax.scatter([statistics.median(v)], [y], s=22, facecolor="white", edgecolor=REST, linewidths=1.0, zorder=3)
                ks = [h["significant"] for h in r["human"]]
                note = f"median {statistics.median(ks):g} labels significant per pair"
            else:
                col = REST if r["tier"] == "rerun" else TECH
                ax.plot([0, r["M2_pp"]], [y, y], color=col, lw=1.0)
                ax.scatter([r["M2_pp"]], [y], s=22, color=col, zorder=3)
                note = f"{r['significant']}/{r['tested']}"
            ax.text(1.01, y, note, transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=6.3, color=INK2)
            ax.text(-0.02, y, text, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=6.6, color=INK2)
        ax.set_yticks([])
        ax.set_ylim(-0.7, len(items) - 0.3)
        ax.set_xlim(left=0)
        ax.grid(axis="x", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        ax.set_title(title, loc="left", color=INK)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
    axes[-1].set_xlabel("Mean absolute change in label prevalence on the same texts (percentage points; labels seen ≥ 10 times)",
                        fontsize=7, color=INK2)
    fig.text(0.0, -0.02, "Right: labels with a significant change / labels tested (paired exact McNemar, BH 0.05). Grey: the same model run "
             "twice, and pairs of human raters on the comments both rated (post hoc reference). Descriptive.", fontsize=6, color=INK2, va="top")
    for ext in ("pdf", "png"):
        fig.savefig(f"{out_base}.{ext}")
    plt.close(fig)


SHORT = {"Quantization (bf16 → 4-bit)": "Quantization", "Prompt edit, same model": "Prompt edit",
         "Swap one human coder (post hoc)": "Human coder swap (post hoc)"}


def short_label(text: str) -> str:
    """双栏版的行名：只缩短措辞（boundary rules → rules，quote evidence → quotes，去掉冒号），不改是哪一对。"""
    text = SHORT.get(text, text)
    return text.replace(": + ", " + ").replace("boundary rules", "rules").replace("quote evidence", "quotes")


def draw_compact(d: dict, out_base: str, width: float = 6.3) -> None:
    """同一份 _ladder_data.json 画成论文双栏版（ACL 的整页宽 6.3 英寸）：两块并排，字号不缩，行名缩短，图下的说明挪进论文图注。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 6.5, "axes.titlesize": 7, "axes.edgecolor": GRID,
                         "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2, "xtick.major.size": 0,
                         "ytick.major.size": 0, "xtick.labelsize": 6, "figure.dpi": 300})
    panels = [("GoEmotions (28 labels, 10,000 comments)", d["goemotions"], d["human_coder"]),
              ("NYC Jobs (skills, 1,315 postings)", d["nyc"], [])]
    lists = []
    for _, rows, hum in panels:
        items = []
        for tier in TIERS:
            grp = [r for r in rows if r["tier"] == tier]
            if tier == "human coder" and hum:
                grp = [{"tier": tier, "label": f"{len(hum)} rater pairs", "human": hum}]
            if grp:
                items.append(("head", short_label(TIER_LABEL[tier]), None))
                items += [("row", short_label(r["label"]), r) for r in grp]
        lists.append(items)
    n = max(len(items) for items in lists)
    row_in, top_in, bottom_in = 0.135, 0.22, 0.38
    height = n * row_in + top_in + bottom_in
    fig = plt.figure(figsize=(width, height))
    label_w, axes_w, note_w = (1.8, 1.45), (1.05, 1.2), 0.35          # 英寸；左块的行名更长
    starts = (0.0, label_w[0] + axes_w[0] + note_w)
    for k, ((title, _, _), items) in enumerate(zip(panels, lists)):
        h = len(items) * row_in
        label_in, axes_in = label_w[k], axes_w[k]
        ax = fig.add_axes([(starts[k] + label_in) / width, (bottom_in + (n * row_in - h)) / height, axes_in / width, h / height])
        ys = list(range(len(items)))[::-1]
        for y, (kind, text, r) in zip(ys, items):
            if kind == "head":
                ax.text(-0.03, y, text, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=6.5, fontweight="bold", color=INK)
                continue
            if "human" in r:
                v = sorted(h_["M2_pp"] for h_ in r["human"] if h_["M2_pp"] is not None)
                ax.plot([v[0], v[-1]], [y, y], color=REST, lw=0.9)
                ax.scatter([statistics.median(v)], [y], s=14, facecolor="white", edgecolor=REST, linewidths=0.9, zorder=3)
                note = f"median {statistics.median(h_['significant'] for h_ in r['human']):g}"
            else:
                col = REST if r["tier"] == "rerun" else TECH
                ax.plot([0, r["M2_pp"]], [y, y], color=col, lw=0.9)
                ax.scatter([r["M2_pp"]], [y], s=14, color=col, zorder=3)
                note = f"{r['significant']}/{r['tested']}"
            ax.text(1.03, y, note, transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=6, color=INK2)
            ax.text(-0.03, y, text, transform=ax.get_yaxis_transform(), ha="right", va="center", fontsize=6.3, color=INK2)
        ax.set_yticks([])
        ax.set_ylim(-0.7, len(items) - 0.3)
        ax.set_xlim(left=0)
        ax.grid(axis="x", color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        ax.set_title(title, loc="left", color=INK, x=-label_in / axes_in, ha="left", fontsize=7)
        ax.set_xlabel("mean |change in prevalence| (pp)", fontsize=6, color=INK2, labelpad=2)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
    for ext in ("pdf", "png"):
        fig.savefig(f"{out_base}.{ext}", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def self_test() -> int:
    import tempfile
    t59g = _load("t59_goemotions", "t59_goemotions.py")
    rng = random.Random(4)
    labels = list(t59g.LABELS)
    x = {f"c{i}": {lab for lab in labels if rng.random() < 0.08} for i in range(1500)}
    y = {i: set(s) | ({"joy"} if rng.random() < 0.1 else set()) for i, s in x.items()}
    ids = list(x)
    m_same = ge_metrics(t59g.t46, x, x, ids)
    m_diff = ge_metrics(t59g.t46, x, y, ids)
    assert m_same["significant"] == 0 and m_same["M2_pp"] == 0 and m_diff["significant"] >= 1 and m_diff["M2_pp"] > 0, (m_same, m_diff)
    sample = [{"record_id": i, "ratings": [{"rater_id": r, "labels": sorted(x[i] if r != 3 else y[i])} for r in (1, 2, 3)]} for i in ids]
    hum = human_rows(t59g.t46, sample, {"r": x})
    assert len(hum) == 3 and hum[0]["pair"] == [1, 2] and hum[0]["significant"] == 0 and any(h["significant"] for h in hum), hum
    d = {"goemotions": [{"tier": "rerun", "label": "A", **m_same}, {"tier": "version upgrade", "label": "B", **m_diff}],
         "human_coder": hum, "nyc": [{"tier": "vendor switch", "label": "C", **m_diff}], "missing": []}
    tmp = tempfile.mkdtemp(prefix="s5f_")
    draw(d, os.path.join(tmp, "fig"))
    assert os.path.getsize(os.path.join(tmp, "fig.png")) > 1000
    draw_compact(d, os.path.join(tmp, "fig_compact"))
    assert os.path.getsize(os.path.join(tmp, "fig_compact.png")) > 1000
    assert short_label("Qwen2.5-7B: + quote evidence") == "Qwen2.5-7B + quotes" and short_label("Qwen3-8B → 4-bit AWQ") == "Qwen3-8B → 4-bit AWQ"
    for pairs in (GE_PAIRS, NYC_PAIRS):                      # 计划第三节的顺序：从重跑到换厂商
        idx = [TIERS.index(pr[0]) for pr in pairs]
        assert idx == sorted(idx), pairs
    print("自检通过：同一份读数 M1、M2 为 0，有系统性差异时都大于 0；人工标注员按共同标注数取对；图能画出")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--compact", action="store_true",
                    help="不重算：只读已有的 figures/_ladder_data.json，画论文双栏版 figures/fig_ladder_compact.{pdf,png}")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.compact:
        d = json.load(io.open(DATA_JSON, encoding="utf-8"))
        draw_compact(d, os.path.join(FIG, "fig_ladder_compact"))
        print("已写出 figures/fig_ladder_compact.{pdf,png}（读的是已有的 _ladder_data.json，没有重算）")
        return 0
    d = collect()
    os.makedirs(FIG, exist_ok=True)
    json.dump(d, io.open(DATA_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    draw(d, os.path.join(FIG, "fig_ladder"))
    print(f"已写出 figures/_ladder_data.json 和 figures/fig_ladder.{{pdf,png}}；缺的对：{d['missing'] or '无'}")
    for key in ("goemotions", "nyc"):
        for r in d[key]:
            print(f"  {key} · {r['tier']} · {r['label']}：M2 {r['M2_pp']} 个百分点，显著 {r['significant']}/{r['tested']}（{r['n_docs']} 条）")
    if d["human_coder"]:
        print("  人工标注员：M2 中位数 " + str(statistics.median(h["M2_pp"] for h in d["human_coder"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

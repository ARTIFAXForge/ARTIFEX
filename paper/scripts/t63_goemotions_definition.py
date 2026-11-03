# -*- coding: utf-8 -*-
"""T63 · GoEmotions 补定义臂：给人最说不准的 9 个情绪写明区分规则，Qwen2.5-7B 与 Qwen3-8B 的差距会不会变小（E1–E4）

按 artifacts/t63_goemotions_definition_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。运行在 data/goemotions/runs/：
原提示词 ge_qwen25_7b_r1、ge_qwen3_8b_r1（T59），补定义 ge_qwen25_7b_def_r1、ge_qwen3_8b_def_r1（第 E 组）。
一条评论带不带某个类别记 1 或 0，Δ_c = 新模型（Qwen3-8B）的出现率 − 旧模型（Qwen2.5-7B）的出现率。只认前两次尝试里的成功。
  - E1（主要）：目标类别差距 G_T = Σ_{c∈目标}|Δ_c|；G_T,def < G_T,orig，且 G_T,def − G_T,orig 的单侧 95% 上界 < 0
  - E2（次要）：G_T,def/G_T,orig − G_O,def/G_O,orig 的单侧 95% 上界 < 0（G_O：其余 19 类）
  - E3（次要）：补定义臂的 A1 检验（t46.full_paired）显著比例低于原提示词，单侧 Fisher p < 0.05（t42.fisher_greater）
  - E4（次要）：9 个目标类别的 a、b、c 加总后的模型间特定正一致率，补定义后更高，差的单侧 95% 下界 > 0
  E1、E2、E4 只用四次运行都成功的评论；区间：按评论有放回重抽 10,000 次（numpy default_rng，seed 20261110，
  每 500 次一批依次抽），上界、下界取 95%、5% 分位数。
  - 只描述：每类的 Δ；每个模型原提示词对补定义的逐条 Jaccard；对金标准的宏平均 F1 和目标类别的 F1；人与人、模型与模型一致率的相关

用法（在 paper/ 下）：
  python scripts/t63_goemotions_definition.py --final
  python scripts/t63_goemotions_definition.py --self-test
输出：artifacts/t63_goemotions_definition.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
import random
import statistics
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
GE = os.path.join(W, "data", "goemotions")
RUNS = {"orig_a": "ge_qwen25_7b_r1", "orig_b": "ge_qwen3_8b_r1", "def_a": "ge_qwen25_7b_def_r1", "def_b": "ge_qwen3_8b_def_r1"}
TARGETS = ("realization", "excitement", "disappointment", "annoyance", "approval", "disapproval", "disgust", "desire", "caring")
B_BOOT, SEED, CHUNK = 10_000, 20261110, 500


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t59g = _load("t59_goemotions", "t59_goemotions.py")   # load_labels、failed_after_two、psa、human_psa、spearman、gold、f1_table
t46, t42 = t59g.t46, t59g.t42
LABELS = t59g.LABELS
TI = [LABELS.index(c) for c in TARGETS]
OI = [k for k in range(len(LABELS)) if k not in TI]


def matrix(run: dict, ids: list) -> np.ndarray:
    return np.array([[lab in run[i]["labels"] for lab in LABELS] for i in ids], dtype=float)


def weights(rng, n: int, b: int) -> np.ndarray:
    """b 次有放回重抽：每次每条评论被抽中的次数（每行加起来是 n）。"""
    idx = rng.integers(0, n, size=(b, n))
    return np.stack([np.bincount(row, minlength=n) for row in idx]).astype(float)


def bootstrap(stats, mats: dict, rng, b_total: int = B_BOOT) -> tuple:
    """stats(各运行的出现率 {名: (b × 28)}, 重抽权重 (b × n), 各运行的指示矩阵) → (b × k)。
    返回 (原样本上的点估计 (k,), b_total 次重抽的值 (b_total × k))；按每批 CHUNK 次依次从同一个 rng 抽。"""
    n = len(next(iter(mats.values())))
    ones = np.ones((1, n))
    p0 = stats({k: ones @ X / n for k, X in mats.items()}, ones, mats)[0]
    bs = []
    for start in range(0, b_total, CHUNK):
        Wt = weights(rng, n, min(CHUNK, b_total - start))
        bs.append(stats({k: Wt @ X / n for k, X in mats.items()}, Wt, mats))
    return p0, np.concatenate(bs)


def gap(prev: dict, a: str, b: str, cols: list) -> np.ndarray:
    return np.abs(prev[b][:, cols] - prev[a][:, cols]).sum(axis=1)


def pooled_psa(Wt: np.ndarray, mats: dict, a: str, b: str, cols: list) -> np.ndarray:
    both = (mats[a][:, cols] * mats[b][:, cols]).sum(axis=1)
    diff = np.abs(mats[a][:, cols] - mats[b][:, cols]).sum(axis=1)
    A, D = Wt @ both, Wt @ diff
    return 2 * A / np.maximum(2 * A + D, 1e-12)


def jaccard(x: dict, y: dict, ids: list) -> float:
    return round(statistics.fmean(len(x[i]["labels"] & y[i]["labels"]) / max(len(x[i]["labels"] | y[i]["labels"]), 1) for i in ids), 4)


def full_pair(runs: dict, a: str, b: str, order: list) -> dict:
    ids = [i for i in order if i in runs[a] and i in runs[b]]
    out = t46.full_paired({i: runs[a][i]["labels"] for i in ids}, {i: runs[b][i]["labels"] for i in ids}, ids)
    return {**out, "ids": ids}


def target_f1(table: dict) -> float | None:
    v = [table["per_label"][c]["f1"] for c in TARGETS if table["per_label"][c]["gold_pos"] >= t59g.MIN_GOLD and table["per_label"][c]["f1"] is not None]
    return round(statistics.fmean(v), 4) if v else None


def analyze(sample: list, runs: dict, b_total: int = B_BOOT) -> dict:
    order = [c["record_id"] for c in sample]
    by_id = {c["record_id"]: c for c in sample}
    ids4 = [i for i in order if all(i in runs[k] for k in RUNS)]
    mats = {k: matrix(runs[k], ids4) for k in RUNS}
    rng = np.random.default_rng(SEED)

    def stats(prev, Wt, m):
        gt_o, gt_d = gap(prev, "orig_a", "orig_b", TI), gap(prev, "def_a", "def_b", TI)
        go_o, go_d = gap(prev, "orig_a", "orig_b", OI), gap(prev, "def_a", "def_b", OI)
        psa_o, psa_d = pooled_psa(Wt, m, "orig_a", "orig_b", TI), pooled_psa(Wt, m, "def_a", "def_b", TI)
        return np.stack([gt_o, gt_d, gt_d - gt_o, gt_d / np.maximum(gt_o, 1e-12) - go_d / np.maximum(go_o, 1e-12), psa_o, psa_d, psa_d - psa_o], axis=1)
    n = len(ids4)
    ones = np.ones((1, n))
    p0, bs = bootstrap(stats, mats, rng, b_total)
    q = lambda col, p: float(np.quantile(bs[:, col], p))                                    # noqa: E731
    e1 = {"n_docs": n, "G_T_orig": round(float(p0[0]), 4), "G_T_def": round(float(p0[1]), 4), "change": round(float(p0[2]), 4),
          "upper95_one_sided": round(q(2, 0.95), 4), "holds": bool(p0[2] < 0 and q(2, 0.95) < 0)}
    e2 = {"ratio_difference": round(float(p0[3]), 4), "upper95_one_sided": round(q(3, 0.95), 4),
          "G_O_orig": round(float(gap({k: ones @ X / n for k, X in mats.items()}, "orig_a", "orig_b", OI)[0]), 4),
          "G_O_def": round(float(gap({k: ones @ X / n for k, X in mats.items()}, "def_a", "def_b", OI)[0]), 4),
          "holds": bool(q(3, 0.95) < 0)}
    e4 = {"psa_orig": round(float(p0[4]), 4), "psa_def": round(float(p0[5]), 4), "change": round(float(p0[6]), 4),
          "lower5_one_sided": round(q(6, 0.05), 4), "holds": bool(p0[6] > 0 and q(6, 0.05) > 0)}
    # E3
    fo, fd = full_pair(runs, "orig_a", "orig_b", order), full_pair(runs, "def_a", "def_b", order)
    ko, no, kd, nd = fo["significant"], fo["tested"], fd["significant"], fd["tested"]
    p3 = t42.fisher_greater(ko, no, ko + kd, no + nd)
    e3 = {"orig_significant": ko, "orig_tested": no, "def_significant": kd, "def_tested": nd, "fisher_p_one_sided": float(f"{p3:.3g}"),
          "holds": bool(kd / max(nd, 1) < ko / max(no, 1) and p3 < 0.05)}
    # 只描述
    pr = {k: (ones @ mats[k] / n)[0] for k in RUNS}
    per = [{"label": lab, "orig_a": round(float(pr["orig_a"][j]), 4), "orig_b": round(float(pr["orig_b"][j]), 4),
            "def_a": round(float(pr["def_a"][j]), 4), "def_b": round(float(pr["def_b"][j]), 4),
            "delta_orig": round(float(pr["orig_b"][j] - pr["orig_a"][j]), 4), "delta_def": round(float(pr["def_b"][j] - pr["def_a"][j]), 4),
            "target": lab in TARGETS} for j, lab in enumerate(LABELS)]
    golds = {i: t59g.gold(by_id[i]) for i in by_id}
    gids = [i for i in ids4 if golds[i]]
    f1 = {k: t59g.f1_table({i: runs[k][i]["labels"] for i in gids}, golds, gids) for k in RUNS}
    hum, pos = t59g.human_psa(sample)
    cats = [c for c in LABELS if pos.get(c, 0) >= t59g.MIN_HUMAN_POS and hum[c] is not None]
    mod = {arm: {c: t59g.psa([(c in runs[f"{arm}_a"][i]["labels"], c in runs[f"{arm}_b"][i]["labels"]) for i in ids4]) for c in cats}
           for arm in ("orig", "def")}
    rho = {arm: round(t59g.spearman([hum[c] for c in cats], [mod[arm][c] for c in cats]), 4) for arm in mod if all(mod[arm][c] is not None for c in cats)}
    desc = {"per_label": sorted(per, key=lambda r: -abs(r["delta_orig"])),
            "jaccard_orig_vs_def": {m: jaccard(runs[f"orig_{m}"], runs[f"def_{m}"], [i for i in order if i in runs[f"orig_{m}"] and i in runs[f"def_{m}"]])
                                    for m in ("a", "b")},
            "f1_vs_gold": {"n_docs": len(gids), **{k: {"macro_f1": f1[k]["macro_f1"], "target_f1": target_f1(f1[k])} for k in RUNS}},
            "human_vs_model_psa_spearman": rho, "labels_per_comment": {k: round(float(mats[k].sum(axis=1).mean()), 3) for k in RUNS}}
    return {"n_sample": len(sample), "n_docs_all_four": n, "E1": e1, "E2": e2, "E3": e3, "E4": e4, "descriptive": desc,
            "bootstrap": {"B": b_total, "seed": SEED, "chunk": CHUNK}}


def load_runs(names: dict) -> tuple:
    sample = [json.loads(l) for l in io.open(t59g.SAMPLE, encoding="utf-8") if l.strip()]
    ids = [c["record_id"] for c in sample]
    runs, failed = {}, {}
    for key, label in names.items():
        p = os.path.join(GE, "runs", f"{label}.jsonl")
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划全部运行跑完以后才分析一次")
        rows, tries = t59g.load_labels(p)
        failed[label] = t59g.failed_after_two(label, rows, tries, ids)
        runs[key] = rows
    return sample, runs, failed


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    e1, e2, e3, e4, ds = o["E1"], o["E2"], o["E3"], o["E4"], o["descriptive"]
    L = ["# T63 · GoEmotions 补定义臂：给人最说不准的 9 个情绪写明区分规则\n",
         f"> 由 `scripts/t63_goemotions_definition.py` 生成，{o['meta']['run_at']}。按 `artifacts/t63_goemotions_definition_plan.md` 执行，"
         f"只分析这一次。旧 = Qwen2.5-7B-Instruct，新 = Qwen3-8B；四次运行都成功的评论 {o['n_docs_all_four']:,} 条；两次机会都失败的："
         f"{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| E1 目标类别的差距变小（主要） | G_T {e1['G_T_orig']:.3f} → {e1['G_T_def']:.3f}，变化 {e1['change']:+.3f}，"
         f"单侧 95% 上界 {e1['upper95_one_sided']:+.3f} | {yes(e1['holds'])} |",
         f"| E2 主要在目标类别上起作用 | 缩小比例之差 {e2['ratio_difference']:+.3f}（对照类别 G_O {e2['G_O_orig']:.3f} → {e2['G_O_def']:.3f}），"
         f"单侧 95% 上界 {e2['upper95_one_sided']:+.3f} | {yes(e2['holds'])} |",
         f"| E3 显著不同的类别变少 | 补定义 {e3['def_significant']}/{e3['def_tested']}，原提示词 {e3['orig_significant']}/{e3['orig_tested']}；"
         f"单侧 Fisher p = {e3['fisher_p_one_sided']} | {yes(e3['holds'])} |",
         f"| E4 两个模型在目标类别上逐条更一致 | 特定正一致率 {e4['psa_orig']:.3f} → {e4['psa_def']:.3f}，单侧 95% 下界 {e4['lower5_one_sided']:+.3f} | {yes(e4['holds'])} |",
         "\n## 只描述\n",
         f"- 每个模型原提示词对补定义的逐条 Jaccard：旧 {ds['jaccard_orig_vs_def']['a']}，新 {ds['jaccard_orig_vs_def']['b']}",
         f"- 对金标准（{ds['f1_vs_gold']['n_docs']:,} 条）：" + "；".join(f"{k} 宏平均 F1 {v['macro_f1']}、目标类别 F1 {v['target_f1']}"
                                                                  for k, v in ds["f1_vs_gold"].items() if k != "n_docs"),
          f"- 人与人对模型间一致率的 Spearman：`{json.dumps(ds['human_vs_model_psa_spearman'])}`；每条评论的类别数：`{json.dumps(ds['labels_per_comment'])}`",
         "\n### 各类出现率（按原提示词的变化幅度排；* 为目标类别）\n",
         "| 类别 | 旧·原 | 新·原 | Δ 原 | 旧·补 | 新·补 | Δ 补 |", "|---|---:|---:|---:|---:|---:|---:|"]
    L += [f"| {r['label']}{' *' if r['target'] else ''} | {r['orig_a']:.3f} | {r['orig_b']:.3f} | {r['delta_orig']:+.3f} | {r['def_a']:.3f} | "
          f"{r['def_b']:.3f} | {r['delta_def']:+.3f} |" for r in ds["per_label"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    sample, runs, failed = load_runs(RUNS)
    o = analyze(sample, runs)
    o["failed"] = failed
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "runs": RUNS, "targets": TARGETS}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t63_goemotions_definition.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t63_goemotions_definition.md"))
    print(f"已写出 artifacts/t63_goemotions_definition.{{md,json}}：E1 {o['E1']['holds']}（{o['E1']['G_T_orig']} → {o['E1']['G_T_def']}），"
          f"E2 {o['E2']['holds']}，E3 {o['E3']['holds']}，E4 {o['E4']['holds']}")
    return 0


def synthetic(n: int, gap_def: float, rng: random.Random, other_shift: float = 0.0) -> tuple:
    """合成：旧、新两个模型；原提示词下新模型在目标类别上多判 0.12；补定义后多判 gap_def；对照类别都只差 other_shift。"""
    base = {lab: 0.05 + 0.1 * rng.random() for lab in LABELS}
    sample, runs = [], {k: {} for k in RUNS}
    for i in range(n):
        truth = {lab for lab in LABELS if rng.random() < base[lab]}
        sample.append({"record_id": f"c{i}", "text": "x", "ratings": [{"rater_id": r, "labels": sorted(x for x in truth if rng.random() < 0.7)}
                                                                       for r in range(3)]})
        for arm, g in (("orig", 0.12), ("def", gap_def)):
            a = set(truth)
            b = set(truth) | {lab for lab in TARGETS if rng.random() < g} | {lab for lab in LABELS if lab not in TARGETS and rng.random() < other_shift}
            runs[f"{arm}_a"][f"c{i}"] = {"labels": a, "raw": sorted(a)}
            runs[f"{arm}_b"][f"c{i}"] = {"labels": b, "raw": sorted(b)}
    return sample, runs


def self_test() -> int:
    rng = random.Random(7)
    sample, runs = synthetic(3000, 0.02, rng)
    o = analyze(sample, runs, b_total=600)
    assert o["E1"]["holds"] and o["E1"]["G_T_def"] < o["E1"]["G_T_orig"], o["E1"]
    assert o["E4"]["holds"] and o["E3"]["def_significant"] <= o["E3"]["orig_significant"], (o["E4"], o["E3"])
    s2, r2 = synthetic(3000, 0.12, rng)
    o2 = analyze(s2, r2, b_total=600)
    assert not o2["E1"]["holds"] and not o2["E4"]["holds"], (o2["E1"], o2["E4"])
    s3, r3 = synthetic(3000, 0.02, rng, other_shift=0.04)
    o3 = analyze(s3, r3, b_total=600)
    assert o3["E2"]["holds"] and o3["E2"]["G_O_orig"] > 0, o3["E2"]   # 对照类别两边一样偏、只有目标类别缩小：E2 成立
    # 手算：两条评论、一个目标类别
    m = {"x_a": np.array([[1.0], [0.0]]), "x_b": np.array([[1.0], [1.0]])}
    Wt = np.ones((1, 2))
    assert abs(pooled_psa(Wt, m, "x_a", "x_b", [0])[0] - 2 / 3) < 1e-12
    w = weights(np.random.default_rng(1), 5, 3)
    assert w.shape == (3, 5) and (w.sum(axis=1) == 5).all()
    print("自检通过：补定义后目标类别差距缩小时 E1、E4 成立；没缩小时都不成立；只在目标类别上缩小时 E2 成立；一致率与重抽权重手算一致")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("加 --final 确认这是计划规定的那一次分析")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

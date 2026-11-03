# -*- coding: utf-8 -*-
"""T59 · 通用标注任务：GoEmotions 英文情绪多标签，Qwen2.5-7B → Qwen3-8B 读同一批 10,000 条评论（A1、A2、A3）

按 artifacts/t59_goemotions_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。数据在 data/goemotions/
（t59_modelscope.py --import-results 放进来）：goemotions_sample.jsonl（抽样的评论和各位标注员的标签）、
runs/ge_qwen25_7b_r1（旧）、ge_qwen3_8b_r1（新）、ge_qwen3_8b_r2（新，重跑参照）。
每条最多两次机会，第三次及以后的尝试不算；两次都失败的不进配对，报条数。单位是类别（28 个）：一条评论带不带某一类。

  - A1（主要，U1a 的规则和函数）：旧 r1 对新 r1，t46.full_paired（任一边出现 ≥ 10 次，McNemar 精确检验，BH 0.05）；
    重跑参照新 r1 对 r2；成立：显著 > 0，显著比例高于参照，单侧 Fisher p < 0.05（t42.fisher_greater）
  - A2（主要，T33 的 H1、H2 规则）：t34.analyze(旧, 新, sizes=(400, 1000, 2000, 5000, 全部), r=200, seed=20261106)，
    t34.verdicts 判定：naive 在 ≥ 1,000 的每档都超过 0.081 且随窗口变大不下降，bridge_reg 在重抽 30%、50% 的每档都 ≤ 0.081
  - A3（次要）：每类的特定正一致率 2a / (2a + b + c)，人与人取样本里每条评论的每一对有效标注员，模型取旧 r1 对新 r1；
    只用样本里人工正标注 ≥ 30 次的类别；成立：Spearman ρ > 0，单侧置换检验 p < 0.05（10,000 次，seed 20261108）
  - 只描述：各类出现率的变化；人与人一致率对 |变化| 的 Spearman；对金标准（≥ 2 位有效标注员都选了的类别）的逐类 F1
    和宏平均 F1（金标准正例 ≥ 10 的类别）；各运行两次都失败的条数、token 中位数；重跑两遍逐字相同的比例

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t59_goemotions.py --final
  python scripts/t59_goemotions.py --self-test        合成数据，不碰云上的结果
输出：artifacts/t59_goemotions.{md,json}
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

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
GE = os.path.join(W, "data", "goemotions")
SAMPLE = os.path.join(GE, "goemotions_sample.jsonl")
RUNS = {"old": "ge_qwen25_7b_r1", "new": "ge_qwen3_8b_r1", "rerun": "ge_qwen3_8b_r2"}
LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
SIZES, R_A2, SEED_A2 = (400, 1000, 2000, 5000, None), 200, 20261106
PERM, SEED_A3, MIN_HUMAN_POS = 10_000, 20261108, 30
MAX_TRIES, MIN_GOLD = 2, 10


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")   # full_paired：U1a 的口径；也带进 t35、t42
t34 = _load("t34", "t34_pool_placebo.py")   # analyze、verdicts、matrix：T33、E3a 同一实现
t42 = t46.t42


def load_labels(path: str) -> tuple:
    """一次运行 → (成功的评论 → 类别集合, 每条的尝试次数)。按文件顺序数尝试，只认前两次里的成功（同 t57.load_run）。"""
    rows, tries = {}, collections.Counter()
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            rid = r["record_id"]
            if rid in rows:
                continue
            tries[rid] += 1
            if r.get("status") == "succeeded" and tries[rid] <= MAX_TRIES:
                rows[rid] = {"labels": set(r.get("labels") or []), "raw": r.get("labels"),
                             "input_tokens": r.get("input_tokens"), "output_tokens": r.get("output_tokens")}
    return rows, tries


def failed_after_two(name: str, rows: dict, tries: dict, ids: list) -> int:
    unread = sum(1 for i in ids if not tries[i])
    short = sum(1 for i in ids if i not in rows and 0 < tries[i] < MAX_TRIES)
    if unread or short:
        raise SystemExit(f"{name}：{unread} 条还没读，{short} 条失败了还没用第二次机会：按计划补完以后才分析一次")
    return sum(1 for i in ids if i not in rows)


def psa(pairs) -> float | None:
    """特定正一致率：pairs 是 (x 有没有, y 有没有) 的序列；2a / (2a + b + c)。"""
    a = sum(1 for x, y in pairs if x and y)
    bc = sum(1 for x, y in pairs if x != y)
    return 2 * a / (2 * a + bc) if (2 * a + bc) else None


def human_psa(sample: list) -> dict:
    """每类：样本里每条评论的每一对有效标注员。另返回每类的人工正标注次数。"""
    pairs, pos = collections.defaultdict(list), collections.Counter()
    for c in sample:
        sets = [set(r["labels"]) for r in c["ratings"]]
        for s in sets:
            pos.update(s)
        for s, t in itertools.combinations(sets, 2):
            for lab in LABELS:
                pairs[lab].append((lab in s, lab in t))
    return {lab: psa(pairs[lab]) for lab in LABELS}, dict(pos)


def ranks(v: list) -> list:
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x: list, y: list) -> float:
    rx, ry = ranks(x), ranks(y)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else 0.0


def perm_p(x: list, y: list, n: int = PERM, seed: int = SEED_A3) -> float:
    """单侧置换检验：打乱 y，ρ 不小于观测值的比例（含观测本身）。"""
    obs, rng, yy, hits = spearman(x, y), random.Random(seed), list(y), 0
    for _ in range(n):
        rng.shuffle(yy)
        hits += spearman(x, yy) >= obs - 1e-12
    return (hits + 1) / (n + 1)


def gold(c: dict) -> set:
    cnt = collections.Counter(lab for r in c["ratings"] for lab in set(r["labels"]))
    return {lab for lab, k in cnt.items() if k >= 2}


def f1_table(pred: dict, golds: dict, ids: list) -> dict:
    out = {}
    for lab in LABELS:
        tp = sum(lab in pred[i] and lab in golds[i] for i in ids)
        fp = sum(lab in pred[i] and lab not in golds[i] for i in ids)
        fn = sum(lab not in pred[i] and lab in golds[i] for i in ids)
        out[lab] = {"gold_pos": tp + fn, "f1": round(2 * tp / (2 * tp + fp + fn), 4) if (2 * tp + fp + fn) else None}
    keep = [v["f1"] for v in out.values() if v["gold_pos"] >= MIN_GOLD and v["f1"] is not None]
    return {"per_label": out, "macro_f1": round(statistics.fmean(keep), 4) if keep else None, "n_labels": len(keep)}


def analyze(sample: list, runs: dict, r_a2: int = R_A2, sizes=SIZES, perm: int = PERM) -> dict:
    """runs：old、new、rerun → {评论: {"labels": 集合}}（只含成功的）。"""
    by_id = {c["record_id"]: c for c in sample}
    ids = [c["record_id"] for c in sample if c["record_id"] in runs["old"] and c["record_id"] in runs["new"]]
    rids = [c["record_id"] for c in sample if c["record_id"] in runs["new"] and c["record_id"] in runs["rerun"]]
    lab = lambda run, xs: {i: runs[run][i]["labels"] for i in xs}                          # noqa: E731
    # A1
    main = t46.full_paired(lab("old", ids), lab("new", ids), ids)
    base = t46.full_paired(lab("new", rids), lab("rerun", rids), rids)
    p = t42.fisher_greater(main["significant"], main["tested"], main["significant"] + base["significant"], main["tested"] + base["tested"])
    share, bshare = main["significant"] / max(main["tested"], 1), base["significant"] / max(base["tested"], 1)
    a1 = {"significant": main["significant"], "tested": main["tested"], "n_docs": len(ids),
          "rerun_significant": base["significant"], "rerun_tested": base["tested"], "rerun_n_docs": len(rids),
          "fisher_p_one_sided": float(f"{p:.3g}"), "holds": bool(main["significant"] > 0 and share > bshare and p < 0.05)}
    # A2
    A = t34.matrix([runs["old"][i]["labels"] for i in ids], list(LABELS))
    B = t34.matrix([runs["new"][i]["labels"] for i in ids], list(LABELS))
    res = t34.analyze(A, B, sizes=sizes, r=r_a2, seed=SEED_A2)
    v = t34.verdicts(res, r=r_a2)
    a2 = {"verdicts": v, "naive_fails_and_worsens": v["H1_naive_fails_and_worsens"],
          "bridge_reg_controlled": v["H2_bridge_reg_controlled_at_30pct"],
          "holds": bool(v["H1_naive_fails_and_worsens"] and v["H2_bridge_reg_controlled_at_30pct"]), "results": res,
          "R": r_a2, "seed": SEED_A2}
    # A3
    hum, pos = human_psa(sample)
    mod = {lb: psa([(lb in runs["old"][i]["labels"], lb in runs["new"][i]["labels"]) for i in ids]) for lb in LABELS}
    cats = [lb for lb in LABELS if pos.get(lb, 0) >= MIN_HUMAN_POS and hum[lb] is not None and mod[lb] is not None]
    rho = spearman([hum[c] for c in cats], [mod[c] for c in cats]) if len(cats) >= 3 else None
    p3 = perm_p([hum[c] for c in cats], [mod[c] for c in cats], perm) if rho is not None else None
    a3 = {"categories": len(cats), "spearman": None if rho is None else round(rho, 4), "perm_p_one_sided": p3,
          "holds": bool(rho is not None and rho > 0 and p3 < 0.05),
          "per_category": {c: {"human_psa": round(hum[c], 4), "model_psa": round(mod[c], 4), "human_pos": pos.get(c, 0)} for c in cats}}
    # 只描述
    rows = {r["skill"]: r for r in main["rows"]}
    shift = [{"label": lb, "rate_old": rows[lb]["rate_a"], "rate_new": rows[lb]["rate_b"],
              "diff": round(rows[lb]["rate_b"] - rows[lb]["rate_a"], 3), "p": rows[lb]["p"], "significant": rows[lb]["significant"],
              "human_psa": None if hum[lb] is None else round(hum[lb], 4)} for lb in LABELS if lb in rows]
    sc = [s for s in shift if s["human_psa"] is not None and pos.get(s["label"], 0) >= MIN_HUMAN_POS]
    golds = {i: gold(by_id[i]) for i in by_id}
    gids = [i for i in ids if golds[i]]
    identical = sum(runs["new"][i].get("raw") == runs["rerun"][i].get("raw") for i in rids)
    desc = {"shift": sorted(shift, key=lambda s: -abs(s["diff"])),
            "spearman_human_vs_abs_shift": round(spearman([s["human_psa"] for s in sc], [abs(s["diff"]) for s in sc]), 4) if len(sc) >= 3 else None,
            "f1_vs_gold": {"n_docs": len(gids), "old": f1_table(lab("old", gids), golds, gids), "new": f1_table(lab("new", gids), golds, gids)},
            "rerun_identical": {"both_ok": len(rids), "identical": identical},
            "labels_per_comment": {run: round(statistics.fmean(len(runs[run][i]["labels"]) for i in xs), 3)
                                   for run, xs in (("old", ids), ("new", ids), ("rerun", rids)) if xs}}
    return {"n_sample": len(sample), "n_docs": len(ids), "A1": a1, "A2": a2, "A3": a3, "descriptive": desc}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    a1, a2, a3, ds = o["A1"], o["A2"], o["A3"], o["descriptive"]
    L = ["# T59 · 通用标注任务：GoEmotions 情绪多标签，Qwen2.5-7B → Qwen3-8B\n",
         f"> 由 `scripts/t59_goemotions.py` 生成，{o['meta']['run_at']}。按 `artifacts/t59_goemotions_plan.md` 执行，只分析这一次。"
         f"抽样 {o['n_sample']:,} 条评论，旧、新两边都成功的 {o['n_docs']:,} 条；两次机会都失败的："
         f"{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| A1 同一批文本，换尺子造出变化（主要） | 显著 {a1['significant']}/{a1['tested']} 个类别；重跑 {a1['rerun_significant']}/{a1['rerun_tested']}；"
         f"单侧 Fisher p = {a1['fisher_p_one_sided']} | {yes(a1['holds'])} |",
         f"| A2 直接比较报假变化、桥接压得住（主要） | 直接比较不受控且越大越糟：{yes(a2['naive_fails_and_worsens'])}；"
         f"bridge_reg 在重抽 30%、50% 时受控：{yes(a2['bridge_reg_controlled'])}（判定线 {a2['verdicts']['controlled_threshold']}） | {yes(a2['holds'])} |",
         f"| A3 人说不准的类别，模型也最不一致（次要） | {a3['categories']} 个类别，Spearman ρ = {a3['spearman']}，单侧置换 p = {a3['perm_p_one_sided']} | {yes(a3['holds'])} |",
         "\n## A2 各档（至少报出一处假变化的分割比例）\n", "| 窗口总数 | 重抽 | naive | remeasure | bridge_reg | ratio |", "|---:|---:|---:|---:|---:|---:|"]
    for n, by_f in a2["results"].items():
        for f, cell in by_f.items():
            L.append(f"| {n} | {f} | {cell['naive']['share_splits_any']:.3f} | {cell['remeasure']['share_splits_any']:.3f} | "
                     f"{cell['bridge_reg']['share_splits_any']:.3f} | {cell['ratio']['share_splits_any']:.3f} |")
    L += ["\n## 只描述\n",
          f"- 人与人一致率对出现率变化幅度的 Spearman：{ds['spearman_human_vs_abs_shift']}",
          f"- 对金标准的宏平均 F1（{ds['f1_vs_gold']['n_docs']:,} 条有金标准的评论）：旧 {ds['f1_vs_gold']['old']['macro_f1']}，"
          f"新 {ds['f1_vs_gold']['new']['macro_f1']}",
          f"- 每条评论的类别数：`{json.dumps(ds['labels_per_comment'], ensure_ascii=False)}`；重跑两遍逐字相同 "
          f"{ds['rerun_identical']['identical']}/{ds['rerun_identical']['both_ok']}",
          "\n### 各类出现率（按变化幅度排）\n", "| 类别 | 旧 | 新 | 差 | p | BH 显著 | 人与人一致率 |", "|---|---:|---:|---:|---:|---|---:|"]
    L += [f"| {s['label']} | {s['rate_old']:.3f} | {s['rate_new']:.3f} | {s['diff']:+.3f} | {s['p']} | {yes(s['significant'])} | "
          f"{'—' if s['human_psa'] is None else s['human_psa']} |" for s in ds["shift"]]
    L += ["\n### A3 各类的两种一致率\n", "| 类别 | 人与人 | 模型与模型 | 人工正标注次数 |", "|---|---:|---:|---:|"]
    L += [f"| {c} | {v['human_psa']} | {v['model_psa']} | {v['human_pos']} |"
          for c, v in sorted(a3["per_category"].items(), key=lambda kv: kv[1]["human_psa"])]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    if not os.path.exists(SAMPLE):
        raise SystemExit("data/goemotions/goemotions_sample.jsonl 还不存在：先用 t59_modelscope.py --import-results 导入云上的结果")
    sample = [json.loads(l) for l in io.open(SAMPLE, encoding="utf-8") if l.strip()]
    ids = [c["record_id"] for c in sample]
    runs, failed, tokens = {}, {}, {}
    for key, label in RUNS.items():
        p = os.path.join(GE, "runs", f"{label}.jsonl")
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划三次运行都跑完以后才分析一次")
        rows, tries = load_labels(p)
        failed[label] = failed_after_two(label, rows, tries, ids)
        runs[key] = rows
        tokens[label] = {"median_input": statistics.median([r["input_tokens"] for r in rows.values() if r["input_tokens"] is not None]),
                         "median_output": statistics.median([r["output_tokens"] for r in rows.values() if r["output_tokens"] is not None])}
    o = analyze(sample, runs)
    o["failed"], o["tokens"] = failed, tokens
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "runs": RUNS, "sample": os.path.relpath(SAMPLE, W)}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t59_goemotions.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t59_goemotions.md"))
    print(f"已写出 artifacts/t59_goemotions.{{md,json}}：A1 {o['A1']['holds']}（{o['A1']['significant']}/{o['A1']['tested']} 对重跑 "
          f"{o['A1']['rerun_significant']}/{o['A1']['rerun_tested']}），A2 {o['A2']['holds']}，A3 {o['A3']['holds']}（ρ = {o['A3']['spearman']}）")
    return 0


def self_test() -> int:
    rng = random.Random(3)
    # 合成：每类有自己的「清楚程度」q；人和模型都按 q 判，q 低的类别人和人、模型和模型都更不一致；新模型系统性多判几类
    q = {lb: 0.35 + 0.6 * k / (len(LABELS) - 1) for k, lb in enumerate(LABELS)}
    base = {lb: 0.03 + 0.12 * rng.random() for lb in LABELS}
    sample, runs = [], {"old": {}, "new": {}, "rerun": {}}
    shifted = set(LABELS[:6])
    for i in range(2400):
        truth = {lb for lb in LABELS if rng.random() < base[lb]}
        ratings = []
        for _ in range(3):
            ratings.append({"rater_id": 0, "labels": [lb for lb in LABELS if (lb in truth and rng.random() < q[lb]) or
                                                      (lb not in truth and rng.random() < (1 - q[lb]) * 0.05)]})
        rid = f"c{i}"
        sample.append({"record_id": rid, "text": "x", "ratings": ratings})
        old = {lb for lb in LABELS if (lb in truth and rng.random() < q[lb]) or (lb not in truth and rng.random() < (1 - q[lb]) * 0.05)}
        new = set(old) | {lb for lb in shifted if rng.random() < 0.10}
        runs["old"][rid] = {"labels": old, "raw": sorted(old)}
        runs["new"][rid] = {"labels": new, "raw": sorted(new)}
        runs["rerun"][rid] = {"labels": set(new), "raw": sorted(new)}
    o = analyze(sample, runs, r_a2=40, sizes=(400, 1000, None), perm=500)
    assert o["A1"]["holds"] and o["A1"]["rerun_significant"] == 0 and o["A1"]["significant"] >= len(shifted), o["A1"]
    assert o["A2"]["naive_fails_and_worsens"] and o["A2"]["bridge_reg_controlled"] and o["A2"]["holds"], o["A2"]["verdicts"]
    assert o["A3"]["holds"] and o["A3"]["spearman"] > 0.3, o["A3"]
    assert o["descriptive"]["rerun_identical"]["identical"] == 2400 and o["descriptive"]["f1_vs_gold"]["old"]["macro_f1"] is not None
    same = {"old": runs["old"], "new": runs["old"], "rerun": runs["old"]}
    o2 = analyze(sample, same, r_a2=40, sizes=(400, 1000, None), perm=200)
    assert not o2["A1"]["holds"] and o2["A1"]["significant"] == 0 and not o2["A2"]["naive_fails_and_worsens"], (o2["A1"], o2["A2"]["verdicts"])
    assert psa([(1, 1), (1, 0), (0, 0), (0, 1)]) == 0.5 and psa([(0, 0)]) is None
    assert abs(spearman([1, 2, 3, 4], [10, 20, 30, 40]) - 1) < 1e-12 and abs(spearman([1, 2, 3], [3, 2, 1]) + 1) < 1e-12
    assert ranks([5, 1, 5, 3]) == [3.5, 1.0, 3.5, 2.0]
    assert gold({"ratings": [{"labels": ["joy"]}, {"labels": ["joy", "love"]}, {"labels": ["love", "joy"]}]}) == {"joy", "love"}
    rows = [{"record_id": "a", "status": "failed"}, {"record_id": "a", "status": "failed"}, {"record_id": "a", "status": "succeeded",
            "labels": ["joy"]}, {"record_id": "b", "status": "succeeded", "labels": ["joy"]}]
    import tempfile
    tmp = tempfile.mkdtemp(prefix="t59_selftest_")
    p = os.path.join(tmp, "r.jsonl")
    io.open(p, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
    got, tries = load_labels(p)
    assert set(got) == {"b"} and tries["a"] == 3 and failed_after_two("x", got, tries, ["a", "b"]) == 1
    try:
        failed_after_two("x", got, collections.Counter({"b": 1, "a": 1}), ["a", "b"])
        raise AssertionError("只失败过一次的应当挡住")
    except SystemExit:
        pass
    print("自检通过：新模型系统性多判几类时 A1、A2 成立、重跑为 0；类别越含糊人和模型都越不一致时 A3 成立；"
          "什么也没变时 A1 不成立、直接比较也不报假变化；一致率、Spearman、金标准的算法手算一致；只认前两次尝试")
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

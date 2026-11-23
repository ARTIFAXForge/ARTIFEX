# -*- coding: utf-8 -*-
"""T69 · 托管模型的新旧版本（GLM-4.7-Flash → GLM-5.3-Flash）在 GoEmotions 上是否也只挪门槛

按 artifacts/t69_glm_plan.md 执行，只分析一次，真跑必须加 --final。
数据：T66 样本的前 5,000 条（金标准同 T66）；运行：data/goemotions/t69/runs/ge69_*.jsonl（scripts/t69_glm_runner.py 的输出）。
托管模型只给生成的标签，没有逐类分数，所以把标签当作 ±1 的「分数」交给 T66 的函数：
  H1 换版本超过重跑噪声：t66.k1_pair（成对精确 McNemar，BH 0.05），参照 = GLM-5.3 的两遍；
  H2 挪的是门槛：t66.k2_pair（命中率、虚报率 → d′、c 和两种反事实的复现份额）；它顺带算的 AUC 在二值标签上
     只是平衡准确率，不当作与门槛无关的辨别力，照报不判；
  H3 回归桥接控制假变化：t34.analyze 的安慰剂（同 T59 A2、T66 K3a 的设计），判定用 t34.verdicts 的 H2。
用法（在 paper/ 下）：
  python scripts/t69_glm.py --self-test
  python scripts/t69_glm.py --final          写 artifacts/t69_glm.{md,json}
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

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t66 = _load("t66", "t66_criterion.py")
t34, t42 = t66.t34, t66.t42
RUNS_DIR = os.path.join(W, "data", "goemotions", "t69", "runs")
N_USE = 5_000
A_RUN, B_RUN, B_RERUN = "ge69_glm47_r1", "ge69_glm53_r1", "ge69_glm53_r2"
SIZES, R_SPLITS, SEED_SPLIT = (400, 1000, 2000, None), 200, 20261128
MAX_FAIL_SHARE = 0.10


def load_run(label: str, ids: list):
    """→ (d, 信息)：d 为 n × 28，标签为 +1/−1，失败的评论整行 NaN；运行文件不存在时返回 (None, None)。"""
    path = os.path.join(RUNS_DIR, label + ".jsonl")
    if not os.path.exists(path):
        return None, None
    pos = {i: k for k, i in enumerate(ids)}
    d = np.full((len(ids), t66.K), np.nan)
    models, seen = {}, set()
    for line in io.open(path, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["id"] not in pos or r["id"] in seen:
            continue
        seen.add(r["id"])
        if r.get("labels") is not None:
            d[pos[r["id"]]] = np.where(np.array(r["labels"], bool), 1.0, -1.0)
            models[r.get("model")] = models.get(r.get("model"), 0) + 1
    fail = int(np.isnan(d).any(1).sum())
    return d, {"rows_seen": len(seen), "failed_or_missing": fail, "served_models": models}


def degenerate(d, info) -> list:
    why = t66.degenerate(d)
    if info["failed_or_missing"] > MAX_FAIL_SHARE * d.shape[0]:
        why.append(f"failed or missing {info['failed_or_missing']}")
    return why


def analyze(rows: list, runs: dict, infos: dict, sizes=SIZES, r_splits=R_SPLITS) -> dict:
    G, Rs = t66.gold_arrays(rows)
    deg = {k: degenerate(v, infos[k]) for k, v in runs.items() if v is not None}
    usable = {k for k, v in runs.items() if v is not None and not deg[k]}
    out = {"n_sample": len(rows), "runs": infos, "degenerate": {k: v for k, v in deg.items() if v},
           "profiles": {k: t66.run_profile(runs[k], G) for k in sorted(usable)}}
    if not {A_RUN, B_RUN, B_RERUN} <= usable:
        out["status"] = "not testable"
        out["verdicts"] = {"H1": None, "H2": None, "H3": None}
        return out
    dA, dB, dR = runs[A_RUN], runs[B_RUN], runs[B_RERUN]
    ref = t66.k1_pair(dB, dR)
    sw = t66.k1_pair(dA, dB)
    p = t42.fisher_greater(sw["significant"], sw["tested"], sw["significant"] + ref["significant"],
                           sw["tested"] + ref["tested"])
    h1 = bool(sw["significant"] > 0 and sw["share"] > ref["share"] and p < 0.05)
    out["H1"] = {"rerun": {"significant": ref["significant"], "tested": ref["tested"], "share": round(ref["share"], 4),
                           "flips": int(((dB > 0) != (dR > 0)).sum())},
                 "switch": {"significant": sw["significant"], "tested": sw["tested"], "share": round(sw["share"], 4),
                            "fisher_p_one_sided": float(f"{p:.3g}"), "rows": sw["rows"]},
                 "holds": h1}
    k2 = t66.k2_pair(dA, dB, G)
    judged = bool("share_c" in k2 and not math.isnan(k2["share_c"]) and k2["mean_abs_dq"] >= t66.MIN_DQ_K2)
    out["H2"] = {"switch": k2, "judged": judged,
                 "holds": bool(judged and k2["share_c"] > k2["share_d"] and k2["share_c"] >= 0.8),
                 "note": "AUC from +/-1 labels is balanced accuracy, not a criterion-free measure; reported, not judged"}
    ok = ~np.isnan(dA).any(1) & ~np.isnan(dB).any(1)
    A, B = (dA[ok] > 0).astype(np.int8), (dB[ok] > 0).astype(np.int8)
    t66.t32.K = A.shape[1]
    res = t34.analyze(A, B, sizes=sizes, r=r_splits, seed=SEED_SPLIT)
    v = t34.verdicts(res, r=r_splits)
    out["H3"] = {"results": res, "t34_verdicts": v, "holds": bool(v["H2_bridge_reg_controlled_at_30pct"]),
                 "n_both": int(ok.sum())}
    out["flips_by_r"] = t66.flips_by_r(dA, dB, Rs)
    out["verdicts"] = {"H1": out["H1"]["holds"], "H2": out["H2"]["holds"], "H3": out["H3"]["holds"]}
    return out


def fmt(x, nd=3):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def write_md(o: dict, path: str) -> None:
    yes = {True: "成立", False: "不成立", None: "不可检验"}
    L = ["# T69 · 结果（按 artifacts/t69_glm_plan.md 执行）", "",
         f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}；样本 {o['n_sample']} 条（T66 样本的前 5,000 条）。", "",
         "## 判定", "", "| 项 | 判定 |", "|---|---|"]
    for k, name in (("H1", "换版本超过重跑噪声"), ("H2", "挪的是门槛"), ("H3", "回归桥接控制假变化")):
        L.append(f"| {k} {name} | {yes[o['verdicts'][k]]} |")
    L += ["", "## 运行", "", "| 运行 | 读到的行 | 失败或缺 | 模型回报的名字 |", "|---|---|---|---|"]
    for k, v in o["runs"].items():
        if v:
            L.append(f"| {k} | {v['rows_seen']} | {v['failed_or_missing']} | {v['served_models']} |")
    if o["degenerate"]:
        L += ["", "退化的运行：" + "；".join(f"{k}：{', '.join(x)}" for k, x in o["degenerate"].items())]
    L += ["", "| 运行 | 每条标签数 | 宏平均 F1 |", "|---|---|---|"]
    for k, v in o["profiles"].items():
        L.append(f"| {k} | {v['labels_per_comment']} | {v['macro_f1']} |")
    if "H1" in o:
        h1, k2, h3 = o["H1"], o["H2"]["switch"], o["H3"]
        L += ["", "## H1", "",
              f"重跑（GLM-5.3 两遍）：显著 {h1['rerun']['significant']}/{h1['rerun']['tested']}，翻转 {h1['rerun']['flips']} 格；"
              f"换版本：显著 {h1['switch']['significant']}/{h1['switch']['tested']}，单侧 Fisher p = {h1['switch']['fisher_p_one_sided']}", "",
              "## H2", "",
              f"平均 |Δq| {100 * k2['mean_abs_dq']:.2f} pp；share_c {fmt(k2['share_c'])}，share_d {fmt(k2['share_d'])}；"
              f"命中与虚报同向 {k2['co_move']}/{k2['co_move_of']}；中位 |Δc| {fmt(k2['median_abs_dc'])}，中位 |Δd′| {fmt(k2['median_abs_dd'])}；"
              f"（二值标签上的 AUC 差中位数 {fmt(k2['median_abs_dauc'])}，只是平衡准确率，照报不判）", "",
              "## H3", "", f"两遍都成功的评论 {h3['n_both']} 条；t34 判定：{h3['t34_verdicts']}", "",
              "| 窗口总数 | 桥接比例 | naive | bridge_reg | ratio |", "|---|---|---|---|---|"]
        for n, byf in h3["results"].items():
            for f, r in byf.items():
                L.append(f"| {n} | {f} | {r['naive']['share_splits_any']} | {r['bridge_reg']['share_splits_any']} | "
                         f"{r['ratio']['share_splits_any']} |")
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")


def self_test() -> int:
    rows, dA, dB = t66.synth(n=3000)
    lab = lambda d: np.where(d > 0, 1.0, -1.0)     # noqa: E731  托管模型只有标签
    rng = np.random.default_rng(4)
    dR = lab(dB).copy()
    flip = rng.random(dR.shape) < 0.01                 # 重跑：少量对称翻转
    dR[flip] *= -1
    runs = {A_RUN: lab(dA), B_RUN: lab(dB), B_RERUN: dR}
    infos = {k: {"rows_seen": 3000, "failed_or_missing": 0, "served_models": {"x": 3000}} for k in runs}
    o = analyze(rows, runs, infos, sizes=(1000, None), r_splits=40)
    assert o["verdicts"]["H1"] and o["verdicts"]["H2"] and o["verdicts"]["H3"], (o["verdicts"], o["H2"]["switch"].get("share_c"))
    # 什么也没变：H1 不成立，H2 不进判定
    o0 = analyze(rows, {A_RUN: lab(dA), B_RUN: lab(dA), B_RERUN: dR * 0 + lab(dA)}, infos, sizes=(1000,), r_splits=10)
    assert not o0["verdicts"]["H1"] and not o0["H2"]["judged"], o0["verdicts"]
    # 失败过多 → 退化，不可检验
    bad = lab(dB).copy()
    bad[:400] = np.nan
    infos_bad = dict(infos)
    infos_bad[B_RUN] = {"rows_seen": 3000, "failed_or_missing": 400, "served_models": {}}
    ob = analyze(rows, {A_RUN: lab(dA), B_RUN: bad, B_RERUN: dR}, infos_bad, sizes=(1000,), r_splits=5)
    assert ob["verdicts"]["H1"] is None and B_RUN in ob["degenerate"], ob["degenerate"]
    write_md(o, os.devnull)
    json.dumps(t66.jsonable(o))
    print(f"T69 自检通过：只挪门槛的合成数据上 H1、H2、H3 成立（share_c {o['H2']['switch']['share_c']:.3f}）；"
          "什么也没变时 H1 不成立、H2 不进判定；失败超过 10% 的运行按退化处理；输出能写。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        print("真跑要加 --final（计划规定只分析一次）")
        return 2
    rows = t66.load_sample()[:N_USE]
    ids = [r["record_id"] for r in rows]
    runs, infos = {}, {}
    for k in (A_RUN, B_RUN, B_RERUN):
        runs[k], infos[k] = load_run(k, ids)
    o = analyze(rows, runs, infos)
    os.makedirs(paths.ARTIFACTS, exist_ok=True)
    json.dump(t66.jsonable(o), io.open(os.path.join(paths.ARTIFACTS, "t69_glm.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t69_glm.md"))
    print(f"已写出 artifacts/t69_glm.{{md,json}}：H1 {o['verdicts']['H1']}，H2 {o['verdicts']['H2']}，H3 {o['verdicts']['H3']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

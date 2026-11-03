# -*- coding: utf-8 -*-
"""T64 · GoEmotions「要求引用原文」臂：每个情绪都要引出原话，Qwen2.5-7B 与 Qwen3-8B 的差距会不会比写区分规则缩得更多（F1–F4）

按 artifacts/t64_goemotions_evidence_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。运行在 data/goemotions/runs/：
原提示词 ge_qwen25_7b_r1、ge_qwen3_8b_r1（T59），区分规则 ge_qwen25_7b_def_r1、ge_qwen3_8b_def_r1（T63），
要求引用 ge_qwen25_7b_evid_r1、ge_qwen3_8b_evid_r1（第 F 组）。只认前两次尝试里的成功。
Δ_c = Qwen3-8B 的出现率 − Qwen2.5-7B 的出现率，p̄_c = 两者的平均；相对差距 R = Σ|Δ_c| / Σ p̄_c。
  - F1（主要）：9 个目标类别（同 T63）上 R_T,evid < R_T,orig，且差的单侧 95% 上界 < 0（原提示词、要求引用四次运行都成功的评论）
  - F2（次要）：R_T,evid < R_T,def，且差的单侧 95% 上界 < 0（区分规则、要求引用四次运行都成功的评论）
  - F3（次要）：27 个情绪（不含 neutral）上 R_all,evid < R_all,orig，且差的单侧 95% 上界 < 0（同 F1 的评论）
  - F4（次要，代价检查）：两个模型对金标准的宏平均 F1，要求引用后都不低于原提示词减 0.02（同 F1 的评论里有金标准的）
  区间：按评论有放回重抽 10,000 次（numpy default_rng，seed 20261112，每 500 次一批）；先抽 F1、F3 用的，再从同一个 rng 抽 F2 用的。
  - 只描述：每类的出现率与 Δ（三种提示词）；目标类别的绝对差距 G_T；neutral 的出现率；目标类别上的模型间特定正一致率；
    每个模型原提示词对要求引用的逐条 Jaccard；两次都失败的条数；格式和引文第一次就通过的比例；evidence 的长度

用法（在 paper/ 下）：
  python scripts/t64_goemotions_evidence.py --final
  python scripts/t64_goemotions_evidence.py --self-test
输出：artifacts/t64_goemotions_evidence.{md,json}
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
RUNS = {"orig_a": "ge_qwen25_7b_r1", "orig_b": "ge_qwen3_8b_r1", "def_a": "ge_qwen25_7b_def_r1", "def_b": "ge_qwen3_8b_def_r1",
        "evid_a": "ge_qwen25_7b_evid_r1", "evid_b": "ge_qwen3_8b_evid_r1"}
SEED, F1_TOL = 20261112, 0.02


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t63 = _load("t63_goemotions_definition", "t63_goemotions_definition.py")   # matrix、weights、bootstrap、pooled_psa、jaccard；TARGETS 同 T63
t59g = t63.t59g
LABELS, TARGETS, TI = t63.LABELS, t63.TARGETS, t63.TI
EMO = [k for k, lab in enumerate(LABELS) if lab != "neutral"]
NEUTRAL = LABELS.index("neutral")
B_BOOT = t63.B_BOOT


def rel_gap(prev: dict, a: str, b: str, cols: list) -> np.ndarray:
    num = np.abs(prev[b][:, cols] - prev[a][:, cols]).sum(axis=1)
    den = ((prev[a][:, cols] + prev[b][:, cols]) / 2).sum(axis=1)
    return num / np.maximum(den, 1e-12)


def first_pass_share(label: str, ok: list) -> float | None:
    """格式和引文第一次就通过的比例：这一条的原始回复里只有一个 HTTP 200（同 t47.run_profile）。没有原始回复就不算。"""
    d = os.path.join(GE, "runs", "_raw", label)
    if not os.path.isdir(d):
        return None
    first = seen = 0
    for rid in ok:
        p = os.path.join(d, f"{rid}.jsonl")
        if os.path.exists(p):
            seen += 1
            first += sum(json.loads(l).get("status") == 200 for l in io.open(p, encoding="utf-8") if l.strip()) == 1
    return round(first / seen, 4) if seen else None


def evidence_stats(label: str) -> dict | None:
    p = os.path.join(GE, "runs", f"{label}.jsonl")
    if not os.path.exists(p):
        return None
    lens = [len(e[1]) for l in io.open(p, encoding="utf-8") if l.strip() for r in [json.loads(l)]
            if r.get("status") == "succeeded" for e in r.get("evidence") or [] if e[0] != "neutral"]
    return {"quotes": len(lens), "mean_chars": round(statistics.fmean(lens), 1) if lens else None,
            "median_chars": statistics.median(lens) if lens else None}


def analyze(sample: list, runs: dict, b_total: int = B_BOOT) -> dict:
    order = [c["record_id"] for c in sample]
    by_id = {c["record_id"]: c for c in sample}
    rng = np.random.default_rng(SEED)
    # F1、F3：原提示词与要求引用
    ids_oe = [i for i in order if all(i in runs[k] for k in ("orig_a", "orig_b", "evid_a", "evid_b"))]
    m_oe = {k: t63.matrix(runs[k], ids_oe) for k in ("orig_a", "orig_b", "evid_a", "evid_b")}

    def s_oe(prev, Wt, m):
        rt_o, rt_e = rel_gap(prev, "orig_a", "orig_b", TI), rel_gap(prev, "evid_a", "evid_b", TI)
        ra_o, ra_e = rel_gap(prev, "orig_a", "orig_b", EMO), rel_gap(prev, "evid_a", "evid_b", EMO)
        return np.stack([rt_o, rt_e, rt_e - rt_o, ra_o, ra_e, ra_e - ra_o], axis=1)
    p_oe, b_oe = t63.bootstrap(s_oe, m_oe, rng, b_total)
    # F2：区分规则与要求引用
    ids_de = [i for i in order if all(i in runs[k] for k in ("def_a", "def_b", "evid_a", "evid_b"))]
    m_de = {k: t63.matrix(runs[k], ids_de) for k in ("def_a", "def_b", "evid_a", "evid_b")}

    def s_de(prev, Wt, m):
        rt_d, rt_e = rel_gap(prev, "def_a", "def_b", TI), rel_gap(prev, "evid_a", "evid_b", TI)
        return np.stack([rt_d, rt_e, rt_e - rt_d], axis=1)
    p_de, b_de = t63.bootstrap(s_de, m_de, rng, b_total)
    up = lambda b, col: float(np.quantile(b[:, col], 0.95))                                  # noqa: E731
    f1 = {"n_docs": len(ids_oe), "R_T_orig": round(float(p_oe[0]), 4), "R_T_evid": round(float(p_oe[1]), 4), "change": round(float(p_oe[2]), 4),
          "upper95_one_sided": round(up(b_oe, 2), 4), "holds": bool(p_oe[2] < 0 and up(b_oe, 2) < 0)}
    f2 = {"n_docs": len(ids_de), "R_T_def": round(float(p_de[0]), 4), "R_T_evid": round(float(p_de[1]), 4), "change": round(float(p_de[2]), 4),
          "upper95_one_sided": round(up(b_de, 2), 4), "holds": bool(p_de[2] < 0 and up(b_de, 2) < 0)}
    f3 = {"n_docs": len(ids_oe), "R_all_orig": round(float(p_oe[3]), 4), "R_all_evid": round(float(p_oe[4]), 4), "change": round(float(p_oe[5]), 4),
          "upper95_one_sided": round(up(b_oe, 5), 4), "holds": bool(p_oe[5] < 0 and up(b_oe, 5) < 0)}
    golds = {i: t59g.gold(by_id[i]) for i in by_id}
    gids = [i for i in ids_oe if golds[i]]
    mf = {k: t59g.f1_table({i: runs[k][i]["labels"] for i in gids}, golds, gids)["macro_f1"] for k in ("orig_a", "orig_b", "evid_a", "evid_b")}
    f4 = {"n_docs": len(gids), "macro_f1": mf, "tolerance": F1_TOL,
          "holds": bool(all(mf[f"evid_{m}"] is not None and mf[f"orig_{m}"] is not None and mf[f"evid_{m}"] >= mf[f"orig_{m}"] - F1_TOL for m in "ab"))}
    # 只描述：六次运行都成功的评论上
    ids6 = [i for i in order if all(i in runs[k] for k in RUNS)]
    m6 = {k: t63.matrix(runs[k], ids6) for k in RUNS}
    pr = {k: m6[k].mean(axis=0) for k in RUNS}
    per = [{"label": lab, "target": lab in TARGETS, **{k: round(float(pr[k][j]), 4) for k in RUNS},
            **{f"delta_{arm}": round(float(pr[f"{arm}_b"][j] - pr[f"{arm}_a"][j]), 4) for arm in ("orig", "def", "evid")}}
           for j, lab in enumerate(LABELS)]
    ones = np.ones((1, len(ids6)))
    psa_t = {arm: round(float(t63.pooled_psa(ones, m6, f"{arm}_a", f"{arm}_b", TI)[0]), 4) for arm in ("orig", "def", "evid")}
    g_t = {arm: round(float(np.abs(pr[f"{arm}_b"][TI] - pr[f"{arm}_a"][TI]).sum()), 4) for arm in ("orig", "def", "evid")}
    gold_neutral = round(statistics.fmean("neutral" in golds[i] for i in ids6), 4) if ids6 else None
    desc = {"n_docs_all_six": len(ids6), "per_label": sorted(per, key=lambda r: -abs(r["delta_orig"])), "G_T": g_t, "psa_targets": psa_t,
            "neutral": {"gold": gold_neutral, **{k: round(float(pr[k][NEUTRAL]), 4) for k in RUNS}},
            "jaccard_orig_vs_evid": {m: t63.jaccard(runs[f"orig_{m}"], runs[f"evid_{m}"],
                                                    [i for i in order if i in runs[f"orig_{m}"] and i in runs[f"evid_{m}"]]) for m in "ab"},
            "labels_per_comment": {k: round(float(m6[k].sum(axis=1).mean()), 3) for k in RUNS}}
    return {"n_sample": len(sample), "F1": f1, "F2": f2, "F3": f3, "F4": f4, "descriptive": desc,
            "bootstrap": {"B": b_total, "seed": SEED, "chunk": t63.CHUNK, "order": "F1/F3 first, then F2"}}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    f1, f2, f3, f4, ds = o["F1"], o["F2"], o["F3"], o["F4"], o["descriptive"]
    L = ["# T64 · GoEmotions「要求引用原文」臂：每个情绪都要引出原话\n",
         f"> 由 `scripts/t64_goemotions_evidence.py` 生成，{o['meta']['run_at']}。按 `artifacts/t64_goemotions_evidence_plan.md` 执行，只分析这一次。"
         f"旧 = Qwen2.5-7B-Instruct，新 = Qwen3-8B；R = Σ|Δ| / Σ平均出现率。两次机会都失败的："
         f"{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| F1 要求引用能缩小目标类别的差距（主要） | R_T {f1['R_T_orig']:.3f} → {f1['R_T_evid']:.3f}，变化 {f1['change']:+.3f}，"
         f"单侧 95% 上界 {f1['upper95_one_sided']:+.3f}（{f1['n_docs']:,} 条） | {yes(f1['holds'])} |",
         f"| F2 比区分规则缩得更多 | 区分规则 {f2['R_T_def']:.3f}，要求引用 {f2['R_T_evid']:.3f}，差 {f2['change']:+.3f}，"
         f"单侧 95% 上界 {f2['upper95_one_sided']:+.3f}（{f2['n_docs']:,} 条） | {yes(f2['holds'])} |",
         f"| F3 全部 27 个情绪也缩小 | R_all {f3['R_all_orig']:.3f} → {f3['R_all_evid']:.3f}，单侧 95% 上界 {f3['upper95_one_sided']:+.3f} | {yes(f3['holds'])} |",
         f"| F4 对人工的准确率没有明显下降 | 宏平均 F1：`{json.dumps(f4['macro_f1'])}`（容差 {f4['tolerance']}，{f4['n_docs']:,} 条） | {yes(f4['holds'])} |",
         "\n## 只描述\n",
         f"- 目标类别的绝对差距 G_T：`{json.dumps(ds['G_T'])}`；目标类别上的模型间特定正一致率：`{json.dumps(ds['psa_targets'])}`",
         f"- neutral 的出现率（人工金标准 {ds['neutral']['gold']}）：`{json.dumps({k: v for k, v in ds['neutral'].items() if k != 'gold'})}`",
         f"- 每个模型原提示词对要求引用的逐条 Jaccard：旧 {ds['jaccard_orig_vs_evid']['a']}，新 {ds['jaccard_orig_vs_evid']['b']}",
         f"- 每条评论的类别数：`{json.dumps(ds['labels_per_comment'])}`",
         f"- 运行情况：`{json.dumps(o.get('runs', {}), ensure_ascii=False)}`",
         f"\n### 各类出现率（六次运行都成功的 {ds['n_docs_all_six']:,} 条；按原提示词的变化幅度排；* 为目标类别）\n",
         "| 类别 | 旧·原 | 新·原 | Δ 原 | Δ 区分规则 | 旧·引用 | 新·引用 | Δ 引用 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    L += [f"| {r['label']}{' *' if r['target'] else ''} | {r['orig_a']:.3f} | {r['orig_b']:.3f} | {r['delta_orig']:+.3f} | {r['delta_def']:+.3f} | "
          f"{r['evid_a']:.3f} | {r['evid_b']:.3f} | {r['delta_evid']:+.3f} |" for r in ds["per_label"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    sample, runs, failed = t63.load_runs(RUNS)
    o = analyze(sample, runs)
    o["failed"] = failed
    o["runs"] = {RUNS[k]: {"first_pass_share": first_pass_share(RUNS[k], list(runs[k])), "evidence": evidence_stats(RUNS[k])}
                 for k in ("evid_a", "evid_b")}
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "runs": RUNS, "targets": TARGETS}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t64_goemotions_evidence.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t64_goemotions_evidence.md"))
    print(f"已写出 artifacts/t64_goemotions_evidence.{{md,json}}：F1 {o['F1']['holds']}（R_T {o['F1']['R_T_orig']} → {o['F1']['R_T_evid']}），"
          f"F2 {o['F2']['holds']}，F3 {o['F3']['holds']}，F4 {o['F4']['holds']}")
    return 0


def synthetic(n: int, g: dict, rng: random.Random, shrink_all: float = 1.0) -> tuple:
    """合成：两个模型；新模型在目标类别上多判 g[提示词]；要求引用时两个模型的标签都按 shrink_all 同比例变少。"""
    base = {lab: 0.05 + 0.1 * rng.random() for lab in LABELS}
    sample, runs = [], {k: {} for k in RUNS}
    for i in range(n):
        truth = {lab for lab in LABELS if rng.random() < base[lab]}
        sample.append({"record_id": f"c{i}", "text": "x", "ratings": [{"rater_id": r, "labels": sorted(x for x in truth if rng.random() < 0.7)}
                                                                       for r in range(3)]})
        for arm in ("orig", "def", "evid"):
            keep = shrink_all if arm == "evid" else 1.0
            a = {lab for lab in truth if rng.random() < keep}
            extra = {lab for lab in TARGETS if rng.random() < g[arm]}
            b = {lab for lab in a | extra if lab in a or rng.random() < keep}
            runs[f"{arm}_a"][f"c{i}"] = {"labels": a or {"neutral"}, "raw": sorted(a or {"neutral"})}
            runs[f"{arm}_b"][f"c{i}"] = {"labels": b or {"neutral"}, "raw": sorted(b or {"neutral"})}
    return sample, runs


def self_test() -> int:
    rng = random.Random(9)
    s, r = synthetic(3000, {"orig": 0.12, "def": 0.08, "evid": 0.02}, rng)
    o = analyze(s, r, b_total=600)
    assert o["F1"]["holds"] and o["F2"]["holds"] and o["F3"]["holds"], (o["F1"], o["F2"], o["F3"])
    s2, r2 = synthetic(3000, {"orig": 0.12, "def": 0.04, "evid": 0.12}, rng)
    o2 = analyze(s2, r2, b_total=600)
    assert not o2["F1"]["holds"] and not o2["F2"]["holds"], (o2["F1"], o2["F2"])
    # 标签同比例变少、差距没有真正缩小时，相对差距不应当显示缩小（排除「标签少了差距自然小」）
    s3, r3 = synthetic(4000, {"orig": 0.10, "def": 0.10, "evid": 0.10}, rng, shrink_all=0.5)
    o3 = analyze(s3, r3, b_total=600)
    assert not o3["F1"]["holds"], o3["F1"]
    assert o3["descriptive"]["G_T"]["evid"] < 0.7 * o3["descriptive"]["G_T"]["orig"], o3["descriptive"]["G_T"]   # 绝对差距会「假缩小」
    prev = {"a": np.array([[0.2, 0.1]]), "b": np.array([[0.3, 0.1]])}
    assert abs(rel_gap(prev, "a", "b", [0, 1])[0] - 0.1 / 0.35) < 1e-12
    print("自检通过：要求引用后差距真缩小时 F1、F2、F3 成立；没缩小时不成立；标签同比例变少、差距只是跟着变小时 F1 不成立；相对差距手算一致")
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

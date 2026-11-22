# -*- coding: utf-8 -*-
# 用法（在 paper/ 下，要后端能导入）：python scripts/x02_goemotions_sdt_explore.py
# 2026-11-22 写的探索性分析：只打印、不写文件、不是检验；用到的运行都已经按计划分析过。它找出的方向要另写计划、
# 在新的运行上预注册检验，不能拿这里的数当确认性结果。
"""探索性（只打印，不写文件）：GoEmotions 现有运行上的三个问题，给下一步的预注册找方向。
1) 信号检测论：换尺子时变的主要是判定标准 c，还是辨别力 d'？（对金标准 = 至少两位评分者给的标签）
2) 翻转落在哪：两次运行在某条评论某个类别上读数不同（翻转），是不是集中在评分者意见不一（0 < r < 1）的地方？
3) 不同换法伤到的是不是同一批类别（|Δ出现率| 的 Spearman）。
读法同 t59：每条评论只认前两次尝试里的成功；只用所有运行都成功的评论。"""
import collections
import io
import json
import math
import os
import sys

import numpy as np
from scipy.stats import norm, spearmanr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402  同目录的 paths.py
W = paths.PAPER
GE = os.path.join(W, "data", "goemotions")
LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
RUNS = {"q25": "ge_qwen25_7b_r1", "q3": "ge_qwen3_8b_r1", "q3b": "ge_qwen3_8b_r2", "awq": "ge_qwen3_8b_awq_r1",
        "awqb": "ge_qwen3_8b_awq_r2", "q25def": "ge_qwen25_7b_def_r1", "q3def": "ge_qwen3_8b_def_r1",
        "q25evid": "ge_qwen25_7b_evid_r1", "q3evid": "ge_qwen3_8b_evid_r1"}


def load(label):
    rows, tries = {}, collections.Counter()
    for line in io.open(os.path.join(GE, "runs", label + ".jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r["record_id"]
        if rid in rows:
            continue
        tries[rid] += 1
        if r.get("status") == "succeeded" and tries[rid] <= 2:
            rows[rid] = set(r.get("labels") or [])
    return rows


sample = {json.loads(l)["record_id"]: json.loads(l) for l in io.open(os.path.join(GE, "goemotions_sample.jsonl"), encoding="utf-8") if l.strip()}
R = {k: load(v) for k, v in RUNS.items()}
ids = [i for i in sample if all(i in R[k] for k in R)]
print(f"comments read by all {len(R)} runs: {len(ids)} of {len(sample)}")

# 评分者：每条评论每个类别，选它的评分者比例 r
nr = {i: len(sample[i]["ratings"]) for i in ids}
cnt = {i: collections.Counter(l for r in sample[i]["ratings"] for l in set(r["labels"])) for i in ids}
gold = {i: {l for l, k in cnt[i].items() if k >= 2} for i in ids}
gids = [i for i in ids if gold[i]]
print(f"comments with a gold label (>= 2 raters agree on some category): {len(gids)}")


def sdt(run, lab, use):
    """对金标准的命中率 H、虚报率 F（对数线性校正），d' 与 c（等方差模型）。"""
    pos = [i for i in use if lab in gold[i]]
    neg = [i for i in use if lab not in gold[i]]
    h = (sum(lab in R[run][i] for i in pos) + 0.5) / (len(pos) + 1)
    f = (sum(lab in R[run][i] for i in neg) + 0.5) / (len(neg) + 1)
    zh, zf = norm.ppf(h), norm.ppf(f)
    return {"p": len(pos) / len(use), "H": h, "F": f, "d": zh - zf, "c": -(zh + zf) / 2,
            "q": sum(lab in R[run][i] for i in use) / len(use)}


def q_of(p, d, c):
    return p * norm.cdf(d / 2 - c) + (1 - p) * norm.cdf(-d / 2 - c)


print("\n=== 1) SDT: what changes when the instrument changes (labels with >= 30 gold positives) ===")
PAIRS = [("q25", "q3", "upgrade Qwen2.5-7B -> Qwen3-8B"), ("q3", "awq", "quantization bf16 -> AWQ"),
         ("q3", "q3b", "rerun Qwen3-8B"), ("q3", "q3def", "prompt: boundary rules (Qwen3)"),
         ("q3", "q3evid", "prompt: quoted evidence (Qwen3)"), ("q25def", "q3def", "upgrade under boundary rules")]
keep = [l for l in LABELS if sum(l in gold[i] for i in gids) >= 30]
print(f"labels kept: {len(keep)}")
for a, b, name in PAIRS:
    rows = []
    for l in keep:
        A, B = sdt(a, l, gids), sdt(b, l, gids)
        dq = B["q"] - A["q"]
        dq_c = q_of(A["p"], A["d"], B["c"]) - q_of(A["p"], A["d"], A["c"])     # 只换判定标准
        dq_d = q_of(A["p"], B["d"], A["c"]) - q_of(A["p"], A["d"], A["c"])     # 只换辨别力
        rows.append((l, dq, dq_c, dq_d, B["c"] - A["c"], B["d"] - A["d"]))
    dq, dqc, dqd = (np.array([r[k] for r in rows]) for k in (1, 2, 3))
    dc, dd = (np.array([r[k] for r in rows]) for k in (4, 5))
    ss = float(np.sum(dq ** 2))
    share_c = 1 - float(np.sum((dq - dqc) ** 2)) / ss if ss else float("nan")
    share_d = 1 - float(np.sum((dq - dqd) ** 2)) / ss if ss else float("nan")
    print(f"- {name}: mean|dq| {100*np.mean(np.abs(dq)):.2f} pp; median|dc| {np.median(np.abs(dc)):.3f}, median|dd'| {np.median(np.abs(dd)):.3f}; "
          f"share of sum(dq^2) reproduced by criterion-only {share_c:.2f}, by sensitivity-only {share_d:.2f}; "
          f"corr(dq, dq_c) {np.corrcoef(dq, dqc)[0,1]:.2f}, corr(dq, dq_d) {np.corrcoef(dq, dqd)[0,1]:.2f}")

print("\n=== 2) where flips fall: by the share r of raters who chose the category ===")
def bins(r):
    if r == 0: return "r=0"
    if r < 0.5: return "0<r<.5"
    if r < 1: return ".5<=r<1"
    return "r=1"
order = ["r=0", "0<r<.5", ".5<=r<1", "r=1"]
for a, b, name in PAIRS[:5]:
    n, flips, up, down = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    for i in ids:
        for l in LABELS:
            k = bins(cnt[i][l] / nr[i])
            n[k] += 1
            x, y = l in R[a][i], l in R[b][i]
            if x != y:
                flips[k] += 1
                up[k] += (y and not x)
                down[k] += (x and not y)
    tot = sum(flips.values())
    print(f"- {name}: total flips {tot}; " + "; ".join(
        f"{k}: rate {100*flips[k]/n[k]:.2f}% (share of flips {100*flips[k]/max(tot,1):.0f}%, net {up[k]-down[k]:+d})" for k in order))
print("  cells per bin: " + ", ".join(f"{k} {n[k]}" for k in order))

print("\n=== 3) do different switches hit the same categories? Spearman of |dq| over 28 labels ===")
def dq_vec(a, b):
    return np.array([sum(l in R[b][i] for i in ids) / len(ids) - sum(l in R[a][i] for i in ids) / len(ids) for l in LABELS])
V = {name: dq_vec(a, b) for a, b, name in PAIRS}
names = list(V)
for x in range(len(names)):
    for y in range(x + 1, len(names)):
        rho = spearmanr(np.abs(V[names[x]]), np.abs(V[names[y]])).correlation
        print(f"  |dq| {names[x]}  vs  {names[y]}: {rho:.2f}")

print("\n=== 4) human ambiguity per label vs switch damage ===")
amb = []
for l in LABELS:
    touched = [i for i in ids if cnt[i][l] > 0]
    amb.append(sum(cnt[i][l] / nr[i] < 1 for i in touched) / max(len(touched), 1) if touched else float("nan"))
amb = np.array(amb)
for a, b, name in PAIRS:
    rel = np.abs(V[name]) / np.maximum(np.array([sum(l in R[a][i] for i in ids) / len(ids) for l in LABELS]), 1e-3)
    print(f"- {name}: Spearman(ambiguity share, |dq|) {spearmanr(amb, np.abs(V[name])).correlation:.2f}; "
          f"(ambiguity, relative |dq|) {spearmanr(amb, rel).correlation:.2f}")

print("\n=== 5) co-movement of hit rate and false-alarm rate; global vs label-specific criterion shift ===")
for a, b, name in PAIRS:
    same = tot = 0
    dcs = []
    for l in keep:
        A, B = sdt(a, l, gids), sdt(b, l, gids)
        dh, df = B["H"] - A["H"], B["F"] - A["F"]
        if abs(dh) > 1e-9 and abs(df) > 1e-9:
            tot += 1
            same += (dh > 0) == (df > 0)
        dcs.append(B["c"] - A["c"])
    dcs = np.array(dcs)
    print(f"- {name}: H and F move the same way for {same}/{tot} labels; mean dc {dcs.mean():+.3f}, sd across labels {dcs.std(ddof=1):.3f}")

# -*- coding: utf-8 -*-
"""S1 · 用人工 gold 校准的语义匹配，重算跨模型一致性

动机
----
T8a 用字符 2-gram 做了"放宽匹配"，最松口径下一致性 0.5229。但那只是语义匹配的
粗糙代理。对照文献用的是 embedding cosine ≥ 0.85——不过那个 0.85 是在 E5 上定的，
**不能直接搬到别的模型**：不同嵌入模型的 cosine 分布差别很大。

做法（比照搬阈值更严谨）
----
1. 用本地缓存的 BAAI/bge-m3（无需下载）
2. **在 100 对人工标注的技能对 gold 上校准阈值**：gold 里每对都有人判定的
   "是否同一技能"，取让 F1 最大 / 让精确率 ≥ 0.95 的 cosine 作为阈值
3. 用校准后的阈值，在真实 JD 回放的 10 条逐例上重算 Jaccard

顺带产出
----
"bge-m3 余弦阈值"本身就是一个**简单而强的基线**，可以和 ESCO+E5+LLM、OpenFuse
放在同一张表里比（T13）。

只读仓库与本地模型缓存，不下载；产出只写到 paper/ 下。
"""
from __future__ import annotations

import io
import json
import os
import sys

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

GOLD = os.path.join(paths.DATA, "dev_gold_recovered.jsonl")
REPLAY = os.path.join(paths.BACKEND, "evaluation", "job_evolution_real_jd_replay.json")
OUT = paths.ARTIFACTS
SNAP = paths.bge_m3_snapshot()

_TOK = AutoTokenizer.from_pretrained(SNAP)
_MOD = AutoModel.from_pretrained(SNAP).to("cuda").eval().half()


def embed(texts):
    out = []
    for i in range(0, len(texts), 64):
        b = _TOK(texts[i:i + 64], padding=True, truncation=True, max_length=64,
                 return_tensors="pt").to("cuda")
        with torch.no_grad():
            h = _MOD(**b).last_hidden_state[:, 0]
        out.append(torch.nn.functional.normalize(h.float(), dim=-1).cpu().numpy())
    return np.vstack(out)


def calibrate():
    rows = [json.loads(l) for l in io.open(GOLD, encoding="utf-8") if l.strip()]
    L = embed([r["left"] for r in rows])
    R = embed([r["right"] for r in rows])
    cos = (L * R).sum(1)
    y = np.array([bool(r["expected"]) for r in rows])
    diff = [r.get("gold_difficulty") for r in rows]

    best = None
    sweep = []
    for t in np.round(np.arange(0.50, 0.99, 0.01), 2):
        pred = cos >= t
        tp = int((pred & y).sum()); fp = int((pred & ~y).sum())
        fn = int((~pred & y).sum()); tn = int((~pred & ~y).sum())
        p = tp / (tp + fp) if tp + fp else 1.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        acc = (tp + tn) / len(y)
        fmr = fp / (fp + tn) if fp + tn else 0.0
        row = {"t": float(t), "P": round(p, 4), "R": round(r, 4), "F1": round(f1, 4),
               "acc": round(acc, 4), "false_merge_rate": round(fmr, 4),
               "tp": tp, "fp": fp, "fn": fn, "tn": tn}
        sweep.append(row)
        if best is None or f1 > best["F1"]:
            best = row
    # 精确率优先的阈值：P ≥ 0.95 中召回最高的
    prec = [r for r in sweep if r["P"] >= 0.95]
    prec_best = max(prec, key=lambda r: (r["R"], -r["t"])) if prec else None
    # 零误合并阈值：false_merge = 0 中召回最高的（与 OpenFuse 的设计目标同口径）
    zero = [r for r in sweep if r["fp"] == 0]
    zero_best = max(zero, key=lambda r: (r["R"], -r["t"])) if zero else None

    # 分难度看最佳 F1 阈值下的表现
    t = best["t"]
    by_diff = {}
    for d in ("easy", "medium", "hard"):
        idx = [i for i, x in enumerate(diff) if x == d]
        if not idx:
            continue
        pr = cos[idx] >= t
        yy = y[idx]
        by_diff[d] = {"n": len(idx), "acc": round(float((pr == yy).mean()), 4)}

    pos, neg = cos[y], cos[~y]
    return {
        "n_pairs": len(rows),
        "cos_positive": {"mean": round(float(pos.mean()), 4), "min": round(float(pos.min()), 4)},
        "cos_negative": {"mean": round(float(neg.mean()), 4), "max": round(float(neg.max()), 4)},
        "best_f1": best, "precision_first": prec_best, "zero_false_merge": zero_best,
        "by_difficulty_at_best_f1": by_diff,
        "sweep": sweep,
        "pairs": [{"left": r["left"], "right": r["right"], "expected": r["expected"],
                   "relation": r.get("gold_relation_type"), "cos": round(float(c), 4)}
                  for r, c in zip(rows, cos)],
    }


def jaccard_semantic(added, removed, shared, nb, na, thr):
    if not added or not removed:
        m = shared
    else:
        A, R = embed(added), embed(removed)
        S = A @ R.T
        used_a, used_r, hit = set(), set(), 0
        for flat in np.argsort(-S, axis=None):
            i, j = divmod(int(flat), S.shape[1])
            if S[i, j] < thr:
                break
            if i in used_a or j in used_r:
                continue
            used_a.add(i); used_r.add(j); hit += 1
        m = shared + hit
    union = nb + na - m
    return m / union if union > 0 else 1.0


def main() -> int:
    cal = calibrate()
    d = json.load(io.open(REPLAY, encoding="utf-8"))
    thresholds = {
        "精确匹配": None,
        f"gold 校准·零误合并 (t={cal['zero_false_merge']['t']})": cal["zero_false_merge"]["t"]
        if cal["zero_false_merge"] else None,
        f"gold 校准·精确率≥0.95 (t={cal['precision_first']['t']})": cal["precision_first"]["t"]
        if cal["precision_first"] else None,
        f"gold 校准·最佳 F1 (t={cal['best_f1']['t']})": cal["best_f1"]["t"],
        "文献口径 0.85（未校准，仅对照）": 0.85,
        "极宽松 0.70（上界参考）": 0.70,
    }
    per = []
    for ex in d["examples"]:
        sk = ex.get("skills") or {}
        nb, na, sh = sk.get("before_count"), sk.get("after_count"), sk.get("shared_count")
        if nb is None:
            continue
        added = list(dict.fromkeys(sk.get("added") or []))
        removed = list(dict.fromkeys(sk.get("removed") or []))
        row = {"title": ex.get("title", "")[:26]}
        for name, t in thresholds.items():
            if t is None and name == "精确匹配":
                row[name] = sh / (nb + na - sh)
            elif t is None:
                row[name] = None
            else:
                row[name] = jaccard_semantic(added, removed, sh, nb, na, t)
        per.append(row)

    summary = {}
    for name in thresholds:
        vals = [r[name] for r in per if r[name] is not None]
        if vals:
            summary[name] = {"mean": round(float(np.mean(vals)), 4),
                             "median": round(float(np.median(vals)), 4)}

    out = {"generated_at": "2026-10-02", "model": "BAAI/bge-m3（本地缓存，[CLS] 池化，fp16）",
           "calibration": cal, "replay_summary": summary,
           "replay_per_example": [{k: (round(v, 4) if isinstance(v, float) else v)
                                   for k, v in r.items()} for r in per]}
    os.makedirs(OUT, exist_ok=True)
    json.dump(out, io.open(os.path.join(OUT, "semantic_matching.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# S1 · 用人工 gold 校准的语义匹配\n")
    w("> T8a 用字符 2-gram 做放宽匹配，最松口径一致性 0.5229。但字符匹配只是语义匹配的粗糙代理。")
    w("> 对照文献用 embedding cosine ≥ 0.85，**可那个阈值是在 E5 上定的，不能搬到别的模型**。\n")
    w("> 本文用本地缓存的 **BAAI/bge-m3**（未下载任何东西），**在 100 对人工 gold 上校准阈值**，")
    w("> 再用校准后的阈值重算真实 JD 回放的一致性。\n")
    w("## 一、在 100 对人工 gold 上校准\n")
    w(f"正例（人判为同一技能）cos 均值 **{cal['cos_positive']['mean']}**，最小 {cal['cos_positive']['min']}；")
    w(f"负例（人判为不同技能）cos 均值 **{cal['cos_negative']['mean']}**，最大 {cal['cos_negative']['max']}。\n")
    w("| 阈值选法 | 阈值 t | Precision | Recall | F1 | Accuracy | 误合并率 |")
    w("|---|---:|---:|---:|---:|---:|---:|")
    for lab, key in (("零误合并（OpenFuse 设计目标同口径）", "zero_false_merge"),
                     ("精确率 ≥ 0.95", "precision_first"), ("最佳 F1", "best_f1")):
        r = cal[key]
        if r:
            w(f"| {lab} | **{r['t']}** | {r['P']:.3f} | {r['R']:.3f} | {r['F1']:.3f} | "
              f"{r['acc']:.3f} | {r['false_merge_rate']:.3f} |")
    w("| *对照：ESCO+E5+LLM 文献基线* | — | 1.000 | 0.880 | 0.936 | 0.940 | 0.000 |")
    w("")
    w("> **bge-m3 单独一个余弦阈值，就是一个简单而强的基线。**")
    w("> 这张表可以直接并进 T13（OpenFuse 上 gold）的三方对比，变成四方对比。\n")
    w("## 二、用校准阈值重算真实 JD 回放的一致性\n")
    w("| 匹配口径 | 平均 Jaccard | 中位 Jaccard |")
    w("|---|---:|---:|")
    for name, v in summary.items():
        w(f"| {name} | **{v['mean']:.4f}** | {v['median']:.4f} |")
    w("")
    w("## 三、和文献对照\n")
    zf = cal["zero_false_merge"]["t"] if cal["zero_false_merge"] else None
    key = next((k for k in summary if "最佳 F1" in k), None)
    w("| 研究 | 领域 | 跨模型一致性 |")
    w("|---|---|---|")
    w("| 架构决策检测 | 软件工程 | Jaccard 0.73 – 0.94 |")
    w("| 临床标准抽取 | 医疗 | Jaccard 0.53 / 0.76 / 0.84 |")
    w(f"| **ARTIFEX · 精确匹配** | 中文岗位 | **{summary['精确匹配']['mean']:.4f}** |")
    if key:
        w(f"| **ARTIFEX · bge-m3 校准语义匹配（最佳 F1）** | 中文岗位 | **{summary[key]['mean']:.4f}** |")
    w("")
    w("## 四、典型配对的余弦值（来自 gold）\n")
    w("看人判定的关系类型和模型余弦是否吻合：\n")
    w("| 左 | 右 | 人判 | 关系类型 | bge-m3 cos |")
    w("|---|---|---|---|---:|")
    shown = sorted(cal["pairs"], key=lambda p: -p["cos"])
    pick = shown[:6] + shown[len(shown) // 2 - 3: len(shown) // 2 + 3] + shown[-6:]
    for p in pick:
        w(f"| {p['left']} | {p['right']} | {'同' if p['expected'] else '异'} | "
          f"{p['relation']} | {p['cos']:.3f} |")
    w("")
    w("## 局限\n")
    w("- 回放逐例只有 10 条；gold 只有 100 对（dev 划分）。T8 扩到 500 组后应在 test 划分上复验阈值")
    w("- 校准与评估用的是同一批 gold（dev），存在轻微的过拟合乐观偏差；正式结果应在 test_gold 上报")
    w("- `shared` 名单未存储，语义匹配只在 added × removed 之间找额外配对")

    io.open(os.path.join(OUT, "semantic_matching.md"), "w", encoding="utf-8").write("\n".join(L))

    print("=== gold 校准 ===")
    print("正例 cos 均值 %.3f | 负例 cos 均值 %.3f" % (cal["cos_positive"]["mean"], cal["cos_negative"]["mean"]))
    for lab, key2 in (("零误合并", "zero_false_merge"), ("P>=0.95", "precision_first"), ("最佳F1", "best_f1")):
        r = cal[key2]
        if r:
            print("  %-8s t=%.2f  P=%.3f R=%.3f F1=%.3f acc=%.3f FMR=%.3f"
                  % (lab, r["t"], r["P"], r["R"], r["F1"], r["acc"], r["false_merge_rate"]))
    print("=== 回放一致性 ===")
    for name, v in summary.items():
        print("  %-38s mean=%.4f median=%.4f" % (name, v["mean"], v["median"]))
    print("已写出:", os.path.join(OUT, "semantic_matching.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

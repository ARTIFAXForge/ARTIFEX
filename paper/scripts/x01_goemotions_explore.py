# -*- coding: utf-8 -*-
"""X01 · 探索性（事后、只描述，不是登记的检验）：在 T59 已经看过的 GoEmotions 数据上试的几个想法

2026-11-03 晚上的会话里为了找「统一解释」和新方向做的探索，数字记在 drafts/ideas_2026-11-03.md。
这些分析是在看过 T59 结果以后才想到、才做的，论文里只能当事后描述用，不能当检验。不写任何结果文件，只打印。
  1. 换一位人工标注员：两位标注员都标过的同一批评论上，各类别比例的配对检验（McNemar 精确检验，BH 0.05，
     任一边出现 ≥ 10 次）；同样这些评论上 Qwen2.5-7B → Qwen3-8B、Qwen3-8B 重跑做同样的检验
  2. 标注员的「松紧」：每位标注员在同一条评论上比其他标注员多选或少选的比例，在标注员之间的标准差（扣掉抽样噪声），
     和模型换代的偏移比；另在 √(p(1−p)) 的尺度上再比一次（排除基础出现率）
  3. 逐格（评论 × 类别）：按人工投票数分组，模型分歧的比例；高出现率一边是否包含低的一边（嵌套）；最常见的「改名」
  4. 粗粒度：GoEmotions 公布的 Ekman 六类、正负情感三类（映射凭记忆写的，正式用之前要对原文件）
  5. 新模型是不是更接近人工：旧模型偏离金标准的程度与换代偏移的关系
  6. 文本辅助桥接（要 scikit-learn）：在桥接样本上训练 TF-IDF + 逻辑回归预测新模型的标签，看有效重读比例提高多少

用法（在 paper/ 下）：python scripts/x01_goemotions_explore.py [--skip-assist]
"""
from __future__ import annotations

import argparse
import collections
import io
import itertools
import json
import math
import os
import statistics as st
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
GE = os.path.join(paths.PAPER, "data", "goemotions")
L = ["admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire", "disappointment",
     "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy", "love", "nervousness", "optimism",
     "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral"]
EKMAN = {"anger": ["anger", "annoyance", "disapproval"], "disgust": ["disgust"], "fear": ["fear", "nervousness"],
         "joy": ["joy", "amusement", "approval", "excitement", "gratitude", "love", "optimism", "relief", "pride", "admiration", "desire", "caring"],
         "sadness": ["sadness", "disappointment", "embarrassment", "grief", "remorse"], "surprise": ["surprise", "realization", "confusion", "curiosity"]}
SENT = {"positive": ["amusement", "excitement", "joy", "love", "desire", "optimism", "caring", "pride", "admiration", "gratitude", "relief", "approval"],
        "negative": ["fear", "nervousness", "remorse", "embarrassment", "disappointment", "sadness", "grief", "disgust", "anger", "annoyance", "disapproval"],
        "ambiguous": ["realization", "surprise", "curiosity", "confusion"]}


def run(label: str) -> dict:
    out, tries = {}, collections.Counter()
    for line in io.open(os.path.join(GE, "runs", f"{label}.jsonl"), encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            tries[r["record_id"]] += 1
            if r.get("status") == "succeeded" and tries[r["record_id"]] <= 2 and r["record_id"] not in out:
                out[r["record_id"]] = set(r["labels"])
    return out


def mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def bh(ps: list, q: float = 0.05) -> list:
    m, order, k = len(ps), sorted(range(len(ps)), key=lambda i: ps[i]), 0
    for rank, i in enumerate(order, 1):
        if ps[i] <= q * rank / m:
            k = rank
    rej = set(order[:k])
    return [i in rej for i in range(m)]


def shifts(x: dict, y: dict, ids: list, min_occ: int = 10) -> list:
    res = []
    for c in L:
        a, b = [c in x[i] for i in ids], [c in y[i] for i in ids]
        if max(sum(a), sum(b)) < min_occ:
            continue
        res.append((c, (sum(b) - sum(a)) / len(ids), mcnemar_p(sum(u and not v for u, v in zip(a, b)), sum(v and not u for u, v in zip(a, b)))))
    return [(c, d, p, s) for (c, d, p), s in zip(res, bh([p for _, _, p in res]))]


def spearman(x: list, y: list) -> float:
    def rank(v):
        o, r, i = sorted(range(len(v)), key=lambda k: v[k]), [0.0] * len(v), 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    rx, ry = rank(x), rank(y)
    mx, my = st.mean(rx), st.mean(ry)
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-assist", action="store_true", help="不做第 6 项（要 scikit-learn）")
    a = ap.parse_args()
    rows = {json.loads(l)["record_id"]: json.loads(l) for l in io.open(os.path.join(GE, "goemotions_sample.jsonl"), encoding="utf-8") if l.strip()}
    A, B, B2 = run("ge_qwen25_7b_r1"), run("ge_qwen3_8b_r1"), run("ge_qwen3_8b_r2")
    gold = lambda i, labs: sum(any(c in rt["labels"] for c in labs) for rt in rows[i]["ratings"]) >= 2          # noqa: E731

    print("== 1. 同一批评论上：换一位人工标注员 / 换模型 / 模型重跑，显著变化的类别数（BH 0.05）")
    rat = collections.defaultdict(dict)
    for rid, r in rows.items():
        for rt in r["ratings"]:
            rat[rt["rater_id"]][rid] = set(rt["labels"])
    pairs = collections.Counter()
    for r in rows.values():
        for x, y in itertools.combinations(sorted({rt["rater_id"] for rt in r["ratings"]}), 2):
            pairs[(x, y)] += 1
    tot = collections.Counter()
    for (x, y), _n in pairs.most_common(12):
        ids = [i for i in rat[x] if i in rat[y] and i in A and i in B and i in B2]
        h, m, r = shifts(rat[x], rat[y], ids), shifts(A, B, ids), shifts(B, B2, ids)
        hs, ms, rs = (sum(s for *_, s in t) for t in (h, m, r))
        tot.update({"human": hs, "model": ms, "rerun": rs})
        print(f"  标注员 {x:>3}–{y:<3} {len(ids):4d} 条：人 {hs:2d}/{len(h):2d}  模型 {ms:2d}/{len(m):2d}  重跑 {rs}/{len(r)}")
    print(f"  合计：{dict(tot)}")

    print("\n== 2. 标注员的松紧差异 vs 模型换代的偏移（28 类）")
    lean = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows.values():
        rts = r["ratings"]
        for k, rt in enumerate(rts):
            others = [o for j, o in enumerate(rts) if j != k]
            for c in L:
                lean[rt["rater_id"]][c].append((c in rt["labels"]) - sum(c in o["labels"] for o in others) / len(others))
    big = [x for x in lean if len(lean[x][L[0]]) >= 200]
    ids = [i for i in rows if i in A and i in B]
    pa = {c: sum(c in A[i] for i in ids) / len(ids) for c in L}
    pb = {c: sum(c in B[i] for i in ids) / len(ids) for c in L}
    sd, d, pm = [], [], []
    for c in L:
        means = [st.mean(lean[x][c]) for x in big]
        noise = st.mean(st.pvariance(lean[x][c]) / len(lean[x][c]) for x in big)
        sd.append(math.sqrt(max(st.pstdev(means) ** 2 - noise, 0)))
        d.append(abs(pb[c] - pa[c]))
        pm.append((pa[c] + pb[c]) / 2)
    s = [math.sqrt(max(p * (1 - p), 1e-9)) for p in pm]
    print(f"  {len(big)} 位标注员（≥ 200 条）；Spearman(松紧标准差, |偏移|) = {spearman(sd, d):.3f}；"
          f"除以 √(p(1−p)) 以后 = {spearman([x / v for x, v in zip(sd, s)], [x / v for x, v in zip(d, s)]):.3f}；"
          f"|偏移| / 松紧标准差 的中位数 = {st.median(x / y for x, y in zip(d, sd) if y > 0):.2f}")

    print("\n== 3. 逐格：按人工投票数分组，模型分歧和重跑翻转的比例")
    ids3 = [i for i in rows if i in A and i in B and i in B2 and len(rows[i]["ratings"]) >= 3]
    cell, dis, rer = collections.Counter(), collections.Counter(), collections.Counter()
    for i in ids3:
        n = len(rows[i]["ratings"])
        for c in L:
            v = sum(c in rt["labels"] for rt in rows[i]["ratings"])
            k = "无人选" if v == 0 else "全选" if v == n else ("一人选" if v == 1 else "两人以上选")
            cell[k] += 1
            dis[k] += (c in A[i]) != (c in B[i])
            rer[k] += (c in B[i]) != (c in B2[i])
    for k in ("无人选", "一人选", "两人以上选", "全选"):
        print(f"  {k}：占格子 {100 * cell[k] / sum(cell.values()):.1f}%，模型分歧 {100 * dis[k] / cell[k]:.2f}%，"
              f"占全部分歧 {100 * dis[k] / sum(dis.values()):.1f}%，重跑翻转 {100 * rer[k] / cell[k]:.3f}%")
    top = sorted(L, key=lambda c: -abs(sum(c in B[i] for i in ids3) - sum(c in A[i] for i in ids3)))[:10]
    for c in top:
        lo_s, hi_s = (A, B) if sum(c in A[i] for i in ids3) < sum(c in B[i] for i in ids3) else (B, A)
        lo = [i for i in ids3 if c in lo_s[i]]
        print(f"  嵌套 {c}：{sum(c in hi_s[i] for i in lo) / max(len(lo), 1):.3f}")
    swap = collections.Counter((c1, c2) for i in ids3 for c1 in A[i] - B[i] for c2 in B[i] - A[i])
    print("  最常见的「改名」（旧模型的类别 → 新模型的类别，评论数）：", swap.most_common(8))

    print("\n== 4. 粗粒度（Ekman 六类、正负情感三类，各加 neutral）")
    ids4 = [i for i in rows if i in A and i in B and i in B2]
    for name, M in (("细类别", {c: [c] for c in L}), ("Ekman", EKMAN | {"neutral": ["neutral"]}), ("正负情感", SENT | {"neutral": ["neutral"]})):
        tot_abs, sig, out = 0.0, 0, []
        for g, labs in M.items():
            xa = [bool(A[i] & set(labs)) for i in ids4]
            xb = [bool(B[i] & set(labs)) for i in ids4]
            dd = (sum(xb) - sum(xa)) / len(ids4)
            tot_abs += abs(dd)
            sig += mcnemar_p(sum(u and not v for u, v in zip(xa, xb)), sum(v and not u for u, v in zip(xa, xb))) < 0.05 / len(M)
            out.append(f"{g} {100 * sum(xa) / len(ids4):.1f}→{100 * sum(xb) / len(ids4):.1f}（人工 {100 * sum(gold(i, labs) for i in ids4) / len(ids4):.1f}）")
        print(f"  {name}：Σ|偏移| {100 * tot_abs:.1f} 个百分点，{len(M)} 组里 Bonferroni 显著 {sig} 组" + ("" if len(M) > 7 else "；" + "；".join(out)))

    print("\n== 5. 新模型是不是更接近人工")
    ids5 = ids
    pg = {c: sum(gold(i, [c]) for i in ids5) / len(ids5) for c in L}
    dev = [pa[c] - pg[c] for c in L]
    sh = [pb[c] - pa[c] for c in L]
    lg = lambda p: math.log(max(p, 1e-4) / max(1 - p, 1e-4))                                      # noqa: E731
    print(f"  Spearman(旧−人, 新−旧) = {spearman(dev, sh):.3f}；Spearman(|旧−人|, |新−旧|) = {spearman([abs(x) for x in dev], [abs(x) for x in sh]):.3f}；"
          f"标准化后 {spearman([abs(x) / v for x, v in zip(dev, s)], [abs(x) / v for x, v in zip(sh, s)]):.3f}；"
          f"logit 尺度 {spearman([abs(lg(pa[c]) - lg(pg[c])) for c in L], [abs(lg(pb[c]) - lg(pa[c])) for c in L]):.3f}")
    print(f"  新模型更接近人工的类别 {sum(abs(pb[c] - pg[c]) < abs(pa[c] - pg[c]) for c in L)}/28；平均偏差 "
          f"{100 * st.mean(abs(pa[c] - pg[c]) for c in L):.2f} → {100 * st.mean(abs(pb[c] - pg[c]) for c in L):.2f} 个百分点")

    if a.skip_assist:
        return 0
    print("\n== 6. 文本辅助桥接（TF-IDF + 逻辑回归，在桥接样本上训练，在其余样本上看）")
    import numpy as np
    from scipy.sparse import csr_matrix, hstack
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    ids6 = sorted(ids)
    labs = sorted({c for i in ids6 for c in A[i] | B[i]})
    X = hstack([TfidfVectorizer(min_df=3, ngram_range=(1, 2), sublinear_tf=True).fit_transform([rows[i]["text"] for i in ids6]),
                csr_matrix(np.array([[c in A[i] for c in labs] for i in ids6], dtype=float))]).tocsr()
    rng = np.random.default_rng(7)
    for f in (0.1, 0.3):
        eff = []
        for c in ("disappointment", "annoyance", "disapproval", "approval", "disgust", "desire", "amusement", "gratitude", "anger", "curiosity"):
            y = np.array([c in B[i] for i in ids6], dtype=float)
            x = np.array([c in A[i] for i in ids6], dtype=float)
            S = rng.random(len(ids6)) < f
            R = ~S
            r2a = 1 - np.mean((y[R] - np.polyval(np.polyfit(x[S], y[S], 1), x[R])) ** 2) / np.var(y[R])
            r2t = 1 - np.mean((y[R] - LogisticRegression(C=2.0, max_iter=2000).fit(X[S], y[S]).predict_proba(X[R])[:, 1]) ** 2) / np.var(y[R])
            eff.append((1 / (r2a + (1 - r2a) / f), 1 / (max(r2t, 0) + (1 - max(r2t, 0)) / f)))
        print(f"  重读 {f:.0%}：有效重读比例（全部重读 = 1）只用旧标签 {np.mean([e[0] for e in eff]):.3f}，加文本模型 {np.mean([e[1] for e in eff]):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

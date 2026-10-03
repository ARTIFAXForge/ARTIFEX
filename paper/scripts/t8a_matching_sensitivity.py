# -*- coding: utf-8 -*-
"""T8a · 匹配口径敏感性：24.93% 这个数有多依赖"精确匹配"？

动机（文献驱动）：
  对照研究报告的跨模型一致性是 Jaccard 0.53–0.94，但它们用的是**语义匹配**
  （embedding cosine ≥ 0.85）。ARTIFEX 的 24.93% 是**精确匹配**。
  这不是同一把尺子——审稿人一定会问。

本脚本在 10 条逐例数据上，用四种逐渐放宽的匹配口径重算 Jaccard，
看结论对口径有多敏感。

只读仓库里的评测结果文件，产出只写到 paper/ 下。
"""
from __future__ import annotations

import io
import json
import os
import re
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

SRC = os.path.join(paths.BACKEND, "evaluation", "job_evolution_real_jd_replay.json")
OUT = paths.ARTIFACTS

_PUNCT = re.compile(r"[\s\u3000·•・/\\\-_()（）\[\]【】,，、。.;；:：]+")
_ABILITY = re.compile(r"(能力|技能|经验|意识|思维|素养|水平|知识)$")


def canon(s: str) -> str:
    return _PUNCT.sub("", s.strip().casefold())


def stem(s: str) -> str:
    """去掉中文里常见的"包装词"后缀，如 沟通能力 -> 沟通。"""
    t = canon(s)
    prev = None
    while prev != t:
        prev = t
        t = _ABILITY.sub("", t)
    return t or canon(s)


def ngrams(s: str, n: int = 2) -> set:
    t = canon(s)
    if len(t) < n:
        return {t}
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def dice(a: str, b: str) -> float:
    A, B = ngrams(a), ngrams(b)
    if not A or not B:
        return 0.0
    return 2 * len(A & B) / (len(A) + len(B))


def jaccard_exact(a, b):
    A, B = set(a), set(b)
    return len(A & B) / len(A | B) if (A | B) else 1.0


def jaccard_by(key, a, b):
    A = {key(x) for x in a}
    B = {key(x) for x in b}
    return len(A & B) / len(A | B) if (A | B) else 1.0


def jaccard_fuzzy(a, b, thr=0.6):
    """贪心最大匹配：Dice 相似度 >= thr 视为同一技能。"""
    A, B = list(dict.fromkeys(a)), list(dict.fromkeys(b))
    used = set()
    hit = 0
    for x in A:
        best, bj = None, 0.0
        for j, y in enumerate(B):
            if j in used:
                continue
            d = dice(x, y)
            if d > bj:
                best, bj = j, d
        if best is not None and bj >= thr:
            used.add(best)
            hit += 1
    union = len(A) + len(B) - hit
    return hit / union if union else 1.0


def extra_matches(added, removed, key=None, thr=None) -> int:
    """在 added × removed 之间找额外配对（近义词就藏在这里）。贪心最大匹配。"""
    used = set()
    hit = 0
    for x in added:
        best, bj = None, 0.0
        for j, y in enumerate(removed):
            if j in used:
                continue
            if key is not None:
                ok = key(x) == key(y)
                sc = 1.0 if ok else 0.0
            else:
                sc = dice(x, y)
            if sc > bj:
                best, bj = j, sc
        if best is not None and bj >= (thr if thr is not None else 1.0):
            used.add(best)
            hit += 1
    return hit


def main() -> int:
    d = json.load(io.open(SRC, encoding="utf-8"))
    rows = []
    for ex in d["examples"]:
        sk = ex.get("skills") or {}
        added = list(dict.fromkeys(sk.get("added") or []))
        removed = list(dict.fromkeys(sk.get("removed") or []))
        nb, na = sk.get("before_count"), sk.get("after_count")
        shared = sk.get("shared_count")
        if nb is None or na is None or shared is None:
            continue

        def j_with(extra: int) -> float:
            m = shared + extra
            union = nb + na - m
            return m / union if union > 0 else 1.0

        rows.append({
            "title": ex.get("title", "")[:28],
            "n_before": nb, "n_after": na, "shared": shared,
            "exact": round(j_with(0), 4),
            "canon": round(j_with(extra_matches(added, removed, key=canon)), 4),
            "stem": round(j_with(extra_matches(added, removed, key=stem)), 4),
            "fuzzy60": round(j_with(extra_matches(added, removed, thr=0.6)), 4),
            "fuzzy50": round(j_with(extra_matches(added, removed, thr=0.5)), 4),
        })

    def agg(k):
        v = [r[k] for r in rows]
        return {"mean": round(statistics.mean(v), 4),
                "median": round(statistics.median(v), 4)}

    summary = {k: agg(k) for k in ("exact", "canon", "stem", "fuzzy60", "fuzzy50")}
    out = {
        "generated_at": "2026-10-01",
        "source": paths.describe(SRC),
        "note": "仅 10 条逐例样本；全量 29 组的精确匹配均值为 0.2493（见原报告）",
        "n_examples": len(rows),
        "summary": summary,
        "per_example": rows,
    }
    os.makedirs(OUT, exist_ok=True)
    with io.open(os.path.join(OUT, "matching_sensitivity.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# T8a · 匹配口径敏感性\n")
    w("> **为什么做这个**：对照研究报告的跨模型一致性是 Jaccard 0.53–0.94，")
    w("> 但它们用**语义匹配**（embedding cosine ≥ 0.85）；我们的 24.93% 是**精确匹配**。")
    w("> 这不是同一把尺子，审稿人一定会问。本文量化结论对口径的敏感程度。\n")
    w(f"> 样本：原报告 `examples` 里的 {len(rows)} 条逐例数据。")
    w("> （全量 29 组的精确匹配均值是 0.2493，本文的 `exact` 列应与之同量级。）\n")
    w("## 四种匹配口径\n")
    w("| 口径 | 规则 |")
    w("|---|---|")
    w("| `exact` | 技能名完全相同 |")
    w("| `canon` | 去空白/标点、转小写后相同 |")
    w("| `stem` | 再去掉「能力/技能/经验/意识/思维/素养」等包装词后缀（沟通能力 → 沟通） |")
    w("| `fuzzy60` | 字符 2-gram Dice 相似度 ≥ 0.6 视为同一技能（贪心最大匹配） |")
    w("| `fuzzy50` | 同上，阈值 0.5 |")
    w("")
    w("## 结果\n")
    w("| 口径 | 平均 Jaccard | 中位 Jaccard | 相对 exact |")
    w("|---|---:|---:|---:|")
    base = summary["exact"]["mean"]
    for k in ("exact", "canon", "stem", "fuzzy60", "fuzzy50"):
        m = summary[k]["mean"]
        w(f"| `{k}` | **{m:.4f}** | {summary[k]['median']:.4f} | "
          f"{'—' if k == 'exact' else f'{m - base:+.4f}'} |")
    w("")
    w("## 逐例\n")
    w("| 岗位 | 前/后 | 精确共有 | exact | canon | stem | fuzzy60 | fuzzy50 |")
    w("|---|---|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        w(f"| {r['title']} | {r['n_before']}/{r['n_after']} | {r['shared']} | {r['exact']:.3f} | "
          f"{r['canon']:.3f} | {r['stem']:.3f} | {r['fuzzy60']:.3f} | {r['fuzzy50']:.3f} |")
    w("")
    w("## 怎么读这张表\n")
    gain = summary["fuzzy50"]["mean"] - base
    if gain < 0.10:
        w(f"放宽到最松的口径（fuzzy50），平均 Jaccard 只从 {base:.4f} 升到 "
          f"{summary['fuzzy50']['mean']:.4f}（{gain:+.4f}）。")
        w("**结论稳健**——不稳定性不是「同义词没归一」造成的假象，是真实的抽取分歧。")
        w("这一条要写进论文，主动堵住审稿人的质疑。\n")
    elif gain < 0.25:
        w(f"放宽口径后平均 Jaccard 从 {base:.4f} 升到 {summary['fuzzy50']['mean']:.4f}"
          f"（{gain:+.4f}）。**部分分歧确实来自表层差异**，")
        w("论文必须同时报告两种口径，并说明主结论基于哪一种。\n")
    else:
        w(f"⚠️ 放宽口径后平均 Jaccard 从 {base:.4f} 跳到 {summary['fuzzy50']['mean']:.4f}"
          f"（{gain:+.4f}）。**相当大一部分「不稳定」只是同义词未归一**，")
        w("按精确匹配报告会被认为夸大。论文必须以语义匹配口径为主结论。\n")
    w("> **下一步（T8 扩样时一并做）**：用句向量做语义匹配（cosine ≥ 0.85），")
    w("> 与上面的字符级近似对照，给出最终的双口径结果。")

    with io.open(os.path.join(OUT, "matching_sensitivity.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("样本:", len(rows))
    for k in ("exact", "canon", "stem", "fuzzy60", "fuzzy50"):
        print("  %-9s mean=%.4f  median=%.4f" % (k, summary[k]["mean"], summary[k]["median"]))
    print()
    print("已写出:", os.path.join(OUT, "matching_sensitivity.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

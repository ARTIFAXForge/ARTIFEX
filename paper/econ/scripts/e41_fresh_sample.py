# -*- coding: utf-8 -*-
"""E41a · 经验年限提取 v1（e04）和 v2（eexp2.py）在一批新的随机样本上的盲评（不涉及工资）。

样本：分析样本里去掉开发集（e04 的抽检清单，种子 20261009）那 100 条以后，随机抽 100 条（种子 20261113）。
v2 的规则在抽这批样本之前冻结并登记。
盲评：AI 只读原文，不看 v1、v2 的提取值，逐条写下判断（data/e41_fresh_judgments.json，只在本地）；
     读的是原文里含「年」字或「经验、经历、应届、在校、不限、毕业、新手、小白、实习」的全部分句
     （经验年限的要求一定含「年」，「不要求经验」的写法一定含这些字之一；其余分句与年限无关）。
判断口径（与 e04、E40 相同，补了几处 E40 时没写明的）：
  1. 原文要求的最少工作经验年限。有几处要求时取最大（「5 年以上行业经验，其中 3 年以上管理经验」记 5）；区间取下限（「1–3 年」记 1，「半年到一年」记 0.5）；
  2. 加分项不算要求：写了「优先、为佳、更佳、者佳、加分、最好」的；
  3. 没写年限、但写了应届生或在校生可以（含「应届生优先」）、经验不限、无经验可、有无经验均可的，记 0；「X 年以内 / 以下」记 0；
  4. 公司介绍、福利里的年数（「公司成立 10 年」「一年顶三年」）不是要求；
  5. 原文被截断、或要求本身有歧义的，记「无法判断」，不计入；其余记「未写明」。
比较的是分档（0、1–2、3–4、5 年及以上、未写明；「半年」归 1–2 年）：
  准确率 = 分档与判断一致的比例；召回率 = 判断有年限（含 0）的条目里提取到的比例；
  提取到的准确率 = 提取到的条目里分档正确的比例。开发集上的同样指标一并列出（v2 是在开发集上改出来的，只作参照）。
用法：python e41_fresh_sample.py texts [起始序号] [条数]   → 写 data/e41_fresh_texts.md（不入库），并打印其中一段
      python e41_fresh_sample.py eval                     → 写 outputs/e41_extraction_eval.{md,json}（只有条数）
"""
from __future__ import annotations

import io
import json
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eexp2  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

SEED, N_FRESH = 20261113, 100
KEY = re.compile(r"年|经验|经历|应届|在校|不限|毕业|新手|小白|实习")
SPLIT = re.compile(r"[。；;！!？?\n]")
JUDGE = os.path.join(epaths.DATA, "e41_fresh_judgments.json")
BUCKETS = ("0", "1-2", "3-4", "5+", "未写")


def fresh_sample(rows: list) -> list:
    dev = {r["record_id"] for r in eexp2.dev_sample(rows)}
    rest = [r for r in rows if r["record_id"] not in dev]
    return random.Random(SEED).sample(rest, N_FRESH)


def clauses(t: str) -> str:
    parts = [p.strip() for p in SPLIT.split(t)]
    out, last = [], -2
    for i, p in enumerate(parts):
        if p and KEY.search(p):
            out.append(("" if i == last + 1 else "… ") + p)
            last = i
    return " ⏐ ".join(out)


def bucket(v) -> str:
    return elib.exp_bucket(eexp2.bucket_value(v))


def metrics(pairs: list) -> dict:
    """pairs: [(提取值, 判断值)]，判断值 None = 未写明。"""
    n = len(pairs)
    ok = sum(bucket(e) == bucket(j) for e, j in pairs)
    stated = [(e, j) for e, j in pairs if j is not None]
    found = [(e, j) for e, j in pairs if e is not None]
    return {"n": n, "bucket_accuracy": round(ok / n, 3) if n else None, "n_correct": ok,
            "n_stated": len(stated), "n_stated_found": sum(e is not None for e, _ in stated),
            "recall": round(sum(e is not None for e, _ in stated) / len(stated), 3) if stated else None,
            "n_found": len(found), "n_found_correct": sum(bucket(e) == bucket(j) for e, j in found),
            "precision": round(sum(bucket(e) == bucket(j) for e, j in found) / len(found), 3) if found else None,
            "confusion": {b: {c: sum(1 for e, j in pairs if bucket(j) == b and bucket(e) == c) for c in BUCKETS} for b in BUCKETS}}


def texts(start: int, count: int) -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    L = [f"### {k}\n{clauses(tx[r['record_id']])}\n" for k, r in enumerate(sample, 1)]
    io.open(os.path.join(epaths.DATA, "e41_fresh_texts.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L[start - 1:start - 1 + count]))
    return 0


def evaluate() -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    res = {"seed": SEED}
    # 新样本（盲评）
    J = json.load(io.open(JUDGE, encoding="utf-8"))
    sample = fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    unv = set(J["unverifiable"])
    p1, p2 = [], []
    for k, r in enumerate(sample, 1):
        if k in unv:
            continue
        j = J["values"][str(k)]
        p1.append((r["exp_years_min"], j))
        p2.append((eexp2.exp_requirement_v2(tx[r["record_id"]]), j))
    disc = {"v1_only": sum(bucket(a) == bucket(j) and bucket(b) != bucket(j) for (a, j), (b, _) in zip(p1, p2)),
            "v2_only": sum(bucket(a) != bucket(j) and bucket(b) == bucket(j) for (a, j), (b, _) in zip(p1, p2))}
    nd = disc["v1_only"] + disc["v2_only"]
    disc["p_exact"] = round(min(1.0, 2 * sum(_binom(nd, i) for i in range(min(disc.values()) + 1)) / 2 ** nd), 6) if nd else None
    res["fresh"] = {"n_drawn": N_FRESH, "n_unverifiable": len(unv), "v1": metrics(p1), "v2": metrics(p2), "discordant": disc}
    # 开发集（v2 在这上面改出来的，只作参照）
    D = json.load(io.open(os.path.join(epaths.DATA, "spotcheck_ai_judgments.json"), encoding="utf-8"))
    dev = eexp2.dev_sample(rows)
    txd = eexp2.raw_texts([r["record_id"] for r in dev])
    q1, q2 = [], []
    for k, r in enumerate(dev, 1):
        if k in D["exp_unverifiable"]:
            continue
        j = D["exp_errors"][str(k)]["ai"] if str(k) in D["exp_errors"] else r["exp_years_min"]
        q1.append((r["exp_years_min"], j))
        q2.append((eexp2.exp_requirement_v2(txd[r["record_id"]]), j))
    res["dev"] = {"v1": metrics(q1), "v2": metrics(q2)}
    # v1「提取到的准确率」：开发集（E40，看着提取值判）对新样本（盲评）。两批样本不同，差别不能全归于是否看得到提取值
    a, b = res["dev"]["v1"], res["fresh"]["v1"]
    res["v1_precision_dev_vs_fresh"] = {"dev": [a["n_found_correct"], a["n_found"]], "fresh": [b["n_found_correct"], b["n_found"]],
                                        "fisher_p": round(_fisher(a["n_found_correct"], a["n_found"] - a["n_found_correct"],
                                                                  b["n_found_correct"], b["n_found"] - b["n_found_correct"]), 4)}
    # 全部分析样本上写明年限的占比
    txa = eexp2.raw_texts([r["record_id"] for r in rows])
    v2all = [eexp2.exp_requirement_v2(txa[r["record_id"]]) for r in rows]
    res["coverage"] = {"n": len(rows), "v1_stated": round(sum(r["exp_years_min"] is not None for r in rows) / len(rows), 4),
                       "v2_stated": round(sum(v is not None for v in v2all) / len(rows), 4)}
    elib.write_json(os.path.join(epaths.OUT, "e41_extraction_eval.json"), res)
    elib.write_text(os.path.join(epaths.OUT, "e41_extraction_eval.md"), to_md(res))
    print(to_md(res))
    return 0


def _binom(n: int, k: int) -> int:
    from math import comb
    return comb(n, k)


def _fisher(a: int, b: int, c: int, d: int) -> float:
    """2×2 表 [[a, b], [c, d]] 的双侧 Fisher 精确检验（概率不超过观测表的都计入）。"""
    n1, n2, k = a + b, c + d, a + c
    p = lambda x: _binom(n1, x) * _binom(n2, k - x) / _binom(n1 + n2, k)  # noqa: E731
    p0 = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - n2), min(n1, k) + 1) if p(x) <= p0 * (1 + 1e-9)))


def _pct(x) -> str:
    return "—" if x is None else f"{100 * x:.0f}%"


def to_md(o: dict) -> str:
    f, d = o["fresh"], o["dev"]
    L = ["# E41a · 经验年限提取的盲评：v1（e04）对 v2（eexp2.py）\n",
         f"> 由 `scripts/e41_fresh_sample.py eval` 生成。新样本：分析样本去掉开发集后随机 {f['n_drawn']} 条（种子 {o['seed']}），"
         f"AI 盲评（不看提取值），{f['n_unverifiable']} 条无法判断、不计入。逐条判断只在本地。人工抽检仍要做。\n",
         "| 样本 | 版本 | 条数 | 分档准确率 | 召回率（写了年限的里提取到） | 提取到的准确率 |", "|---|---|---:|---:|---:|---:|"]
    for name, blk in (("新样本（盲评）", f), ("开发集（v2 在此改出，只作参照）", d)):
        for v in ("v1", "v2"):
            m = blk[v]
            L.append(f"| {name} | {v} | {m['n']} | {_pct(m['bucket_accuracy'])}（{m['n_correct']}） | "
                     f"{_pct(m['recall'])}（{m['n_stated_found']}/{m['n_stated']}） | {_pct(m['precision'])}（{m['n_found_correct']}/{m['n_found']}） |")
    L += ["", f"新样本上只有一个版本对的：只有 v1 对 {f['discordant']['v1_only']} 条，只有 v2 对 {f['discordant']['v2_only']} 条"
          f"（精确符号检验 p = {f['discordant']['p_exact']}）。", ""]
    if "v1_precision_dev_vs_fresh" in o:
        q = o["v1_precision_dev_vs_fresh"]
        L += [f"v1「提取到的准确率」：开发集（E40，看着提取值判）{q['dev'][0]}/{q['dev'][1]}，新样本（盲评）{q['fresh'][0]}/{q['fresh'][1]}，"
              f"Fisher 精确检验 p = {q['fisher_p']}。两批样本不同，这个差别不能全归于是否看得到提取值。", ""]
    L += [f"全部分析样本 {o['coverage']['n']:,} 条里写明年限（含 0）的占比：v1 {_pct(o['coverage']['v1_stated'])}，v2 {_pct(o['coverage']['v2_stated'])}。", "",
          "## 新样本的分档对照（行 = 盲评判断，列 = 提取）\n"]
    for v in ("v1", "v2"):
        L += [f"**{v}**\n", "| 判断 \\ 提取 | " + " | ".join(BUCKETS) + " |", "|---" * (len(BUCKETS) + 1) + "|"]
        for b in BUCKETS:
            L.append(f"| {b} | " + " | ".join(str(f[v]["confusion"][b][c]) for c in BUCKETS) + " |")
        L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "texts"
    if mode == "texts":
        raise SystemExit(texts(int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 0))
    raise SystemExit(evaluate())

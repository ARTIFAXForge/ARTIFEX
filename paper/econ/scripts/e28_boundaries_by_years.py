# -*- coding: utf-8 -*-
"""E28 · 分界线划在哪：原文写明同样年限的招聘，各把尺子判成什么等级（只看读数，不涉及工资）。

验证池里原文写明最低经验年限的招聘，按年限分档（0、1–2、3–4、5 年及以上），看三把尺子各自把它们判成哪一档。
盲标样本里写明年限的招聘，另列人工盲标的判法（条数少，只作参照）。
年限由正则提取，提取质量待人工抽检。不读工资，所以不设 --dry / --final。
用法：python e28_boundaries_by_years.py
"""
from __future__ import annotations

import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e22_t5_blind as e22  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

POOL = ("ds_jul", "glm53_pool", "b4_pool")
T5 = ("human", "ds_jul", "glm53_r1", "glm53_deflevel", "b4_r1")
BUCKETS = ("0", "1-2", "3-4", "5+")
NAMES4 = ("intern", "junior", "intermediate", "senior_plus")
CN = {"intern": "实习", "junior": "初级", "intermediate": "中级", "senior_plus": "高级及以上"}
BCN = {"0": "0 年（应届或不限）", "1-2": "1–2 年", "3-4": "3–4 年", "5+": "5 年及以上"}


def table(rows: list, rulers, lv) -> dict:
    out = {}
    for b in BUCKETS:
        sub = [r for r in rows if elib.exp_bucket(r["exp_years_min"]) == b]
        out[b] = {"n": len(sub), "rulers": {m: {NAMES4[k]: round(sum(1 for r in sub if lv(r, m) == k) / len(sub), 4) if sub else None
                                               for k in range(4)} for m in rulers}}
    return out


def main() -> int:
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and r["exp_years_min"] is not None and all(elib.lv4(r["r"].get(k)) is not None for k in POOL)]
    gold = [r for r in panel if r["in_t5"] and r["exp_years_min"] is not None and all(e22.lv_of(r, m) is not None for m in T5)]
    res = {"pool": {"n": len(pool), "by_years": table(pool, POOL, lambda r, m: elib.lv4(r["r"][m]))},
           "t5": {"n": len(gold), "by_years": table(gold, T5, e22.lv_of)}}
    elib.write_json(os.path.join(epaths.OUT, "e28_boundaries_by_years.json"), res)
    N = epaths.RULER_NAMES
    L = ["# E28 · 分界线划在哪：同样的年限，各把尺子判成什么等级\n",
         "> 由 `scripts/e28_boundaries_by_years.py` 生成。只看读数，不涉及工资。年限由正则提取，待人工抽检。\n",
         f"## 验证池：原文写明年限的 {len(pool):,} 条\n", "| 原文写明的年限 | 条数 | 尺子 | 实习 | 初级 | 中级 | 高级及以上 |", "|---|---:|---|---:|---:|---:|---:|"]
    for b in BUCKETS:
        t = res["pool"]["by_years"][b]
        for i, m in enumerate(POOL):
            L.append(f"| {BCN[b] if i == 0 else ''} | {t['n'] if i == 0 else ''} | {N[m]} | " + " | ".join(f"{100 * t['rulers'][m][k]:.0f}%" for k in NAMES4) + " |")
    L += ["", f"## 盲标样本：原文写明年限的 {len(gold)} 条（条数少，只作参照）\n",
          "| 原文写明的年限 | 条数 | 尺子 | 实习 | 初级 | 中级 | 高级及以上 |", "|---|---:|---|---:|---:|---:|---:|"]
    for b in BUCKETS:
        t = res["t5"]["by_years"][b]
        if not t["n"]:
            continue
        for i, m in enumerate(T5):
            L.append(f"| {BCN[b] if i == 0 else ''} | {t['n'] if i == 0 else ''} | {N[m]} | " + " | ".join(f"{100 * t['rulers'][m][k]:.0f}%" for k in NAMES4) + " |")
    elib.write_text(os.path.join(epaths.OUT, "e28_boundaries_by_years.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

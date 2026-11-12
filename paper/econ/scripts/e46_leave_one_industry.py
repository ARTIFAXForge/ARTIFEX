# -*- coding: utf-8 -*-
"""E46 · 稳健性（看过 E21–E45 之后追加，计划改动 9）：逐个去掉一个行业，A1、A2 的配对差还在不在。

验证池、M1（等级 + 城市、行业固定效应）与 E21 完全相同，只是每次去掉一个行业（共 15 个）重算
「高级及以上」「中级」的 GLM-5.3 − DeepSeek 配对差（标准误同 E21）。
读法（跑之前写下）：
  - 15 次里「高级及以上」的差值都为负、95% 区间都不含 0，记为「A1 不被单个行业驱动」；「中级」同样记 A2。
  - 报告差值的最小值和最大值，以及去掉哪个行业时差值离全样本最远。
用法：python e46_leave_one_industry.py --dry | --final
"""
from __future__ import annotations

import argparse
import collections
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e46_leave_one_industry"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    cnt = collections.Counter(r["industry"] for r in pool)
    y, lvs, _, fes = e21.prep(pool, a.dry)
    full = e21.block(y, lvs, fes)["diff_vs_ds_jul"]["glm53_pool"]
    res = {"tag": TAG, "dry": a.dry, "n": len(pool), "full": {c: full[c] for c in ("intermediate", "senior_plus")}, "drop": {}}
    for ind in sorted(cnt):
        sub = [r for r in pool if r["industry"] != ind]
        ys, lv_, _, fs = e21.prep(sub, a.dry)
        d = e21.block(ys, lv_, fs)["diff_vs_ds_jul"]["glm53_pool"]
        res["drop"][ind] = {"n_dropped": cnt[ind], "n": len(sub), **{c: d[c] for c in ("intermediate", "senior_plus")}}
    for c, key in (("senior_plus", "A1"), ("intermediate", "A2")):
        ds = [v[c] for v in res["drop"].values()]
        far = max(res["drop"].items(), key=lambda kv: abs(kv[1][c]["d"] - full[c]["d"]))
        res[key] = {"all_negative_and_significant": all(t["d"] < 0 and t["hi"] < 0 for t in ds),
                    "min": min(t["d"] for t in ds), "max": max(t["d"] for t in ds), "farthest_drop": far[0], "farthest_d": far[1][c]["d"]}
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    f = lambda t: f"{t['d']:+.3f} [{t['lo']:+.3f}, {t['hi']:+.3f}]"  # noqa: E731
    yes = lambda b: "成立" if b else "**不成立**"  # noqa: E731
    L = ["# E46 · 逐个去掉一个行业：A1、A2 还在不在\n",
         f"> 由 `scripts/e46_leave_one_industry.py` 生成{'（预演：工资随机打乱，数字没有意义）' if o['dry'] else ''}。验证池 {o['n']:,} 条，M1。"
         "看过 E21–E45 之后追加的稳健性检验（计划改动 9），读法写在脚本开头。\n",
         f"- 全部：「高级及以上」{f(o['full']['senior_plus'])}，「中级」{f(o['full']['intermediate'])}。",
         f"- A1（「高级及以上」）15 次都为负且区间不含 0：{yes(o['A1']['all_negative_and_significant'])}；差值在 {o['A1']['min']:+.3f} 到 {o['A1']['max']:+.3f} 之间，"
         f"离全样本最远的是去掉「{o['A1']['farthest_drop']}」（{o['A1']['farthest_d']:+.3f}）。",
         f"- A2（「中级」）15 次都为负且区间不含 0：{yes(o['A2']['all_negative_and_significant'])}；差值在 {o['A2']['min']:+.3f} 到 {o['A2']['max']:+.3f} 之间，"
         f"离全样本最远的是去掉「{o['A2']['farthest_drop']}」（{o['A2']['farthest_d']:+.3f}）。", "",
         "| 去掉的行业 | 去掉的条数 | 「高级及以上」的差 | 「中级」的差 |", "|---|---:|---|---|"]
    for ind, v in o["drop"].items():
        L.append(f"| {ind} | {v['n_dropped']:,} | {f(v['senior_plus'])} | {f(v['intermediate'])} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())

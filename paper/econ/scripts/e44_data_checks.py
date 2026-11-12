# -*- coding: utf-8 -*-
"""E44 · 两项数据核对（不涉及工资；描述性），给稿子第 3.2、5.1 节的两句话留出处。

1. 蒸馏 4B 的训练集与验证池、盲标样本有没有重叠：用 e04 的 `in_4b_train`（招聘内容的哈希与 4B 切分文件的训练集逐条比对）。
2. 验证池里有没有原文重复的广告：去掉全部空白后比较原文。
用法：python e44_data_checks.py   → 写 outputs/e44_data_checks.{md,json}
"""
from __future__ import annotations

import collections
import hashlib
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import eexp2  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402


def main() -> int:
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool_all = [r for r in panel if r["in_pool"]]
    pool = [r for r in pool_all if all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    t5 = [r for r in panel if r["in_t5"]]
    tx = eexp2.raw_texts([r["record_id"] for r in pool])
    h = collections.Counter(hashlib.sha1(re.sub(r"\s+", "", tx[r["record_id"]]).encode("utf-8")).hexdigest() for r in pool)
    dup = [c for c in h.values() if c > 1]
    res = {"panel_n": len(panel), "panel_in_4b_train": sum(r["in_4b_train"] for r in panel),
           "pool_n": len(pool_all), "pool_in_4b_train": sum(r["in_4b_train"] for r in pool_all),
           "t5_with_wage_n": len(t5), "t5_in_4b_train": sum(r["in_4b_train"] for r in t5),
           "pool_analysis_n": len(pool), "pool_distinct_texts": len(h), "pool_postings_in_duplicate_groups": sum(dup)}
    elib.write_json(os.path.join(epaths.OUT, "e44_data_checks.json"), res)
    L = ["# E44 · 两项数据核对\n", "> 由 `scripts/e44_data_checks.py` 生成。不涉及工资。\n",
         "| 核对 | 结果 |", "|---|---|",
         f"| 验证池里在蒸馏 4B 训练集中的 | {res['pool_in_4b_train']} / {res['pool_n']:,} |",
         f"| 盲标样本（带工资的）里在蒸馏 4B 训练集中的 | {res['t5_in_4b_train']} / {res['t5_with_wage_n']} |",
         f"| 参照：全部分析样本里在蒸馏 4B 训练集中的 | {res['panel_in_4b_train']:,} / {res['panel_n']:,} |",
         f"| 验证池（三把尺子都有读数的）原文去掉空白后两两不同的 | {res['pool_distinct_texts']:,} / {res['pool_analysis_n']:,}（重复组里的广告 {res['pool_postings_in_duplicate_groups']} 条） |", ""]
    elib.write_text(os.path.join(epaths.OUT, "e44_data_checks.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

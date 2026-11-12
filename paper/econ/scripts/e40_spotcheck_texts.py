# -*- coding: utf-8 -*-
"""E40 · 给原文要求提取的 AI 预检准备材料：抽检清单里 100 条招聘的完整原文和提取值（只在本地，写到 data/，不入库）。

抽样同 e04（seed 20261009，从分析样本里随机 100 条）。每条列出 e04 提取的学历门槛、最少经验年限，以及完整的 JD 原文。
用法：python e40_spotcheck_texts.py [起始序号] [条数]   → 打印到屏幕；全部也写到 data/spotcheck_fulltext.md
"""
from __future__ import annotations

import io
import json
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402


def main() -> int:
    start = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = random.Random(20261009).sample(rows, 100)          # 与 e04 的抽检清单同一批
    want = {r["record_id"] for r in sample}
    raw_id = {}
    with io.open(epaths.CORPUS, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r["record_id"] in want:
                    raw_id[r["record_id"]] = r.get("raw_job_id")
    items = {i["id"]: i for i in json.load(io.open(epaths.RAW, encoding="utf-8"))["items"]}
    L = []
    for k, r in enumerate(sample, 1):
        t = str(items[raw_id[r["record_id"]]].get("raw_text") or "").replace("\n", " ")
        L.append(f"### {k}  学历={r['edu_req']}  经验={r['exp_years_min']}\n{t}\n")
    io.open(os.path.join(epaths.DATA, "spotcheck_fulltext.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L[start - 1:start - 1 + count]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""E42 · 学历门槛提取（e04，v1）在新样本上的盲评（不涉及工资；描述性）。

E40 报的「学历门槛的提取准确率约 99%」是看着提取值判的；E41 表明这样判会偏高（经验年限：非盲 98%，盲评 83%）。
这里在 E41 的同一批新样本（种子 20261113，去掉开发集后随机 100 条）上盲评学历：
AI 只读原文里含学历相关字（学历、学位、本科、大专、专科、高职、中专、中技、技校、高中、初中、硕士、博士、研究生、学士、
统招、全日制、文化程度、毕业）的全部分句，看不到提取值，逐条写下判断（data/e42_edu_judgments.json，只在本地）。
判断口径（同 e04）：原文要求的最低学历：0 不限，1 初中，2 高中 / 中专 / 中技 / 技校，3 大专 / 专科 / 高职，4 本科 / 学士，
  5 硕士 / 研究生，6 博士；写了「优先、为佳、更佳、者佳、加分、最好」的不算要求；「A 或 B」取较低的；
  「专业不限」不是学历不限；没写记「未写明」；原文被截断或要求有歧义的记「无法判断」，不计入。
比较：准确率 = 与判断完全一致的比例；召回率 = 判断有要求（含不限）的里提取到的比例；提取到的准确率 = 提取到的里正确的比例。
用法：python e42_edu_blind.py texts [起始序号] [条数]   → 写 data/e42_edu_texts.md（不入库），并打印其中一段
      python e42_edu_blind.py eval                     → 写 outputs/e42_edu_blind.{md,json}（只有条数）
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e41_fresh_sample as e41  # noqa: E402
import eexp2  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

KEY = re.compile(r"学历|学位|本科|大专|专科|高职|中专|中技|技校|高中|初中|硕士|博士|研究生|学士|统招|全日制|文化程度|毕业")
JUDGE = os.path.join(epaths.DATA, "e42_edu_judgments.json")
NAMES = {0: "不限", 1: "初中", 2: "高中/中专", 3: "大专", 4: "本科", 5: "硕士", 6: "博士", None: "未写明"}


def clauses(t: str) -> str:
    parts = [p.strip() for p in e41.SPLIT.split(t)]
    out, last = [], -2
    for i, p in enumerate(parts):
        if p and KEY.search(p):
            out.append(("" if i == last + 1 else "… ") + p)
            last = i
    return " ⏐ ".join(out)


def texts(start: int, count: int) -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = e41.fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    L = [f"### {k}\n{clauses(tx[r['record_id']])}\n" for k, r in enumerate(sample, 1)]
    io.open(os.path.join(epaths.DATA, "e42_edu_texts.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L[start - 1:start - 1 + count]))
    return 0


def evaluate() -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = e41.fresh_sample(rows)
    J = json.load(io.open(JUDGE, encoding="utf-8"))
    unv = set(J["unverifiable"])
    pairs = [(r["edu_req"], J["values"][str(k)]) for k, r in enumerate(sample, 1) if k not in unv]
    n = len(pairs)
    stated = [(e, j) for e, j in pairs if j is not None]
    found = [(e, j) for e, j in pairs if e is not None]
    res = {"seed": e41.SEED, "n_drawn": len(sample), "n_unverifiable": len(unv), "n": n,
           "accuracy": round(sum(e == j for e, j in pairs) / n, 3), "n_correct": sum(e == j for e, j in pairs),
           "n_stated": len(stated), "n_stated_found": sum(e is not None for e, _ in stated),
           "recall": round(sum(e is not None for e, _ in stated) / len(stated), 3) if stated else None,
           "n_found": len(found), "n_found_correct": sum(e == j for e, j in found),
           "precision": round(sum(e == j for e, j in found) / len(found), 3) if found else None,
           "errors": sorted(f"{NAMES[j]} → {NAMES[e]}" for e, j in pairs if e != j)}
    elib.write_json(os.path.join(epaths.OUT, "e42_edu_blind.json"), res)
    pct = lambda x: "—" if x is None else f"{100 * x:.0f}%"  # noqa: E731
    L = ["# E42 · 学历门槛提取的盲评（v1，e04）\n",
         f"> 由 `scripts/e42_edu_blind.py eval` 生成。E41 的同一批新样本 {res['n_drawn']} 条（种子 {res['seed']}），AI 盲评（不看提取值），"
         f"{res['n_unverifiable']} 条无法判断、不计入。逐条判断只在本地。人工抽检仍要做。\n",
         "| 条数 | 准确率 | 召回率（写了要求的里提取到） | 提取到的准确率 |", "|---:|---:|---:|---:|",
         f"| {n} | {pct(res['accuracy'])}（{res['n_correct']}） | {pct(res['recall'])}（{res['n_stated_found']}/{res['n_stated']}） | "
         f"{pct(res['precision'])}（{res['n_found_correct']}/{res['n_found']}） |", "",
         "不一致的（判断 → 提取）：" + ("、".join(res["errors"]) if res["errors"] else "无"), ""]
    elib.write_text(os.path.join(epaths.OUT, "e42_edu_blind.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "texts"
    if mode == "texts":
        raise SystemExit(texts(int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 0))
    raise SystemExit(evaluate())

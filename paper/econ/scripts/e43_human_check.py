# -*- coding: utf-8 -*-
"""E43 · 原文要求提取的人工抽检（盲判）：生成待填的表，填完以后算一致率（不涉及工资；描述性）。

样本：E41、E42 的同一批新样本 100 条（种子 20261113，分析样本去掉开发集后随机抽）。
人工读原文全文，不看任何提取值，也不看 AI 的判断；口径同 E41、E42（见 docs/人工抽检说明.md）。
  sheet → 写 data/human_check_sheet.csv（只在本地，不入库）：序号、原文全文、待填的「最少经验年限」「最低学历」「备注」。
          用 Excel 打开（带 BOM 的 UTF-8），填完按原样保存为 CSV。
  eval  → 读填好的表，写 outputs/e43_human_check.{md,json}（只有条数）：
          经验年限：v1（e04）、v2（eexp2.py）、AI 盲评（E41a）各自与人工比，按分档（0、1–2、3–4、5 年及以上、未写明）；
          学历门槛：v1、AI 盲评（E42）各自与人工比，按完全一致。
填写的约定：经验年限填数字（应届、在校、经验不限填 0，「半年」填 0.5），没写就空着，判断不了填「?」；
          学历填 不限 / 初中 / 高中 / 中专 / 大专 / 本科 / 硕士 / 博士 之一，没写就空着，判断不了填「?」。
用法：python e43_human_check.py sheet
      python e43_human_check.py xlsx                → 同一张表的 Excel 版 data/human_check_sheet.xlsx（原文换行、列宽合适）
      python e43_human_check.py eval [填好的表的路径，.csv 或 .xlsx，默认 data/human_check_sheet.csv]
      python e43_human_check.py pair 表1 表2      → 两位标注员之间的一致率（只打印）
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e41_fresh_sample as e41  # noqa: E402
import eexp2  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

SHEET = os.path.join(epaths.DATA, "human_check_sheet.csv")
COLS = ("序号", "原文", "最少经验年限", "最低学历", "备注")
EDU = {"不限": 0, "初中": 1, "高中": 2, "中专": 2, "中技": 2, "技校": 2, "大专": 3, "专科": 3, "高职": 3, "本科": 4, "学士": 4,
       "硕士": 5, "研究生": 5, "博士": 6}


def sheet() -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = e41.fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    if os.path.exists(SHEET):
        raise SystemExit(f"{SHEET} 已经存在：为免覆盖已填的内容，先把它移开再生成")
    with io.open(SHEET, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for k, r in enumerate(sample, 1):
            w.writerow([k, tx[r["record_id"]], "", "", ""])
    print(f"写出 {os.path.relpath(SHEET, epaths.ECON)}：{len(sample)} 条，待填「最少经验年限」「最低学历」两列")
    return 0


SHEET_X = os.path.join(epaths.DATA, "human_check_sheet.xlsx")


def sheet_xlsx() -> int:
    """同一张表的 Excel 版（原文自动换行、列宽合适、冻结表头），更方便人工阅读和填写。"""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = e41.fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    if os.path.exists(SHEET_X):
        raise SystemExit(f"{SHEET_X} 已经存在：为免覆盖已填的内容，先把它移开再生成")
    wb = Workbook()
    ws = wb.active
    ws.title = "人工抽检"
    ws.append(list(COLS))
    for k, r in enumerate(sample, 1):
        t = ILLEGAL_CHARACTERS_RE.sub("", tx[r["record_id"]])
        ws.append([k, (" " + t) if t.startswith("=") else t, "", "", ""])     # 「=」开头会被当成公式
    for col, w in {"A": 6, "B": 110, "C": 14, "D": 12, "E": 30}.items():
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    wb.save(SHEET_X)
    print(f"写出 {os.path.relpath(SHEET_X, epaths.ECON)}：{len(sample)} 条，待填「最少经验年限」「最低学历」两列")
    return 0


def _years(e: str, k: int):
    e = e.strip().replace(" ", "")
    if e == "":
        return None
    if e in ("?", "？"):
        return "?"
    if e == "无":
        raise SystemExit(f"第 {k} 条的「最少经验年限」填了「无」：不要求经验请填 0，原文没写请空着")
    if any(w in e for w in ("不限", "应届", "在校", "实习", "无经验", "无要求", "无需")):
        return 0.0
    e = e.replace("年", "").replace("以上", "").replace("及", "")
    try:
        return float(e)
    except ValueError:
        raise SystemExit(f"第 {k} 条的「最少经验年限」看不懂：{e!r}（填数字、空着或「?」）")


def _edu(d: str, k: int):
    d = d.strip().replace(" ", "")
    if d == "":
        return None
    if d in ("?", "？"):
        return "?"
    for name in sorted(EDU, key=len, reverse=True):
        if name in d:
            return EDU[name]
    raise SystemExit(f"第 {k} 条的「最低学历」看不懂：{d!r}（填 不限 / 初中 / 高中 / 中专 / 大专 / 本科 / 硕士 / 博士、空着或「?」）")


def _read(path: str):
    """返回 {序号: (年限, 学历)}；None = 没写，'?' = 判断不了。容许「3 年」「本科及以上」这类写法。"""
    out = {}
    if path.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        it = load_workbook(path, read_only=True).active.iter_rows(values_only=True)
        idx = {h: i for i, h in enumerate(next(it))}
        for row in it:
            if row[idx["序号"]] is None:
                continue
            k = int(row[idx["序号"]])
            g = lambda name: "" if row[idx[name]] is None else str(row[idx[name]])  # noqa: E731
            out[k] = (_years(g("最少经验年限"), k), _edu(g("最低学历"), k))
        return out
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            k = int(row["序号"])
            out[k] = (_years(row["最少经验年限"], k), _edu(row["最低学历"], k))
    return out


def evaluate(path: str) -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    sample = e41.fresh_sample(rows)
    tx = eexp2.raw_texts([r["record_id"] for r in sample])
    H = _read(path)
    assert sorted(H) == list(range(1, len(sample) + 1)), "表里的序号不全"
    aj = json.load(io.open(e41.JUDGE, encoding="utf-8"))
    ej = json.load(io.open(os.path.join(epaths.DATA, "e42_edu_judgments.json"), encoding="utf-8"))
    exp_rows = [(k, r) for k, r in enumerate(sample, 1) if H[k][0] != "?"]
    res = {"n": len(sample), "exp_unverifiable": sum(1 for k in H if H[k][0] == "?"),
           "edu_unverifiable": sum(1 for k in H if H[k][1] == "?")}
    res["exp"] = {"v1": e41.metrics([(r["exp_years_min"], H[k][0]) for k, r in exp_rows]),
                  "v2": e41.metrics([(eexp2.exp_requirement_v2(tx[r["record_id"]]), H[k][0]) for k, r in exp_rows]),
                  "ai": e41.metrics([(aj["values"][str(k)], H[k][0]) for k, r in exp_rows if k not in aj["unverifiable"]])}
    edu_rows = [(k, r) for k, r in enumerate(sample, 1) if H[k][1] != "?"]
    acc = lambda pairs: {"n": len(pairs), "n_correct": sum(a == b for a, b in pairs),  # noqa: E731
                         "accuracy": round(sum(a == b for a, b in pairs) / len(pairs), 3) if pairs else None}
    res["edu"] = {"v1": acc([(r["edu_req"], H[k][1]) for k, r in edu_rows]),
                  "ai": acc([(ej["values"][str(k)], H[k][1]) for k, r in edu_rows if k not in ej["unverifiable"]])}
    elib.write_json(os.path.join(epaths.OUT, "e43_human_check.json"), res)
    pct = lambda x: "—" if x is None else f"{100 * x:.0f}%"  # noqa: E731
    L = ["# E43 · 原文要求提取的人工抽检（盲判）\n",
         f"> 由 `scripts/e43_human_check.py eval` 生成。E41、E42 的同一批新样本 {res['n']} 条；人工读原文全文，不看提取值和 AI 的判断。"
         f"经验年限判断不了的 {res['exp_unverifiable']} 条、学历判断不了的 {res['edu_unverifiable']} 条不计入。\n",
         "## 经验年限（按分档，以人工为准）\n", "| 与人工比 | 条数 | 分档准确率 | 召回率 | 提取到的准确率 |", "|---|---:|---:|---:|---:|"]
    for v, name in (("v1", "v1（e04，登记的分析所用）"), ("v2", "v2（eexp2.py）"), ("ai", "AI 盲评（E41a）")):
        m = res["exp"][v]
        L.append(f"| {name} | {m['n']} | {pct(m['bucket_accuracy'])} | {pct(m['recall'])} | {pct(m['precision'])} |")
    L += ["", "## 学历门槛（完全一致，以人工为准）\n", "| 与人工比 | 条数 | 准确率 |", "|---|---:|---:|"]
    for v, name in (("v1", "v1（e04）"), ("ai", "AI 盲评（E42）")):
        m = res["edu"][v]
        L.append(f"| {name} | {m['n']} | {pct(m['accuracy'])} |")
    L.append("")
    elib.write_text(os.path.join(epaths.OUT, "e43_human_check.md"), "\n".join(L))
    print("\n".join(L))
    return 0


def pair(path_a: str, path_b: str) -> int:
    """两位标注员之间的一致率（只打印，不写文件）。"""
    A, B = _read(path_a), _read(path_b)
    ks = sorted(set(A) & set(B))
    ex = [(A[k][0], B[k][0]) for k in ks if "?" not in (A[k][0], B[k][0])]
    ed = [(A[k][1], B[k][1]) for k in ks if "?" not in (A[k][1], B[k][1])]
    same_e = sum(e41.bucket(a) == e41.bucket(b) for a, b in ex)
    same_d = sum(a == b for a, b in ed)
    print(f"经验年限：{len(ex)} 条里分档一致 {same_e} 条（{100 * same_e / max(1, len(ex)):.0f}%）")
    print(f"学历门槛：{len(ed)} 条里一致 {same_d} 条（{100 * same_d / max(1, len(ed)):.0f}%）")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "sheet"
    if mode == "sheet":
        raise SystemExit(sheet())
    if mode == "xlsx":
        raise SystemExit(sheet_xlsx())
    if mode == "pair":
        raise SystemExit(pair(sys.argv[2], sys.argv[3]))
    raise SystemExit(evaluate(sys.argv[2] if len(sys.argv) > 2 else SHEET))

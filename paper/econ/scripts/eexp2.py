# -*- coding: utf-8 -*-
"""E41 · 原文最少经验年限的提取 v2。只改经验年限；学历门槛等其余原文要求仍用 e04 的 v1。

v1（e04）在 E40 的 AI 预检里：提取到的年限约 98% 正确，但原文写了年限的约三分之一没提取到。
v2 针对 E40 在开发集（e04 的抽检清单，种子 20261009 的 100 条）里看到的 6 类漏抽：
  1. 「X 年以上」和「经验 / 经历」之间隔了很多字：v1 只允许隔 8 个字，v2 允许 30 个字（不跨逗号、句号、分号、问号、感叹号、换行）；
  2. 区间后面跟了较长的描述：同上，区间后面也可以跟「以上」；
  3. 笔误或省字：「X 年上」「X–Y 经验」（少了「年」）；
  4. 「半年」记 0.5（分档时归入 1–2 年）；
  5. 「不限经验」的其他写法：去掉字间的感叹号和空格再找，加上「有无工作经历均可」「在校学生」等；
     排除「无经验者勿扰」「非应届」这类反面的写法；
  6. 「优先」：v1 只看要求后面 8 个字；v2 看要求所在的整个分句（到前后的逗号、句号、分号、换行为止，
     不含与要求无关的括号），也认「为佳」「更佳」「者佳」「加分」「最好」。
另加：「经历 + X 年」「工龄」、「至少有 X 年」、「X 年（含）以上」、「X+ 年」，以及「X 年以内 / 以下」记 0。
其余口径同 v1：区间取下限；多处要求取最大；只保留 0–20 年；写「应届、经验不限、无经验、在校」而没写年限的记 0；都没写记「未写明」。

规则只看原文，不看工资。开发只用开发集；冻结（登记）之后，在另一批随机 100 条上盲评（e41_fresh_sample.py）。
用法：python eexp2.py dev    → 开发集上 v1、v2 与 E40 判断的对照（只打印条数和不一致的序号）
      python eexp2.py diff   → 全部分析样本上 v1 → v2 的变化（只打印条数）
"""
from __future__ import annotations

import collections
import io
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402

CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}
N = r"(?<!\d)(\d{1,2}|[一两二三四五六七八九十半])"
G = r"[^，,。；;！!？?\n]"                                    # 分句内的一个字
UP = r"\s*(?:[（(]\s*含\s*[）)])?\s*(?:及|或|或者)?\s*(?:以上|上(?![市海班岗下午半]))"
DASH = r"\s*(?:-|—|–|~|～|至|到)\s*"
NOT_BELOW = r"(?!\s*(?:以下|以内|之内|内))"
EXP_V2 = [
    # v1 的四条（数字前不能紧接数字或小数点；认「半」；「X 年以内」不算）
    re.compile(N + DASH + N + r"\s*年[^，。；;\n]{0,6}(?:经验|工作|相关|从业)"),
    re.compile(N + r"\s*年\s*(?:及|或)?\s*以上[^，。；;\n]{0,8}(?:经验|工作|从业)"),
    re.compile(r"(?:经验|工作年限|从业)\s*[:：]?\s*" + N + r"\s*年" + NOT_BELOW),
    re.compile(N + r"\s*年\s*(?:以上)?\s*(?:相关|工作|行业|从业)\s*(?:工作)?\s*经验"),
    # v2 新增
    re.compile(N + r"\s*年" + UP + G + r"{0,30}?(?:经验|经历)"),
    re.compile(N + DASH + N + r"\s*年\s*(?:以上)?" + G + r"{0,30}?(?:经验|经历)"),
    re.compile(N + DASH + N + r"\s*(?:的)?\s*(?:相关|工作|从业)?\s*(?:经验|经历)"),
    re.compile(N + r"\s*年" + NOT_BELOW + r"\s*(?:以上)?" + G + r"{0,12}?(?:经验|经历)"),
    re.compile(N + r"\s*\+\s*年\s*(?:以上)?" + G + r"{0,30}?(?:经验|经历|工作)"),
    re.compile(r"(?:经验|经历|工作年限|从业年限|工龄)\s*(?:要求)?\s*[:：]?\s*(?:在)?\s*" + N + r"\s*年" + NOT_BELOW),
    re.compile(r"(?:至少|最少|不少于|不低于)\s*有\s*" + N + r"\s*年"),
    re.compile(r"(?:至少|最少|不少于|不低于)\s*" + N + r"\s*年" + G + r"{0,30}?(?:经验|经历|从业)"),
]
EXP_BELOW = re.compile(N + r"\s*年\s*(?:以下|以内|之内)\s*" + G + r"{0,12}?(?:经验|经历)")     # 「1 年以内经验」→ 0
PREF = ("优先", "为佳", "更佳", "者佳", "加分", "最好")
PREF_RX = re.compile("|".join(PREF))
NEW_ITEM = re.compile(r"(?:、|或|和|及|并|且|以及|同时)\s*(?:有|具|熟|懂|会|能|掌握|了解|精通|参与|做过|负责|擅长|持|对)")
TERM = "，,。；;！!？?\n"
PAREN = re.compile(r"[（(][^（()）]*[）)]")
UPPER = re.compile(r"(?:\d{1,2}|[一两二三四五六七八九十])\s*(?:-|—|–|~|～|至|到)\s*$")      # 区间的上限（由区间那几条处理）
LIST_BEFORE = "\n \t，,。；;：:、）)"
NONE_POS = re.compile(r"经验不限|不限(?:工作|相关|行业)?(?:经验|经历)|经验不拘|无经验|零经验|无需(?:工作|相关)?经验|不需要(?:工作|相关)?经验|"
                      r"有无(?:相关|工作|行业)*(?:经验|经历)(?:均|都|皆|亦)?可|(?:接受|欢迎)(?:小白|新手|无经验)|"
                      r"应届|在校生|在校学生|在校大学生|在读学生|在读研究生|在读本科")
NONE_NEG = re.compile(r"无(?:工作|相关)?经验(?:者)?(?:勿|免|请勿|不要|谢绝|不予)|非应届|应届(?:毕业)?生?(?:勿|免|请勿|谢绝|不予)|不(?:接受|考虑|招收?)应届")


def _num(s: str) -> float:
    return float(s) if s.isdigit() else float(CN[s])


def _drop_parens(s: str, keep: int) -> str:
    """去掉与要求无关的括号（要求本身在第 keep 个字所在的括号里时，那个括号保留）。"""
    out, k = [], 0
    for m in PAREN.finditer(s):
        if not (m.start() <= keep < m.end()):
            out.append(s[k:m.start()])
            k = m.end()
    out.append(s[k:])
    return "".join(out)


def _preferred(t: str, i: int, j: int) -> bool:
    """要求 t[i:j] 是不是「优先」一类的加分项。只看它所在的分句（到前后的逗号、句号、分号、换行为止，不看无关的括号）：
    分句里要求前面有「优先」，或要求后面有「优先」且中间没有另起一项（「、有」「或具备」之类）。"""
    a = max(t.rfind(c, 0, i) for c in TERM) + 1
    ends = [k for k in (t.find(c, j) for c in TERM) if k >= 0]
    b = min(ends) if ends else len(t)
    pre = _drop_parens(t[a:i], len(t[a:i]))
    post = _drop_parens(t[j:b], -1)
    if PREF_RX.search(pre):
        return True
    m = PREF_RX.search(post)
    if not m:
        return False
    return not NEW_ITEM.search(post[:m.start()])


def _value(t: str, m) -> float | None:
    """匹配到的年数；区间的上限返回 None。「2.5 年」里的「2.」如果是列表序号，取 5；否则当小数 2.5。"""
    s, e = m.span(1)
    if UPPER.search(t[:s]) and m.re.pattern.count("(?<!\\d)") == 1:
        return None
    g = m.group(1)
    if g.isdigit() and s >= 2 and t[s - 1] in ".．" and t[s - 2].isdigit():
        k = s - 2
        while k > 0 and t[k - 1].isdigit():
            k -= 1
        if not (k == 0 or t[k - 1] in LIST_BEFORE):
            return float(t[k:s - 1] + "." + g)
    return _num(g)


def exp_requirement_v2(t: str):
    t = str(t or "")
    vals = []
    for rx in EXP_V2:
        for m in rx.finditer(t):
            if not _preferred(t, m.start(), m.end()):
                v = _value(t, m)
                if v is not None:
                    vals.append(v)
    for m in EXP_BELOW.finditer(t):
        if not _preferred(t, m.start(), m.end()):
            vals.append(0.0)
    vals = [v for v in vals if 0 <= v <= 20]
    if vals:
        v = max(vals)
        return int(v) if v == int(v) else v
    s = NONE_NEG.sub("", re.sub(r"[！!\s]", "", t))
    return 0 if NONE_POS.search(s) else None


def bucket_value(v):
    """分析用的整数年限：「半年」记 1（归入 1–2 年），其余非整数向下取整（「2.5 年」记 2）。"""
    return None if v is None else 0 if v == 0 else max(1, int(v))


# —— 原文 ——
def raw_texts(record_ids) -> dict:
    """record_id → JD 原文（保留换行，同 e04 提取时用的文本）。"""
    want = set(record_ids)
    raw_id = {}
    with io.open(epaths.CORPUS, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r["record_id"] in want:
                    raw_id[r["record_id"]] = r.get("raw_job_id")
    items = {i["id"]: i for i in json.load(io.open(epaths.RAW, encoding="utf-8"))["items"]}
    return {rid: str(items[raw_id[rid]].get("raw_text") or "") for rid in want}


def dev_sample(rows: list) -> list:
    return random.Random(20261009).sample(rows, 100)            # 与 e04 的抽检清单、E40 同一批


def _dev() -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    dev = dev_sample(rows)
    J = json.load(io.open(os.path.join(epaths.DATA, "spotcheck_ai_judgments.json"), encoding="utf-8"))
    tx = raw_texts([r["record_id"] for r in dev])
    c = collections.Counter()
    bad = []
    for k, r in enumerate(dev, 1):
        if k in J["exp_unverifiable"]:
            continue
        truth = J["exp_errors"][str(k)]["ai"] if str(k) in J["exp_errors"] else r["exp_years_min"]
        v1, v2 = r["exp_years_min"], exp_requirement_v2(tx[r["record_id"]])
        c["n"] += 1
        c["v1_ok"] += v1 == truth
        c["v2_ok"] += v2 == truth
        c["v1_bucket_ok"] += elib.exp_bucket(v1) == elib.exp_bucket(bucket_value(truth))
        c["v2_bucket_ok"] += elib.exp_bucket(bucket_value(v2)) == elib.exp_bucket(bucket_value(truth))
        if truth is not None:
            c["stated"] += 1
            c["v1_hit"] += v1 is not None
            c["v2_hit"] += v2 is not None
        if v2 is not None:
            c["v2_found"] += 1
            c["v2_found_ok"] += v2 == truth
        if v2 != truth:
            bad.append((k, v1, v2, truth))
    print(dict(c))
    print("v2 与判断不一致：", bad)
    return 0


def _diff() -> int:
    rows = list(elib.rows(epaths.ANALYSIS_DATASET))
    tx = raw_texts([r["record_id"] for r in rows])
    tr = collections.Counter()
    for r in rows:
        v1, v2 = r["exp_years_min"], bucket_value(exp_requirement_v2(tx[r["record_id"]]))
        tr[(elib.exp_bucket(v1), elib.exp_bucket(v2))] += 1
    n = len(rows)
    s1 = sum(c for (a, _), c in tr.items() if a != "未写")
    s2 = sum(c for (_, b), c in tr.items() if b != "未写")
    print(f"n={n:,}  写明（v1）{s1:,} ({100 * s1 / n:.1f}%)  写明（v2）{s2:,} ({100 * s2 / n:.1f}%)")
    for (a, b), c in sorted(tr.items()):
        print(f"  v1 {a:>3} → v2 {b:>3}: {c:,}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit({"dev": _dev, "diff": _diff}[sys.argv[1] if len(sys.argv) > 1 else "dev"]())

# -*- coding: utf-8 -*-
"""E32 · 附录：技能类别的归类规则（直接读 CS 论文 t40_skill_categories.py 的规则，不手抄）。

输出 draft/appendix_C2_skill_rules.md：
  一、关键词规则（按顺序匹配，先匹配到的类别为准）
  二、个别覆盖（规则分错或分不到的，及理由出现在 t40 的代码注释里）
  三、冻结的 200 个高频技能在各类别里的个数和例子
不涉及工资。用法：python e32_skill_rules_table.py
"""
from __future__ import annotations

import collections
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402

sys.path.insert(0, os.path.join(epaths.PAPER, "scripts"))
import t40_skill_categories as t40  # noqa: E402

CN = dict(elib.DK_CN, domain="行业职能（不在十类里）", other="不是技能")


def main() -> int:
    frozen = json.load(io.open(epaths.CATEGORIES, encoding="utf-8"))["categories"]
    assert all(t40.category(k) == v for k, v in frozen.items()), "冻结的归类与 t40 的规则不一致"
    L = ["# 附录 C2　技能类别的归类规则\n",
         "> 由 `scripts/e32_skill_rules_table.py` 直接读 CS 论文 `scripts/t40_skill_categories.py` 生成。"
         "规则在第二把尺子读验证池之前写定，只看技能名，对每把尺子一视同仁。类别依据 Deming 与 Kahn（2018）的十类，另加语言。\n",
         "## 一、关键词规则（按顺序匹配，先匹配到的为准；技能名已规范化、转小写）\n", "| 顺序 | 类别 | 技能名包含任一关键词即归入 |", "|---:|---|---|"]
    for i, (cat, words) in enumerate(t40.RULES, 1):
        L.append(f"| {i} | {CN[cat]} | " + "、".join(words) + " |")
    L += ["", "都不匹配的归入「行业职能」。", "", "## 二、个别覆盖\n", "| 技能名 | 归入 |", "|---|---|"]
    L += [f"| {k} | {CN[v]} |" for k, v in t40.OVERRIDES.items()]
    cnt = collections.defaultdict(list)
    for k, v in frozen.items():
        cnt[v].append(k)
    L += ["", f"## 三、验证池上最常见的 {len(frozen)} 个技能（在第二把尺子读数据之前，只用基准尺子的读数选定）\n",
          "| 类别 | 个数 | 例子 |", "|---|---:|---|"]
    for cat in sorted(cnt, key=lambda c: -len(cnt[c])):
        L.append(f"| {CN[cat]} | {len(cnt[cat])} | " + "、".join(cnt[cat][:6]) + " |")
    L += ["", "注：回归里的技能类别对每把尺子读出的全部技能名都用同一套规则归类，不限于这 200 个；这 200 个只用来展示规则的覆盖。"]
    out = os.path.join(epaths.ECON, "draft", "appendix_C2_skill_rules.md")
    elib.write_text(out, "\n".join(L))
    print("写出", os.path.relpath(out, epaths.ECON))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

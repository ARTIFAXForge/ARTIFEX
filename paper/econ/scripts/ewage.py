# -*- coding: utf-8 -*-
"""招聘工资的换算：把「1-1.5万/月」「8-10千/月」「15-25万/年」转成月薪下限、上限（元）。"""
from __future__ import annotations

import re

UNIT = {"千": 1_000, "万": 10_000}
SAL = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(千|万)/(月|年)$")


def monthly_wage(s: str):
    """能换算的返回 (下限, 上限)；年薪按 12 个月折算。其余格式返回 None。"""
    m = SAL.match(s.strip())
    if not m:
        return None
    lo, hi = float(m.group(1)) * UNIT[m.group(3)], float(m.group(2)) * UNIT[m.group(3)]
    if m.group(4) == "年":
        lo, hi = lo / 12, hi / 12
    return lo, hi

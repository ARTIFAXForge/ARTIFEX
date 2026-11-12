# -*- coding: utf-8 -*-
"""E29 · 汇总登记的三项检验：Holm 校正、「差得多不多」的判断，以及 B1 要多少盲标才有把握（只读已有结果，不做新的回归）。

B1 的样本量：配对差的标准误按 1/√n 缩小。要在双侧 5% 下以 80% 的把握检出差值 d，需要 |d| / 标准误 ≥ 2.80，
所以 n = n₀ × (2.80 × 标准误₀ / |d|)²，n₀ 和标准误₀ 取这次 B1 的值。
用法：python e29_summary.py
"""
from __future__ import annotations

import io
import json
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402


def load(tag: str) -> dict:
    return json.load(io.open(os.path.join(epaths.OUT, tag + ".json"), encoding="utf-8"))


def pct(b: float) -> float:
    """对数点 → 百分比溢价。"""
    return 100.0 * (math.exp(b) - 1.0)


def main() -> int:
    e21, e22 = load("e21_pool_rulers"), load("e22_t5_blind")
    tests = {"A1": e21["primary"]["A1"], "A2": e21["primary"]["A2"], "B1": e22["primary"]["B1"]}
    adj = elib.holm({k: v["p"] for k, v in tests.items()})
    b1 = tests["B1"]
    n0 = e22["n_gold"]
    need = {str(d): int(math.ceil(n0 * (2.80 * b1["se"] / d) ** 2)) for d in (abs(b1["d"]), 0.10, 0.077)}
    m1 = e21["M1"]["rulers"]
    res = {"tests": {k: {**v, "p_holm": float(f"{adj[k]:.3g}"), "significant_holm": bool(adj[k] < 0.05)} for k, v in tests.items()},
           "b1_required_gold": {"n0": n0, "se0": b1["se"], "for_difference": need},
           "premium_percent": {m: {c: round(pct(m1[m][c]["b"]), 1) for c in ("intermediate", "senior_plus")} for m in m1}}
    elib.write_json(os.path.join(epaths.OUT, "e29_summary.json"), res)
    L = ["# E29 · 登记的三项检验（Holm 校正）\n", "> 由 `scripts/e29_summary.py` 生成，只读已有结果。\n",
         "| 检验 | 内容 | 差 | 95% 区间 | p | Holm 校正后的 p | 占参照系数 | 结论 |", "|---|---|---:|---|---:|---:|---:|---|"]
    lab = {"A1": "验证池：「高级及以上」，GLM-5.3 − DeepSeek", "A2": "验证池：「中级」，GLM-5.3 − DeepSeek",
           "B1": "盲标：「高级及以上」，DeepSeek − 人工"}
    for k, v in res["tests"].items():
        verdict = "显著，且差得多" if v["significant_holm"] and v["material"] else "显著，差得不多" if v["significant_holm"] else "不显著（样本不足以判断）"
        L.append(f"| {k} | {lab[k]} | {elib.fmt(v['d'], sign=True)} | [{elib.fmt(v['lo'], sign=True)}, {elib.fmt(v['hi'], sign=True)}] | {elib.fmt_p(v['p'])} | {elib.fmt_p(v['p_holm'])} | {100 * v['relative']:.0f}% | {verdict} |")
    pp = res["premium_percent"]
    L += ["", "## 换成百分比\n", "| 尺子 | 中级相对初级 | 高级及以上相对初级 |", "|---|---:|---:|"]
    L += [f"| {epaths.RULER_NAMES[m]} | +{v['intermediate']:.1f}% | +{v['senior_plus']:.1f}% |" for m, v in pp.items()]
    L += ["", "## B1 要多少条盲标才有把握\n",
          f"这次 {n0} 条盲标，配对差的标准误是 {b1['se']:.3f}。双侧 5%、80% 把握：\n", "| 真实差值 | 需要的盲标总数 | 还要再标 |", "|---:|---:|---:|"]
    for d, n in need.items():
        L.append(f"| {float(d):.3f} | {n:,} | {max(0, n - n0):,} |")
    elib.write_text(os.path.join(epaths.OUT, "e29_summary.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

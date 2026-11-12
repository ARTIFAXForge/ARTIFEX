# -*- coding: utf-8 -*-
"""E27 · 稳健性（看过结果之后追加）：登记的三项检验，区间改用配对自助法，核对解析的标准误。

按招聘重抽（2,000 次），每次把两个回归都重估，取系数之差；报告自助法的标准误和百分位区间，与 E21、E22 的解析结果并列。
事先约定的读法：自助法的标准误与解析的相差不到 20%，且两种区间对「含不含 0」的判断相同，就说解析的区间可靠。
用法：python e27_bootstrap_check.py --dry | --final
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import e22_t5_blind as e22  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e27_bootstrap_check"
BOOT, SEED = 2000, 20261113


def beta(y, Z, w=None):
    Zw = Z if w is None else Z * w[:, None]
    return np.linalg.pinv(Z.T @ Zw) @ (Zw.T @ y)


def run(y, Za, Zb, w, cols) -> dict:
    """Zb − Za 的系数差：解析的标准误（配对的联合三明治）和自助法。"""
    fa, fb = elib.fit(y, Za, w), elib.fit(y, Zb, w)
    k = Za.shape[1]
    draws = np.array([[(beta(y[i], Zb[i], None if w is None else w[i]) - beta(y[i], Za[i], None if w is None else w[i]))[j] for j, _ in cols]
                      for i in elib.boot(len(y), BOOT, SEED)])
    out = {}
    for c, (j, name) in enumerate(cols):
        d, se = fb[0][j] - fa[0][j], elib.diff_se(fb[2], j, fa[2], j, k)
        lo, hi = elib.pct_ci(draws[:, c])
        bse = float(draws[:, c].std(ddof=1))
        out[name] = {"d": round(float(d), 4), "se_analytic": round(se, 4), "ci_analytic": [round(float(d - 1.96 * se), 4), round(float(d + 1.96 * se), 4)],
                     "se_boot": round(bse, 4), "ci_boot": [round(lo, 4), round(hi, 4)], "se_ratio": round(bse / se, 3),
                     "same_verdict": bool((d - 1.96 * se > 0 or d + 1.96 * se < 0) == (lo > 0 or hi < 0))}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    cols = [(2, "intermediate"), (3, "senior_plus")]
    res = {"tag": TAG, "dry": a.dry, "boot": BOOT, "seed": SEED}

    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lvs, _, fes = e21.prep(pool, a.dry)
    res["pool_glm53_vs_ds_jul"] = run(y, elib.design(lvs["ds_jul"], fes), elib.design(lvs["glm53_pool"], fes), None, cols)

    sampled = [r for r in panel if r["in_t5"]]
    gold = [r for r in sampled if e22.human_lv(r) is not None]
    yg = elib.outcome(np.array([r["y"] for r in gold], float), a.dry)
    fe = e22.fes_of(gold)
    res["t5_ds_jul_vs_human"] = run(yg, elib.design(np.array([e22.lv_of(r, "human") for r in gold]), fe),
                                    elib.design(np.array([e22.lv_of(r, "ds_jul") for r in gold]), fe), e22.weights(gold, sampled), cols)

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    f = elib.fmt
    L = ["# E27 · 稳健性：配对自助法核对解析的区间\n", elib.banner(o["dry"]),
         f"> 由 `scripts/e27_bootstrap_check.py` 生成。看过结果之后追加。按招聘重抽 {o['boot']:,} 次。\n",
         "| 检验 | 差 | 解析：标准误 | 解析：95% 区间 | 自助法：标准误 | 自助法：95% 区间 | 标准误之比 | 判断是否相同 |", "|---|---:|---:|---|---:|---|---:|---|"]
    rows = [("A1 「高级及以上」：GLM-5.3 − DeepSeek", o["pool_glm53_vs_ds_jul"]["senior_plus"]),
            ("A2 「中级」：GLM-5.3 − DeepSeek", o["pool_glm53_vs_ds_jul"]["intermediate"]),
            ("B1 「高级及以上」：DeepSeek − 人工", o["t5_ds_jul_vs_human"]["senior_plus"]),
            ("（次要）盲标样本「中级」：DeepSeek − 人工", o["t5_ds_jul_vs_human"]["intermediate"])]
    for lab, v in rows:
        L.append(f"| {lab} | {f(v['d'], sign=True)} | {f(v['se_analytic'], 4)} | [{f(v['ci_analytic'][0], sign=True)}, {f(v['ci_analytic'][1], sign=True)}] | "
                 f"{f(v['se_boot'], 4)} | [{f(v['ci_boot'][0], sign=True)}, {f(v['ci_boot'][1], sign=True)}] | {f(v['se_ratio'], 2)} | {'相同' if v['same_verdict'] else '不同'} |")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())

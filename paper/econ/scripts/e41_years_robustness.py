# -*- coding: utf-8 -*-
"""E41b · 用改进的经验年限提取（v2，eexp2.py）重算用到年限的分析（稳健性，计划改动 8；看过 E21–E40 之后追加）。

都在验证池上，与原分析同口径，只把 exp_years_min 换成 v2（「半年」记 1，其余非整数向下取整）：
  1. 不靠模型的年限梯度（E21 第六节；稿子第 5.7 节）
  2. 各等级里写明年限的占比和年限均值（E21 第二节）
  3. 原文写明同样年限的招聘，三把尺子判成什么等级（E28；图 4）
  4. 加学历、年限控制的资历溢价（E21 的 M3），按「写明 / 没写年限」分样本的 M1
  5. 资历作控制变量时，学历和年限系数的传导（E39；稿子第 5.5 节、表 6）
不重算的：A1、A2、B1 和等级、技能的分析（不用年限）；E23 的校正只用年限分层来预测人工等级，
  预测得好坏只影响校正后的标准误，不影响校正的有效性。
读法（跑之前写下）。每项并列 v1（已登记的结果）和 v2，都报告；下面五条各给「不变 / 变了」：
  R1  M3 和两个子样本里，「高级及以上」的 GLM-5.3 − DeepSeek 仍为负、区间不含 0（v1 三处都是）；
  R2  E39 里 16 个「受影响」判断与 v1 相同（报告相同的个数；重点是 GLM-5.3 的「3–4 年」、4B 的「5 年及以上」仍受影响，本科、硕士及以上仍不受影响）；
  R3  图 4 的模式：写明 1–2 年的，DeepSeek 判为中级及以上的比例高于 GLM-5.3；写明 3–4 年的，GLM-5.3 判为高级及以上的比例高于 DeepSeek；
  R4  年限梯度：「3–4 年」为正，「5 年及以上」大于「3–4 年」；
  R5  「高级及以上」里写明者的平均年限，DeepSeek 高于 GLM-5.3。
v2 的提取规则在跑之前冻结（与本脚本一起登记）；它的盲评见 E41a（e41_fresh_sample.py）。
用法：python e41_years_robustness.py --dry | --final
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import e28_boundaries_by_years as e28  # noqa: E402
import e39_control_propagation as e39  # noqa: E402
import eexp2  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e41_years_robustness"


def with_v2(pool: list) -> list:
    tx = eexp2.raw_texts([r["record_id"] for r in pool])
    out = []
    for r in pool:
        r2 = dict(r)
        r2["exp_years_min"] = eexp2.bucket_value(eexp2.exp_requirement_v2(tx[r["record_id"]]))
        out.append(r2)
    return out


def propagation(pool: list, dry: bool) -> dict:
    """与 E39 的计算一字不差，只是行由参数传入。"""
    y, lvs, _, fes = e21.prep(pool, dry)
    X = np.column_stack([[1.0 if f(r["edu_req"] if k.startswith("edu") else r["exp_years_min"]) else 0.0 for r in pool] for k, _, f in e39.KEYS])
    FE = [m for m in fes if m.shape[1]]
    res = {"n": len(pool), "shares": {k: round(float(X[:, j].mean()), 4) for j, (k, _, _) in enumerate(e39.KEYS)}}
    Z0 = np.column_stack([np.ones(len(y)), X] + FE)
    b0, s0, _, r20 = elib.fit(y, Z0)
    res["no_level_control"] = {"r2": round(r20, 4), **{k: elib.coef(b0, s0, 1 + j) for j, (k, _, _) in enumerate(e39.KEYS)}}
    fits = {}
    for m in e21.RULERS:
        Z = np.column_stack([np.ones(len(y)), elib.level_matrix(lvs[m]), X] + FE)
        fits[m] = elib.fit(y, Z)
    k_ = Z.shape[1]
    res["rulers"] = {m: {"r2": round(f[3], 4), **{k: elib.coef(f[0], f[1], 4 + j) for j, (k, _, _) in enumerate(e39.KEYS)}} for m, f in fits.items()}
    bb, _, Gb, _ = fits["ds_jul"]
    res["diff"] = {}
    for m in ("glm53_pool", "b4_pool"):
        b, _, G, _ = fits[m]
        out = {}
        for j, (k, _, _) in enumerate(e39.KEYS):
            jj = 4 + j
            d = elib.dstat(b[jj] - bb[jj], elib.diff_se(G, jj, Gb, jj, k_))
            d["relative"] = round(abs(b[jj] - bb[jj]) / abs(bb[jj]), 3) if bb[jj] else None
            d["affected"] = bool(d["relative"] is not None and d["relative"] >= 0.10 and (d["lo"] > 0 or d["hi"] < 0))
            out[k] = d
        res["diff"][m] = out
    return res


def verdicts(v: dict, e39r: dict, e28r: dict, e21r: dict) -> dict:
    """五条读法。v = 本次（v2）的结果；e39r、e28r、e21r = 已登记的 v1 结果，只用来数 R2 的相同个数。"""
    out = {}
    a1 = [v[k]["diff_vs_ds_jul"]["glm53_pool"]["senior_plus"] for k in ("M3", "M1_exp_stated", "M1_exp_not_stated")]
    out["R1"] = all(t["d"] < 0 and t["hi"] < 0 for t in a1)
    same = [v["propagation"]["diff"][m][k]["affected"] == e39r["diff"][m][k]["affected"] for m in ("glm53_pool", "b4_pool") for k, _, _ in e39.KEYS]
    out["R2_same"] = int(sum(same))
    out["R2_key"] = bool(v["propagation"]["diff"]["glm53_pool"]["exp_3_4"]["affected"] and v["propagation"]["diff"]["b4_pool"]["exp_5_plus"]["affected"]
                         and not any(v["propagation"]["diff"][m][k]["affected"] for m in ("glm53_pool", "b4_pool") for k in ("edu_bachelor", "edu_master_plus")))
    by = v["boundaries"]["by_years"]
    up = lambda b, m: by[b]["rulers"][m]["intermediate"] + by[b]["rulers"][m]["senior_plus"]  # noqa: E731
    out["R3"] = bool(up("1-2", "ds_jul") > up("1-2", "glm53_pool") and by["3-4"]["rulers"]["glm53_pool"]["senior_plus"] > by["3-4"]["rulers"]["ds_jul"]["senior_plus"])
    g = v["years_gradient"]
    out["R4"] = bool(g["3-4"]["b"] > 0 and g["5+"]["b"] > g["3-4"]["b"])
    lv = v["level_vs_years"]
    out["R5"] = bool(lv["ds_jul"]["senior_plus"]["years_mean"] > lv["glm53_pool"]["senior_plus"]["years_mean"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    pv2 = with_v2(pool)
    tr = collections.Counter((elib.exp_bucket(r["exp_years_min"]), elib.exp_bucket(s["exp_years_min"])) for r, s in zip(pool, pv2))
    res = {"tag": TAG, "dry": a.dry, "n": len(pool),
           "coverage": {"v1_stated": sum(r["exp_years_min"] is not None for r in pool), "v2_stated": sum(r["exp_years_min"] is not None for r in pv2),
                        "transitions": {f"{x}→{y}": c for (x, y), c in sorted(tr.items())}}}
    res["years_gradient"] = e21.years_gradient(pv2, a.dry)
    res["level_vs_years"] = e21.level_vs_years(pv2)
    st = [r for r in pv2 if r["exp_years_min"] is not None]
    res["boundaries"] = {"n": len(st), "by_years": e28.table(st, e28.POOL, lambda r, m: elib.lv4(r["r"][m]))}
    y3, lv3, _, fes3 = e21.prep(pv2, a.dry, extra=True)
    res["M3"] = e21.block(y3, lv3, fes3)
    for name, sub in (("exp_stated", st), ("exp_not_stated", [r for r in pv2 if r["exp_years_min"] is None])):
        ys, lvs_, _, fs = e21.prep(sub, a.dry)
        res["M1_" + name] = e21.block(ys, lvs_, fs)
    res["propagation"] = propagation(pv2, a.dry)
    load = lambda tag: json.load(io.open(os.path.join(epaths.OUT, tag + ".json"), encoding="utf-8"))  # noqa: E731
    v1 = {"e21": load("e21_pool_rulers"), "e28": load("e28_boundaries_by_years"), "e39": load("e39_control_propagation")}
    res["verdicts"] = verdicts(res, v1["e39"], v1["e28"], v1["e21"])
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res, v1))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def _c(t: dict) -> str:
    return f"{t['b']:+.3f} ({t['se']:.3f})"


def _d(t: dict) -> str:
    return f"{t['d']:+.3f} [{t['lo']:+.3f}, {t['hi']:+.3f}]"


def to_md(o: dict, v1: dict) -> str:
    N = epaths.RULER_NAMES
    e21r, e28r, e39r = v1["e21"], v1["e28"], v1["e39"]
    cv = o["coverage"]
    yes = lambda b: "不变" if b else "**变了**"  # noqa: E731
    vd = o["verdicts"]
    L = ["# E41b · 用改进的经验年限提取（v2）重算用到年限的分析\n",
         f"> 由 `scripts/e41_years_robustness.py` 生成{'（预演：工资随机打乱，数字没有意义）' if o['dry'] else ''}。验证池 {o['n']:,} 条。"
         "看过 E21–E40 之后追加的稳健性检验（计划改动 8）；读法写在脚本开头，跑之前登记。v1 = 已登记的结果（e04 的正则），v2 = eexp2.py。\n",
         f"验证池里写明年限（含 0）的：v1 {cv['v1_stated']:,} 条，v2 {cv['v2_stated']:,} 条。\n",
         "## 读法的结论\n", "| | 读法 | 结论 |", "|---|---|---|",
         f"| R1 | M3 和两个子样本里「高级及以上」的 GLM-5.3 − DeepSeek 仍为负、区间不含 0 | {yes(vd['R1'])} |",
         f"| R2 | E39 的 16 个「受影响」判断与 v1 相同的个数；重点几项 | {vd['R2_same']}/16 相同；重点几项{yes(vd['R2_key'])} |",
         f"| R3 | 图 4 的模式（1–2 年 DeepSeek 往上判得多；3–4 年 GLM-5.3 判高级的多） | {yes(vd['R3'])} |",
         f"| R4 | 年限梯度「3–4 年」为正、「5 年及以上」更大 | {yes(vd['R4'])} |",
         f"| R5 | 「高级及以上」里写明者的平均年限 DeepSeek 高于 GLM-5.3 | {yes(vd['R5'])} |", "",
         "## 1 不靠模型的年限梯度（相对 1–2 年）\n", "| | 条数 | 0 年 | 3–4 年 | 5 年及以上 | R² |", "|---|---:|---:|---:|---:|---:|"]
    for name, g in (("v1", e21r["years_gradient"]), ("v2", o["years_gradient"])):
        L.append(f"| {name} | {g['n']:,} | {_c(g['0'])} | {_c(g['3-4'])} | {_c(g['5+'])} | {g['r2']:.3f} |")
    L += ["", "## 2 「高级及以上」里写明年限的占比、写明者的平均年限\n", "| 尺子 | v1 占比 | v1 均值 | v2 占比 | v2 均值 |", "|---|---:|---:|---:|---:|"]
    for m in e21.RULERS:
        a, b = e21r["level_vs_years"][m]["senior_plus"], o["level_vs_years"][m]["senior_plus"]
        L.append(f"| {N.get(m, m)} | {100 * a['stated_share']:.0f}% | {a['years_mean']:.2f} | {100 * b['stated_share']:.0f}% | {b['years_mean']:.2f} |")
    L += ["", "## 3 原文写明同样年限的招聘，判为中级及以上 / 高级及以上的比例（图 4）\n",
          "| 写明的年限 | 尺子 | v1 条数 | v1 中级及以上 | v1 高级及以上 | v2 条数 | v2 中级及以上 | v2 高级及以上 |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for bk in e28.BUCKETS:
        for m in e28.POOL:
            a, b = e28r["pool"]["by_years"][bk], o["boundaries"]["by_years"][bk]
            ra, rb = a["rulers"][m], b["rulers"][m]
            L.append(f"| {e28.BCN[bk]} | {N.get(m, m)} | {a['n']} | {100 * (ra['intermediate'] + ra['senior_plus']):.0f}% | {100 * ra['senior_plus']:.0f}% | "
                     f"{b['n']} | {100 * (rb['intermediate'] + rb['senior_plus']):.0f}% | {100 * rb['senior_plus']:.0f}% |")
    L += ["", "## 4 「高级及以上」的 GLM-5.3 − DeepSeek（配对差）\n", "| 设定 | v1 条数 | v1 | v2 条数 | v2 |", "|---|---:|---|---:|---|"]
    for k, name in (("M3", "加学历、年限控制（M3）"), ("M1_exp_stated", "只用写明年限的"), ("M1_exp_not_stated", "只用没写年限的")):
        L.append(f"| {name} | {e21r[k]['n']:,} | {_d(e21r[k]['diff_vs_ds_jul']['glm53_pool']['senior_plus'])} | "
                 f"{o[k]['n']:,} | {_d(o[k]['diff_vs_ds_jul']['glm53_pool']['senior_plus'])} |")
    L += ["", "## 5 资历作控制变量时的传导（E39 的口径）\n",
          "| 变量 | 尺子对 | v1 差 | v1 受影响 | v2 差 | v2 受影响 |", "|---|---|---|---|---|---|"]
    names = {k: n for k, n, _ in e39.KEYS}
    for m in ("glm53_pool", "b4_pool"):
        for k, _, _ in e39.KEYS:
            a, b = e39r["diff"][m][k], o["propagation"]["diff"][m][k]
            L.append(f"| {names[k]} | {N.get(m, m)} − DeepSeek | {_d(a)} | {'是' if a['affected'] else '否'} | {_d(b)} | {'是' if b['affected'] else '否'} |")
    L += ["", "「受影响」= 配对差的区间不含 0，且至少占基准（控制 DeepSeek 等级时）系数的 10%。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())

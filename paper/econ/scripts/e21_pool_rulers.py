# -*- coding: utf-8 -*-
"""E21 · 同一批招聘、同一个工资、三把尺子：工资溢价的估计随尺子变多少（验证池里带工资的招聘）。

三把尺子：DeepSeek 7 月存档（ds_jul，基准）、GLM-5.3（glm53_pool，换厂商）、蒸馏 4B（b4_pool，蒸馏的后继）。
每把尺子各做一遍同样的享乐工资回归，比较系数；差值的标准误用配对的联合三明治（见 elib）。

模型：
  M1  log 月薪 = 等级（实习、中级、高级及以上；基准初级）+ 城市固定效应（不足 30 条并类）+ 行业固定效应
  M2  M1 + Deming & Kahn 的 11 个技能类别（是否出现）
  M3  M1 + 原文的学历门槛、经验年限分档（正则提取；未写明单列一类）
登记的检验（分析计划 v2）：A1 = M1 里「高级及以上」系数 GLM-5.3 − DeepSeek；A2 = 「中级」系数 GLM-5.3 − DeepSeek。
其余（蒸馏 4B、技能类别、稳健性、写明年限的梯度、全样本）是次要或描述性的。
用法：python e21_pool_rulers.py --dry   （工资随机打乱，只检查代码）
      python e21_pool_rulers.py --final （正式结果，只跑一次）
"""
from __future__ import annotations

import argparse
import collections
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e21_pool_rulers"
RULERS = ("ds_jul", "glm53_pool", "b4_pool")
REF = "ds_jul"
BOOT, SEED = 2000, 20261112
S_GROUP, T_GROUP = ("social", "character"), ("computer", "software")
EXP_BUCKETS = ("0", "3-4", "5+")                      # 基准：1–2 年


def prep(rows: list, dry: bool, y_key: str = "y", rulers=RULERS, extra: bool = False):
    y = elib.outcome(np.array([r[y_key] for r in rows], float), dry)
    lvs = {m: np.array([elib.lv4(r["r"][m]) for r in rows]) for m in rulers}
    cats = {m: elib.cat_matrix([r["r"][m] for r in rows]) for m in rulers}
    fes = [elib.fe_matrix([r["city"] for r in rows], 30)[0], elib.fe_matrix([r["industry"] for r in rows], 5)[0]]
    if extra:
        fes += [elib.fe_matrix([elib.edu_cat(r["edu_req"]) for r in rows], 5)[0],
                elib.fe_matrix([elib.exp_bucket(r["exp_years_min"]) for r in rows], 5)[0]]
    return y, lvs, cats, fes


def block(y, lvs, fes, cats=None) -> dict:
    """每把尺子一个回归；返回各自的系数，以及相对 DeepSeek 存档的配对差。"""
    fits = {}
    for m in lvs:
        Z = elib.design(lvs[m], fes, None if cats is None else cats[m])
        fits[m] = elib.fit(y, Z) + (Z.shape[1],)
    k = max(f[4] for f in fits.values())
    names = [(j + 1, c) for j, c in enumerate(elib.LV_COLS)]
    if cats is not None:
        names += [(4 + j, c) for j, c in enumerate(elib.DK)]
    res = {"n": int(len(y)), "k": int(k), "rulers": {}, "diff_vs_ds_jul": {}}
    for m, (b, s, G, r2, _) in fits.items():
        res["rulers"][m] = {"r2": round(r2, 4), **{c: elib.coef(b, s, j) for j, c in names}}
    if REF in fits:
        b0, _, G0, _, _ = fits[REF]
        for m, (b, s, G, r2, _) in fits.items():
            if m == REF:
                continue
            d = {c: elib.dstat(b[j] - b0[j], elib.diff_se(G, j, G0, j, k)) for j, c in names}
            W, df, p = elib.wald_diff(b, G, b0, G0, (1, 2, 3), k)
            d["wald_levels"] = {"W": round(W, 2), "df": df, "p": float(f"{p:.3g}")}
            res["diff_vs_ds_jul"][m] = d
    return res


def beta_only(y, Z):
    return np.linalg.pinv(Z.T @ Z) @ (Z.T @ y)


def soft_vs_tech(y, lvs, cats, fes, other: str) -> dict:
    """M2 里「要靠判断的类别」（社交、品格）与「照抄原文的类别」（通用办公软件、专门软件与编程）在两把尺子之间
    系数差的绝对值之比较：S = mean|Δ 社交, 品格| − mean|Δ 办公软件, 专门软件|；配对自助法（按招聘重抽）。"""
    Z0, Z1 = elib.design(lvs[REF], fes, cats[REF]), elib.design(lvs[other], fes, cats[other])
    js = [4 + elib.DK.index(c) for c in S_GROUP]
    jt = [4 + elib.DK.index(c) for c in T_GROUP]

    def stat(yy, A, B):
        d = beta_only(yy, B) - beta_only(yy, A)
        return float(np.mean(np.abs(d[js])) - np.mean(np.abs(d[jt]))), float(np.mean(np.abs(d[js]))), float(np.mean(np.abs(d[jt])))

    point = stat(y, Z0, Z1)
    draws = [stat(y[i], Z0[i], Z1[i])[0] for i in elib.boot(len(y), BOOT, SEED)]
    lo, hi = elib.pct_ci(draws)
    return {"S": round(point[0], 4), "mean_abs_soft": round(point[1], 4), "mean_abs_tech": round(point[2], 4),
            "ci95": [round(lo, 4), round(hi, 4)], "boot": BOOT, "share_boot_positive": round(float(np.mean(np.array(draws) > 0)), 3)}


def years_gradient(rows: list, dry: bool) -> dict:
    """不靠任何模型：原文写明的最低经验年限（正则）对应的工资梯度。基准 1–2 年。"""
    sub = [r for r in rows if r["exp_years_min"] is not None]
    y = elib.outcome(np.array([r["y"] for r in sub], float), dry)
    b_ = [elib.exp_bucket(r["exp_years_min"]) for r in sub]
    X = np.column_stack([[1.0 if v == k else 0.0 for v in b_] for k in EXP_BUCKETS])
    fes = [elib.fe_matrix([r["city"] for r in sub], 30)[0], elib.fe_matrix([r["industry"] for r in sub], 5)[0]]
    Z = np.column_stack([np.ones(len(sub)), X] + [m for m in fes if m.shape[1]])
    b, s, _, r2 = elib.fit(y, Z)
    cnt = collections.Counter(b_)
    return {"n": len(sub), "r2": round(r2, 4), "share": {k: round(cnt[k] / len(sub), 4) for k in ("0", "1-2", "3-4", "5+")},
            **{k: elib.coef(b, s, j + 1) for j, k in enumerate(EXP_BUCKETS)}}


def level_vs_years(rows: list) -> dict:
    """每把尺子的每个等级：原文写明年限的占比、写明者的年限均值和中位数（不涉及工资）。"""
    out = {}
    for m in RULERS:
        out[m] = {}
        for code, name in ((0, "intern"), (1, "junior"), (2, "intermediate"), (3, "senior_plus")):
            g = [r for r in rows if elib.lv4(r["r"][m]) == code]
            yrs = sorted(r["exp_years_min"] for r in g if r["exp_years_min"] is not None)
            out[m][name] = {"n": len(g), "share": round(len(g) / len(rows), 4),
                            "stated_share": round(len(yrs) / len(g), 3) if g else None,
                            "years_mean": round(float(np.mean(yrs)), 2) if yrs else None,
                            "years_median": float(np.median(yrs)) if yrs else None}
    return out


def cell_means(rows: list, y, other: str) -> dict:
    """DeepSeek 等级 × 另一把尺子等级的每个格子：条数和 log 月薪均值（看被改判的招聘在工资上处于什么位置）。"""
    names = ("intern", "junior", "intermediate", "senior_plus")
    a = np.array([elib.lv4(r["r"][REF]) for r in rows])
    b = np.array([elib.lv4(r["r"][other]) for r in rows])
    out = {"by_cell": {}, "by_level": {}}
    for i, ni in enumerate(names):
        for j, nj in enumerate(names):
            m = (a == i) & (b == j)
            if m.sum():
                out["by_cell"][f"{ni}|{nj}"] = {"n": int(m.sum()), "mean_y": round(float(y[m].mean()), 4)}
    for mk, arr in ((REF, a), (other, b)):
        out["by_level"][mk] = {n_: {"n": int((arr == i).sum()), "mean_y": round(float(y[arr == i].mean()), 4) if (arr == i).any() else None}
                               for i, n_ in enumerate(names)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in RULERS)]

    y, lvs, cats, fes = prep(pool, a.dry)
    res = {"tag": TAG, "dry": a.dry, "n": len(pool), "boot": BOOT, "seed": SEED}
    res["M1"] = block(y, lvs, fes)
    res["M2"] = block(y, lvs, fes, cats)
    y3, lv3, _, fes3 = prep(pool, a.dry, extra=True)
    res["M3"] = block(y3, lv3, fes3)
    for key in ("y_lo", "y_hi"):
        yk, lvk, _, fk = prep(pool, a.dry, y_key=key)
        res["M1_" + key] = block(yk, lvk, fk)
    subsets = {"no_pay_number": [r for r in pool if not r["pay_number"]],
               "exp_stated": [r for r in pool if r["exp_years_min"] is not None],
               "exp_not_stated": [r for r in pool if r["exp_years_min"] is None],
               "big3_cities": [r for r in pool if r["city"] in elib.BIG3],
               "no_remote_hire": [r for r in pool if not r["remote_hire"]]}
    for name, sub in subsets.items():
        ys, lvs_, _, fs = prep(sub, a.dry)
        res["M1_" + name] = block(ys, lvs_, fs)

    res["soft_vs_tech"] = {m: soft_vs_tech(y, lvs, cats, fes, m) for m in RULERS if m != REF}
    res["years_gradient"] = years_gradient(pool, a.dry)
    res["level_vs_years"] = level_vs_years(pool)
    res["cell_means"] = {m: cell_means(pool, y, m) for m in RULERS if m != REF}

    # 全样本上的 DeepSeek 存档（常见做法的参照；E2、E3 已经看过同类结果，这里只作描述）
    full = [r for r in panel if elib.lv4(r["r"].get(REF)) is not None]
    yf, lvf, cf, ff = prep(full, a.dry, rulers=(REF,))
    res["full_sample"] = {"M1": block(yf, lvf, ff), "M2": block(yf, lvf, ff, cf)}

    # 登记的两项检验，以及「差得多不多」的判断（差值占 DeepSeek 系数的比例 ≥ 10% 且区间不含 0）
    d = res["M1"]["diff_vs_ds_jul"]["glm53_pool"]
    base = res["M1"]["rulers"][REF]
    res["primary"] = {}
    for name, col in (("A1", "senior_plus"), ("A2", "intermediate")):
        t = d[col]
        rel = abs(t["d"]) / abs(base[col]["b"]) if base[col]["b"] else None
        res["primary"][name] = {**t, "coef": col, "ds_jul_b": base[col]["b"], "relative": round(rel, 3) if rel is not None else None,
                                "material": bool(rel is not None and rel >= 0.10 and (t["lo"] > 0 or t["hi"] < 0))}

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    N, f, fp = epaths.RULER_NAMES, elib.fmt, elib.fmt_p
    L = ["# E21 · 同一批招聘、三把尺子：工资溢价的估计随尺子变多少\n", elib.banner(o["dry"]),
         f"> 由 `scripts/e21_pool_rulers.py` 生成。样本：验证池里带工资、三把尺子都读出等级的 {o['n']:,} 条招聘。",
         "> 被解释变量是 log 月薪（区间上下限的几何平均）。系数是相对「初级」的对数点；括号里是稳健标准误。\n",
         "## 一、等级溢价（M1：等级 + 城市、行业固定效应）\n",
         "| 尺子 | 实习 | 中级 | 高级及以上 | R² |", "|---|---:|---:|---:|---:|"]
    for m in RULERS:
        r = o["M1"]["rulers"][m]
        L.append(f"| {N[m]} | " + " | ".join(f"{f(r[c]['b'], sign=True)} ({f(r[c]['se'])})" for c in elib.LV_COLS) + f" | {f(r['r2'])} |")
    L += ["", "**相对 DeepSeek 存档的差（同一批招聘，配对）**\n", "| 尺子 | 系数 | 差 | 95% 区间 | p | 三个等级系数联合检验的 p |", "|---|---|---:|---|---:|---:|"]
    for m in RULERS[1:]:
        d = o["M1"]["diff_vs_ds_jul"][m]
        for c in elib.LV_COLS:
            L.append(f"| {N[m]} | {elib.LV_CN[c]} | {f(d[c]['d'], sign=True)} | [{f(d[c]['lo'], sign=True)}, {f(d[c]['hi'], sign=True)}] | {fp(d[c]['p'])} | {fp(d['wald_levels']['p']) if c == 'intern' else ''} |")
    L += ["", "**登记的检验**\n", "| 检验 | 内容 | 差 | 95% 区间 | p（未校正） | 占 DeepSeek 系数 | 算不算差得多 |", "|---|---|---:|---|---:|---:|---|"]
    for k, t in o["primary"].items():
        L.append(f"| {k} | 「{elib.LV_CN[t['coef']]}」系数：GLM-5.3 − DeepSeek | {f(t['d'], sign=True)} | [{f(t['lo'], sign=True)}, {f(t['hi'], sign=True)}] | {fp(t['p'])} | {100 * t['relative']:.0f}% | {'是' if t['material'] else '否'} |")
    L += ["", "## 二、各等级的占比、原文写明的年限（不涉及工资）\n",
          "| 尺子 | 等级 | 占比 | 原文写明年限的占比 | 写明者的年限均值 | 中位数 |", "|---|---|---:|---:|---:|---:|"]
    for m in RULERS:
        for c in ("intern", "junior", "intermediate", "senior_plus"):
            v = o["level_vs_years"][m][c]
            ss = "—" if v["stated_share"] is None else f"{100 * v['stated_share']:.0f}%"
            L.append(f"| {N[m]} | {elib.LV_CN.get(c, '初级')} | {100 * v['share']:.1f}% | {ss} | {f(v['years_mean'], 2)} | {f(v['years_median'], 1)} |")
    L += ["", "## 三、被改判的招聘在工资上处于什么位置（DeepSeek 等级 × GLM-5.3 等级；每格：条数，log 月薪均值）\n"]
    names = ("intern", "junior", "intermediate", "senior_plus")
    cn = {"intern": "实习", "junior": "初级", "intermediate": "中级", "senior_plus": "高级及以上"}
    for m in RULERS[1:]:
        L += [f"**DeepSeek（行）× {N[m]}（列）**\n", "| | " + " | ".join(cn[x] for x in names) + " |", "|---|" + "---:|" * 4]
        for i in names:
            cells = []
            for j in names:
                v = o["cell_means"][m]["by_cell"].get(f"{i}|{j}")
                cells.append("—" if not v else f"{v['n']}，{v['mean_y']:.3f}")
            L.append(f"| {cn[i]} | " + " | ".join(cells) + " |")
        L.append("")
    L += ["## 四、技能溢价（M2：M1 + 11 个技能类别）\n",
          "| 类别 | " + " | ".join(N[m] for m in RULERS) + " | GLM-5.3 − DeepSeek | p | 4B − DeepSeek | p |", "|---|" + "---:|" * 7]
    for c in elib.DK:
        cells = [f"{f(o['M2']['rulers'][m][c]['b'], sign=True)} ({f(o['M2']['rulers'][m][c]['se'])})" for m in RULERS]
        dg, db = o["M2"]["diff_vs_ds_jul"]["glm53_pool"][c], o["M2"]["diff_vs_ds_jul"]["b4_pool"][c]
        star = "**" if c in elib.FOCAL else ""
        L.append(f"| {star}{elib.DK_CN[c]}{star} | " + " | ".join(cells) + f" | {f(dg['d'], sign=True)} | {fp(dg['p'])} | {f(db['d'], sign=True)} | {fp(db['p'])} |")
    L += ["", "M2 里的等级系数：" + "；".join(
        f"{N[m]} 中级 {f(o['M2']['rulers'][m]['intermediate']['b'], sign=True)}、高级及以上 {f(o['M2']['rulers'][m]['senior_plus']['b'], sign=True)}" for m in RULERS), ""]
    L += ["**要靠判断的类别（社交、品格）与照抄原文的类别（办公软件、专门软件）相比，两把尺子之间的系数差哪边大**\n",
          "| 对比 | 判断类 mean\\|Δ\\| | 照抄类 mean\\|Δ\\| | 差 S | 95% 区间（自助法） |", "|---|---:|---:|---:|---|"]
    for m, v in o["soft_vs_tech"].items():
        L.append(f"| {N[m]} 对 DeepSeek | {f(v['mean_abs_soft'])} | {f(v['mean_abs_tech'])} | {f(v['S'], sign=True)} | [{f(v['ci95'][0], sign=True)}, {f(v['ci95'][1], sign=True)}] |")
    L += ["", "## 五、稳健性：「高级及以上」和「中级」系数，GLM-5.3 − DeepSeek\n",
          "| 设定 | 条数 | DeepSeek 高级及以上 | 差 | 95% 区间 | DeepSeek 中级 | 差 | 95% 区间 |", "|---|---:|---:|---:|---|---:|---:|---|"]
    labels = {"M1": "主设定（M1）", "M3": "加学历、经验年限控制（M3）", "M1_y_lo": "工资用下限", "M1_y_hi": "工资用上限",
              "M1_no_pay_number": "去掉正文写了薪酬数字的", "M1_exp_stated": "原文写明年限的", "M1_exp_not_stated": "原文没写年限的",
              "M1_big3_cities": "只用广州、深圳、上海", "M1_no_remote_hire": "去掉「异地招聘」", "M2": "加技能类别（M2）"}
    for key, lab in labels.items():
        b, d = o[key]["rulers"][REF], o[key]["diff_vs_ds_jul"]["glm53_pool"]
        L.append(f"| {lab} | {o[key]['n']:,} | {f(b['senior_plus']['b'], sign=True)} | {f(d['senior_plus']['d'], sign=True)} | [{f(d['senior_plus']['lo'], sign=True)}, {f(d['senior_plus']['hi'], sign=True)}] | "
                 f"{f(b['intermediate']['b'], sign=True)} | {f(d['intermediate']['d'], sign=True)} | [{f(d['intermediate']['lo'], sign=True)}, {f(d['intermediate']['hi'], sign=True)}] |")
    g = o["years_gradient"]
    L += ["", "## 六、不靠模型的参照：原文写明的经验年限\n",
          f"原文写明最低经验年限的 {g['n']:,} 条里（0 年 {100 * g['share']['0']:.0f}%，1–2 年 {100 * g['share']['1-2']:.0f}%，3–4 年 {100 * g['share']['3-4']:.0f}%，5 年及以上 {100 * g['share']['5+']:.0f}%），相对 1–2 年：\n",
          "| 0 年（应届或不限） | 3–4 年 | 5 年及以上 | R² |", "|---:|---:|---:|---:|",
          f"| {f(g['0']['b'], sign=True)} ({f(g['0']['se'])}) | {f(g['3-4']['b'], sign=True)} ({f(g['3-4']['se'])}) | {f(g['5+']['b'], sign=True)} ({f(g['5+']['se'])}) | {f(g['r2'])} |",
          "", "年限是用正则从原文提取的，提取质量还要人工抽检（100 条清单在旧文件夹的 `outputs/extraction_spotcheck.md`）。", "",
          "## 七、全样本上的 DeepSeek 存档（常见做法的参照）\n"]
    fs = o["full_sample"]
    L += [f"全部 {fs['M1']['n']:,} 条带工资的招聘：M1 中级 {f(fs['M1']['rulers'][REF]['intermediate']['b'], sign=True)}、高级及以上 {f(fs['M1']['rulers'][REF]['senior_plus']['b'], sign=True)}（R² {f(fs['M1']['rulers'][REF]['r2'])}）；"
          f"M2 里 " + "、".join(f"{elib.DK_CN[c]} {f(fs['M2']['rulers'][REF][c]['b'], sign=True)}" for c in elib.FOCAL) + "。"]
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())

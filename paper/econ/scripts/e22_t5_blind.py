# -*- coding: utf-8 -*-
"""E22 · 对照盲标：同一批招聘上，用人工盲标的等级和用各把尺子的等级，估出的工资溢价差多少（T5 盲标集里带工资的招聘）。

人工等级取第一位标注员（口径同 CS 论文 t17）；选「证据不足」的当作无应答，在行业层内按应答率调整权重。
回归按 T5 的抽样设计加权（权重 = 1 / 入样概率；T5 是在行业层内按比例抽的，各层权重相近），另报告不加权的结果。
模型：log 月薪 = 等级（实习、中级、高级及以上；基准初级）+ 行业固定效应（不足 5 条并类）+ 城市组（广州、深圳、上海、其他）。
登记的检验（分析计划 v2）：B1 = 「高级及以上」系数：DeepSeek 7 月存档 − 人工盲标。
其余（十把尺子的对照、同模型重跑、补等级定义）是次要或描述性的。
用法：python e22_t5_blind.py --dry | --final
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

TAG = "e22_t5_blind"
RULERS = ("ds_jul", "ds_nov", "ds_nov_nothink", "glm47_r1", "glm53_r1", "glm53_r2", "glm53_newpipe",
          "glm53_deflevel", "glm47_deflevel", "b4_r1")
BOOT, SEED, MIN_CELL = 2000, 20261112, 3
NAMES4 = ("intern", "junior", "intermediate", "senior_plus")


def human_lv(r):
    h = r.get("human") or []
    return elib.lv4(h[0]) if h else None


def lv_of(r, m):
    return human_lv(r) if m == "human" else elib.lv4(r["r"].get(m))


def weights(rows: list, sampled: list) -> np.ndarray:
    """1 / (入样概率 × 行业层内的应答率)，归一到均值 1。sampled = T5 里带工资的全部招聘（含选「证据不足」的）。"""
    tot = collections.Counter(r["industry"] for r in sampled)
    ok = collections.Counter(r["industry"] for r in sampled if human_lv(r) is not None)
    w = np.array([1.0 / (r["pi_t5"] * ok[r["industry"]] / tot[r["industry"]]) for r in rows])
    return w / w.mean()


def fes_of(rows: list):
    return [elib.fe_matrix([r["industry"] for r in rows], 5)[0], elib.fe_matrix([elib.city_group(r["city"]) for r in rows], 5)[0]]


def kappa(xs, ys):
    n = len(xs)
    po = sum(1 for a, b in zip(xs, ys) if a == b) / n
    pe = sum((xs.count(c) / n) * (ys.count(c) / n) for c in range(4))
    return round(po, 3), round((po - pe) / (1 - pe), 3) if pe < 1 else None


def block(rows: list, y, w, rulers) -> dict:
    """rows 上每把尺子（含人工）各一个回归；返回系数、相对人工的配对差。某个等级不足 MIN_CELL 条的系数不报告。"""
    fes = fes_of(rows)
    fits, cnt = {}, {}
    for m in ("human",) + tuple(rulers):
        lv = np.array([lv_of(r, m) for r in rows])
        Z = elib.design(lv, fes)
        fits[m] = elib.fit(y, Z, w) + (Z.shape[1],)
        cnt[m] = [int((lv == i).sum()) for i in range(4)]
    k = max(f[4] for f in fits.values())
    res = {"n": len(rows), "k": int(k), "rulers": {}, "diff_vs_human": {}}
    b0, _, G0, _, _ = fits["human"]
    for m, (b, s, G, r2, _) in fits.items():
        ok = {c: cnt[m][i] >= MIN_CELL for i, c in ((0, "intern"), (2, "intermediate"), (3, "senior_plus"))}
        res["rulers"][m] = {"r2": round(r2, 4), "counts": dict(zip(NAMES4, cnt[m])),
                            **{c: (elib.coef(b, s, j) if ok[c] else None) for j, c in enumerate(elib.LV_COLS, 1)}}
        if m != "human":
            okh = {c: cnt["human"][i] >= MIN_CELL for i, c in ((0, "intern"), (2, "intermediate"), (3, "senior_plus"))}
            res["diff_vs_human"][m] = {c: (elib.dstat(b[j] - b0[j], elib.diff_se(G, j, G0, j, k)) if ok[c] and okh[c] else None)
                                       for j, c in enumerate(elib.LV_COLS, 1)}
            xs, ys = [lv_of(r, "human") for r in rows], [lv_of(r, m) for r in rows]
            res["diff_vs_human"][m]["agreement"], res["diff_vs_human"][m]["kappa"] = kappa(xs, ys)
    return res, fits


def pair_diff(rows: list, y, w, a: str, b: str) -> dict:
    """两把尺子之间的配对差（b − a），例如同一个模型跑两次。"""
    fes = fes_of(rows)
    fa = elib.fit(y, elib.design(np.array([lv_of(r, a) for r in rows]), fes), w)
    fb = elib.fit(y, elib.design(np.array([lv_of(r, b) for r in rows]), fes), w)
    k = fa[0].shape[0]
    return {c: elib.dstat(fb[0][j] - fa[0][j], elib.diff_se(fb[2], j, fa[2], j, k)) for j, c in enumerate(elib.LV_COLS, 1)}


def definition_effect(rows: list, y, w, plain: str, defined: str) -> dict:
    """补上等级定义以后，尺子的系数离人工的系数是不是更近：G = |Δ(不补)| − |Δ(补)|，大于 0 表示更近。自助法按招聘重抽。"""
    fes = fes_of(rows)
    Z = {m: elib.design(np.array([lv_of(r, m) for r in rows]), fes) for m in ("human", plain, defined)}

    def beta(i, m):
        Zi, wi = Z[m][i], w[i]
        Zw = Zi * wi[:, None]
        return np.linalg.pinv(Zi.T @ Zw) @ (Zw.T @ y[i])

    def stat(i):
        bh, bp, bd = beta(i, "human"), beta(i, plain), beta(i, defined)
        return [abs(bp[j] - bh[j]) - abs(bd[j] - bh[j]) for j in (2, 3)]

    point = stat(np.arange(len(rows)))
    draws = np.array([stat(i) for i in elib.boot(len(rows), BOOT, SEED)])
    out = {}
    for col, name in ((0, "intermediate"), (1, "senior_plus")):
        lo, hi = elib.pct_ci(draws[:, col])
        out[name] = {"G": round(float(point[col]), 4), "ci95": [round(lo, 4), round(hi, 4)],
                     "share_boot_positive": round(float(np.mean(draws[:, col] > 0)), 3)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    sampled = [r for r in panel if r["in_t5"]]
    gold = [r for r in sampled if human_lv(r) is not None]
    y_all = dict(zip([r["record_id"] for r in gold], elib.outcome(np.array([r["y"] for r in gold], float), a.dry)))

    def yw(rows):
        return np.array([y_all[r["record_id"]] for r in rows]), weights(rows, sampled)

    res = {"tag": TAG, "dry": a.dry, "n_sampled_with_wage": len(sampled), "n_gold": len(gold), "boot": BOOT, "seed": SEED}

    # B1：DeepSeek 7 月存档 对 人工盲标（全部有效的招聘）
    y, w = yw(gold)
    b1, _ = block(gold, y, w, ("ds_jul",))
    b1u, _ = block(gold, y, np.ones(len(gold)), ("ds_jul",))
    res["B1_weighted"], res["B1_unweighted"] = b1, b1u
    t = b1["diff_vs_human"]["ds_jul"]["senior_plus"]
    hb = b1["rulers"]["human"]["senior_plus"]["b"]
    rel = abs(t["d"]) / abs(hb) if hb else None
    res["primary"] = {"B1": {**t, "coef": "senior_plus", "human_b": hb, "relative": round(rel, 3) if rel is not None else None,
                             "material": bool(rel is not None and rel >= 0.10 and (t["lo"] > 0 or t["hi"] < 0))}}

    # 十把尺子：只用每把尺子都读出等级的招聘
    common = [r for r in gold if all(lv_of(r, m) is not None for m in RULERS)]
    y, w = yw(common)
    res["multiverse"], _ = block(common, y, w, RULERS)
    res["rerun_baseline"] = pair_diff(common, y, w, "glm53_r1", "glm53_r2")
    res["definition_effect"] = {"glm53": definition_effect(common, y, w, "glm53_r1", "glm53_deflevel"),
                                "glm47": definition_effect(common, y, w, "glm47_r1", "glm47_deflevel")}

    # 机制：人工等级 × DeepSeek 等级的每个格子（条数、log 月薪均值）
    y, _ = yw(gold)
    hl, dl = np.array([lv_of(r, "human") for r in gold]), np.array([lv_of(r, "ds_jul") for r in gold])
    res["cell_means"] = {f"{NAMES4[i]}|{NAMES4[j]}": {"n": int(((hl == i) & (dl == j)).sum()), "mean_y": round(float(y[(hl == i) & (dl == j)].mean()), 4)}
                         for i in range(4) for j in range(4) if ((hl == i) & (dl == j)).any()}
    res["level_means"] = {m: {NAMES4[i]: {"n": int((arr == i).sum()), "mean_y": round(float(y[arr == i].mean()), 4) if (arr == i).any() else None}
                              for i in range(4)} for m, arr in (("human", hl), ("ds_jul", dl))}

    # 两位标注员之间（不涉及工资）
    dbl = [r for r in sampled if len(r.get("human") or []) >= 2]
    pairs = [(elib.lv4(r["human"][0]), elib.lv4(r["human"][1])) for r in dbl]
    valid = [(x, z) for x, z in pairs if x is not None and z is not None]
    res["human_human"] = {"double_labelled": len(dbl), "both_valid": len(valid)}
    if valid:
        res["human_human"]["agreement"], res["human_human"]["kappa"] = kappa([x for x, _ in valid], [z for _, z in valid])

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def cell(v, sign=True) -> str:
    return "—" if v is None else f"{elib.fmt(v['b'], sign=sign)} ({elib.fmt(v['se'])})"


def dcell(v) -> str:
    return "—" if v is None else f"{elib.fmt(v['d'], sign=True)} [{elib.fmt(v['lo'], sign=True)}, {elib.fmt(v['hi'], sign=True)}]"


def to_md(o: dict) -> str:
    N, f, fp = epaths.RULER_NAMES, elib.fmt, elib.fmt_p
    cn = {"intern": "实习", "junior": "初级", "intermediate": "中级", "senior_plus": "高级及以上"}
    L = ["# E22 · 对照盲标：用人工等级和用模型等级，估出的工资溢价差多少\n", elib.banner(o["dry"]),
         f"> 由 `scripts/e22_t5_blind.py` 生成。T5 盲标集里带工资的 {o['n_sampled_with_wage']} 条，其中人工等级有效的 {o['n_gold']} 条。",
         "> 系数是相对「初级」的对数点；括号里是稳健标准误；差值后面是 95% 区间。按抽样设计加权。\n",
         "## 一、登记的检验 B1：DeepSeek 7 月存档 对 人工盲标\n",
         "| | 人工盲标 | DeepSeek（7 月存档） | 差（DeepSeek − 人工） | p |", "|---|---:|---:|---|---:|"]
    for tag, key in (("加权（主）", "B1_weighted"), ("不加权", "B1_unweighted")):
        b = o[key]
        for c in elib.LV_COLS:
            d = b["diff_vs_human"]["ds_jul"][c]
            L.append(f"| {tag} · {cn[c]} | {cell(b['rulers']['human'][c])} | {cell(b['rulers']['ds_jul'][c])} | {dcell(d)} | {fp(d['p']) if d else '—'} |")
    t = o["primary"]["B1"]
    L += ["", f"B1（「高级及以上」，加权）：差 {f(t['d'], sign=True)}，95% 区间 [{f(t['lo'], sign=True)}, {f(t['hi'], sign=True)}]，p = {fp(t['p'])}（未校正）；"
          f"占人工系数的 {100 * t['relative']:.0f}%；{'算' if t['material'] else '不算'}差得多。", "",
          "## 二、同一批招聘、十把尺子\n", f"只用每把尺子都读出等级的 {o['multiverse']['n']} 条。\n",
          "| 尺子 | 与人工一致率 | κ | 中级占比 | 高级及以上占比 | 中级 | 高级及以上 | 中级：差（尺子 − 人工） | 高级及以上：差（尺子 − 人工） | R² |",
          "|---|---:|---:|---:|---:|---:|---:|---|---|---:|"]
    mv = o["multiverse"]
    for m in ("human",) + RULERS:
        r = mv["rulers"][m]
        n = sum(r["counts"].values())
        d = mv["diff_vs_human"].get(m, {})
        L.append(f"| {N[m]} | {f(d.get('agreement')) if d else '—'} | {f(d.get('kappa')) if d else '—'} | {100 * r['counts']['intermediate'] / n:.1f}% | {100 * r['counts']['senior_plus'] / n:.1f}% | "
                 f"{cell(r['intermediate'])} | {cell(r['senior_plus'])} | {dcell(d.get('intermediate')) if d else '—'} | {dcell(d.get('senior_plus')) if d else '—'} | {f(r['r2'])} |")
    rb = o["rerun_baseline"]
    L += ["", f"**同一个模型跑两次（GLM-5.3 第 2 次 − 第 1 次）**：中级 {dcell(rb['intermediate'])}，高级及以上 {dcell(rb['senior_plus'])}。", "",
          "**补上等级定义以后，离人工的系数是不是更近**（G = 不补时的差距 − 补了以后的差距，大于 0 表示更近；自助法 95% 区间）\n",
          "| 模型 | 中级：G | 高级及以上：G |", "|---|---|---|"]
    for k, lab in (("glm53", "GLM-5.3"), ("glm47", "GLM-4.7")):
        v = o["definition_effect"][k]
        L.append(f"| {lab} | {f(v['intermediate']['G'], sign=True)} [{f(v['intermediate']['ci95'][0], sign=True)}, {f(v['intermediate']['ci95'][1], sign=True)}] | "
                 f"{f(v['senior_plus']['G'], sign=True)} [{f(v['senior_plus']['ci95'][0], sign=True)}, {f(v['senior_plus']['ci95'][1], sign=True)}] |")
    L += ["", "## 三、被判得不一样的招聘在工资上处于什么位置（人工等级 × DeepSeek 等级；每格：条数，log 月薪均值）\n",
          "| 人工 \\ DeepSeek | " + " | ".join(cn[x] for x in NAMES4) + " |", "|---|" + "---:|" * 4]
    for i in NAMES4:
        L.append(f"| {cn[i]} | " + " | ".join(("—" if f"{i}|{j}" not in o["cell_means"] else f"{o['cell_means'][f'{i}|{j}']['n']}，{o['cell_means'][f'{i}|{j}']['mean_y']:.3f}") for j in NAMES4) + " |")
    hh = o["human_human"]
    L += ["", "## 四、两位标注员之间（不涉及工资）\n",
          f"带工资的双标 {hh['double_labelled']} 条，两人都给出有效等级的 {hh['both_valid']} 条：一致率 {f(hh.get('agreement'))}，κ {f(hh.get('kappa'))}。"]
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())

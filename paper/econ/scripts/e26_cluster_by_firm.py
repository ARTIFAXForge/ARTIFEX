# -*- coding: utf-8 -*-
"""E26 · 稳健性（看过 E21–E25 之后追加）：登记的三项检验，标准误改成按企业聚类。

同一家企业的多条招聘，工资和写法可能相关。这里把配对差的影响函数先在企业内求和，再求平方和
（乘 G / (G − 1) 和 (n − 1) / (n − k)，G 是企业数）。点估计与 E21、E22 相同，只是区间不同。
企业只用名称的哈希值分组，不保存名称（data/firm_ids.jsonl，不入库）。
事先约定的读法：按企业聚类的 95% 区间仍不含 0，就说 A1、A2 对企业内相关是稳健的。
用法：python e26_cluster_by_firm.py --dry | --final
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import e22_t5_blind as e22  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e26_cluster_by_firm"
FIRMS = os.path.join(epaths.DATA, "firm_ids.jsonl")


def firm_ids(want: set) -> dict:
    """record_id → 企业名称的哈希（前 16 位）。没有企业名的招聘各自成一组。已有文件就直接读。"""
    if os.path.exists(FIRMS):
        return {d["record_id"]: d["firm"] for d in elib.rows(FIRMS)}
    out = {}
    with io.open(epaths.CORPUS, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                rid = r.get("record_id")
                if rid in want:
                    name = "".join(str(r.get("company") or "").split())
                    out[rid] = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16] if name else "none:" + rid
    with io.open(FIRMS, "w", encoding="utf-8", newline="\n") as f:
        for rid in sorted(out):
            f.write(json.dumps({"record_id": rid, "firm": out[rid]}) + "\n")
    return out


def clustered(d: np.ndarray, groups: np.ndarray, k: int) -> float:
    n = len(d)
    _, inv = np.unique(groups, return_inverse=True)
    sums = np.bincount(inv, weights=d)
    g = len(sums)
    return float(np.sqrt(g / max(1, g - 1) * (n - 1) / max(1, n - k) * np.sum(sums ** 2)))


def compare(fa, fb, groups, cols) -> dict:
    """fb − fa 的配对差：按招聘稳健的标准误，和按企业聚类的标准误。"""
    k = fa[0].shape[0]
    out = {}
    for j, name in cols:
        d = fb[0][j] - fa[0][j]
        infl = fb[2][:, j] - fa[2][:, j]
        out[name] = {"robust": elib.dstat(d, elib.diff_se(fb[2], j, fa[2], j, k)), "clustered": elib.dstat(d, clustered(infl, groups, k))}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    firms = firm_ids({r["record_id"] for r in panel})
    cols = [(2, "intermediate"), (3, "senior_plus")]
    res = {"tag": TAG, "dry": a.dry}

    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lvs, _, fes = e21.prep(pool, a.dry)
    grp = np.array([firms[r["record_id"]] for r in pool])
    fits = {m: elib.fit(y, elib.design(lvs[m], fes)) for m in e21.RULERS}
    sizes = np.unique(grp, return_counts=True)[1]
    res["pool"] = {"n": len(pool), "firms": int(len(sizes)), "max_postings_per_firm": int(sizes.max()),
                   "share_in_multi_posting_firms": round(float(sizes[sizes > 1].sum() / len(pool)), 3),
                   "glm53_vs_ds_jul": compare(fits["ds_jul"], fits["glm53_pool"], grp, cols),
                   "b4_vs_ds_jul": compare(fits["ds_jul"], fits["b4_pool"], grp, cols)}

    sampled = [r for r in panel if r["in_t5"]]
    gold = [r for r in sampled if e22.human_lv(r) is not None]
    yg = elib.outcome(np.array([r["y"] for r in gold], float), a.dry)
    w = e22.weights(gold, sampled)
    fe = e22.fes_of(gold)
    fh = elib.fit(yg, elib.design(np.array([e22.lv_of(r, "human") for r in gold]), fe), w)
    fd = elib.fit(yg, elib.design(np.array([e22.lv_of(r, "ds_jul") for r in gold]), fe), w)
    gg = np.array([firms[r["record_id"]] for r in gold])
    res["t5"] = {"n": len(gold), "firms": int(len(set(gg))), "ds_jul_vs_human": compare(fh, fd, gg, cols)}

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    f, fp = elib.fmt, elib.fmt_p
    p = o["pool"]
    L = ["# E26 · 稳健性：标准误按企业聚类\n", elib.banner(o["dry"]),
         "> 由 `scripts/e26_cluster_by_firm.py` 生成。看过 E21–E25 之后追加。点估计与 E21、E22 相同，只是区间不同。\n",
         f"验证池 {p['n']:,} 条招聘来自 {p['firms']:,} 家企业；一家企业最多 {p['max_postings_per_firm']} 条；{100 * p['share_in_multi_posting_firms']:.0f}% 的招聘所在的企业有不止一条。",
         f"盲标样本 {o['t5']['n']} 条来自 {o['t5']['firms']} 家企业。\n",
         "| 检验 | 差 | 按招聘稳健：95% 区间 | p | 按企业聚类：95% 区间 | p |", "|---|---:|---|---:|---|---:|"]
    rows = [("A1 「高级及以上」：GLM-5.3 − DeepSeek", p["glm53_vs_ds_jul"]["senior_plus"]), ("A2 「中级」：GLM-5.3 − DeepSeek", p["glm53_vs_ds_jul"]["intermediate"]),
            ("B1 「高级及以上」：DeepSeek − 人工", o["t5"]["ds_jul_vs_human"]["senior_plus"]),
            ("（次要）「高级及以上」：蒸馏 4B − DeepSeek", p["b4_vs_ds_jul"]["senior_plus"]), ("（次要）「中级」：蒸馏 4B − DeepSeek", p["b4_vs_ds_jul"]["intermediate"])]
    for lab, v in rows:
        r, c = v["robust"], v["clustered"]
        L.append(f"| {lab} | {f(r['d'], sign=True)} | [{f(r['lo'], sign=True)}, {f(r['hi'], sign=True)}] | {fp(r['p'])} | [{f(c['lo'], sign=True)}, {f(c['hi'], sign=True)}] | {fp(c['p'])} |")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())

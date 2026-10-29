# -*- coding: utf-8 -*-
"""T42 · H8：换模型的假变化是否集中在软技能（按 artifacts/t33_analysis_plan.md 的改动 4、5、6 执行）

同一批岗位上比较 A（语料里的 DeepSeek 存档）和 B（GLM 或 4B 在 T33 文档池上的结果），真实出现率相同，差异全部来自换尺子。
技能分组用 scripts/t40_skill_categories.py：S = social ∪ character（软技能），T = computer ∪ software（技术技能）。
  H8a：逐技能两把尺子读数的相关 ρ（φ；两把尺子各至少出现 10 次的技能），S 组中位数低于 T 组（单侧 Mann–Whitney，α = 0.05）
  H8b：200 个技能里任一把尺子出现 ≥ 10 次的逐个配对 McNemar，合在一起 BH（q = 0.05）；S 组显著的比例高于 T 组（单侧 Fisher，α = 0.05）
  概念层（只描述）：16 个概念，岗位上任一技能名含其词干就算有，配对 McNemar + BH
  H8c（类别层）：每个技能归到 Deming & Kahn 的类别，13 个类别配对 McNemar + BH；social、character 都显著，
       且这两类里较小的出现率之差（绝对值）大于 computer、software 里较大的那个，记为成立
  桥接代价：S、T 两组的 ρ 中位数代入 n/N ≥ (1 − ρ²)/(1 + ε − ρ²)，ε = 0.5、1
技能名的规范化、A 与 B 的读入都复用 t34_pool_placebo.py（与文档池安慰剂同一实现）；B 解析或抽取失败的岗位记为没抽到技能。

分析计划规定每对尺子只分析一次（改动 3、5），所以真跑必须加 --final：
  python scripts/t42_h8_soft_skills.py --b-run data/t33/glm_pool/glm53flash_pool.jsonl --tag t42_h8_glm --final
  python scripts/t42_h8_soft_skills.py --tag t42_h8_4b --final          （B = 4B 的 pool_r1，全池跑完之后）
  python scripts/t42_h8_soft_skills.py --self-test                      （合成读数，不碰真实数据）
输出：artifacts/<tag>.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import math
import os
import random
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
CATS = os.path.join(W, "data", "t33", "skills_top200_categories.json")
MIN_EVENTS, Q = 10, 0.05


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t34 = _load("t34", "t34_pool_placebo.py")
t40 = _load("t40", "t40_skill_categories.py")


# ─── 检验 ───────────────────────────────────────────────────────────

def mann_whitney_less(x: list, y: list) -> float:
    """单侧 Mann–Whitney：H1 是 x 的分布偏小。正态近似，带结的校正和连续性校正。"""
    n1, n2 = len(x), len(y)
    if not n1 or not n2:
        return float("nan")
    allv = sorted((v, g) for g, vs in ((0, x), (1, y)) for v in vs)
    i = 0
    tie_term = 0.0
    r = [0.0] * len(allv)
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[k] = avg
        t = j - i + 1
        tie_term += t ** 3 - t
        i = j + 1
    r1 = sum(rk for rk, (_, g) in zip(r, allv) if g == 0)
    u1 = r1 - n1 * (n1 + 1) / 2
    n = n1 + n2
    var = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))
    if var <= 0:
        return 1.0
    z = (u1 - n1 * n2 / 2 + 0.5) / math.sqrt(var)        # 偏小时 U1 小；+0.5 是连续性校正
    return 0.5 * math.erfc(-z / math.sqrt(2))


def fisher_greater(k: int, n1: int, K: int, N: int) -> float:
    """单侧 Fisher：N 个技能里 K 个显著，n1 个属于 S 组；P(S 组里显著的 ≥ k)。"""
    return sum(math.comb(K, x) * math.comb(N - K, n1 - x) for x in range(k, min(K, n1) + 1)) / math.comb(N, n1)


def mcnemar_table(A: list, B: list, units: list, min_total: int) -> list:
    """逐个单位（技能、概念或类别）配对 McNemar；A、B 是每条岗位上出现的单位集合。"""
    rows, pv, n = [], {}, len(A)
    for u in units:
        a = [u in s for s in A]
        b = [u in s for s in B]
        na, nb = sum(a), sum(b)
        if max(na, nb) < min_total:
            continue
        only_a = sum(x and not y for x, y in zip(a, b))
        only_b = sum(y and not x for x, y in zip(a, b))
        p = t34.binom_two_sided(min(only_a, only_b), only_a + only_b)
        pv[u] = p
        rows.append({"unit": u, "rate_A": round(na / n, 4), "rate_B": round(nb / n, 4), "diff": round((nb - na) / n, 4), "p": p})
    rej = t34.t32.benjamini_hochberg_rejections(pv, false_discovery_rate=Q)
    for r in rows:
        r["significant"] = r["unit"] in rej
    return sorted(rows, key=lambda r: r["p"])


def phi(A: list, B: list, skill: str):
    a = np.array([skill in s for s in A], float)
    b = np.array([skill in s for s in B], float)
    if a.sum() < MIN_EVENTS or b.sum() < MIN_EVENTS or a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def bridge_share(rho: float, eps: float) -> float:
    return (1 - rho ** 2) / (1 + eps - rho ** 2)


def h8(A: list, B: list, group_of: dict) -> dict:
    """A、B：同一批岗位上两把尺子的技能名集合（顺序对应）。group_of：200 个技能 → S / T / other。"""
    skills = list(group_of)
    o = {"n_docs": len(A)}

    rho = {s: phi(A, B, s) for s in skills}
    rs = [v for s, v in rho.items() if v is not None and group_of[s] == "S"]
    rt = [v for s, v in rho.items() if v is not None and group_of[s] == "T"]
    med_s = float(np.median(rs)) if rs else float("nan")
    med_t = float(np.median(rt)) if rt else float("nan")
    p_a = mann_whitney_less(rs, rt)
    o["H8a"] = {"rho_median_S": round(med_s, 3), "rho_median_T": round(med_t, 3), "n_S": len(rs), "n_T": len(rt),
                "p_one_sided": float(f"{p_a:.3g}"), "holds": bool(p_a < 0.05 and med_s < med_t)}

    rows = mcnemar_table(A, B, skills, MIN_EVENTS)
    s_rows = [r for r in rows if group_of[r["unit"]] == "S"]
    t_rows = [r for r in rows if group_of[r["unit"]] == "T"]
    k_s, k_t = sum(r["significant"] for r in s_rows), sum(r["significant"] for r in t_rows)
    p_b = fisher_greater(k_s, len(s_rows), k_s + k_t, len(s_rows) + len(t_rows)) if s_rows and t_rows else float("nan")
    share_s = k_s / len(s_rows) if s_rows else float("nan")
    share_t = k_t / len(t_rows) if t_rows else float("nan")
    o["H8b"] = {"significant_S": k_s, "tested_S": len(s_rows), "significant_T": k_t, "tested_T": len(t_rows),
                "skills_tested_all": len(rows), "significant_all": sum(r["significant"] for r in rows),
                "p_one_sided": float(f"{p_b:.3g}"), "holds": bool(p_b < 0.05 and share_s > share_t)}
    o["skills"] = [{**r, "group": group_of[r["unit"]], "rho": None if rho[r["unit"]] is None else round(rho[r["unit"]], 3),
                    "p": float(f"{r['p']:.3g}")} for r in rows]

    ca = [t40.concepts_of(s) for s in A]
    cb = [t40.concepts_of(s) for s in B]
    o["concepts"] = [{**r, "group": t40.CONCEPTS[r["unit"]][0], "p": float(f"{r['p']:.3g}")}
                     for r in mcnemar_table(ca, cb, list(t40.CONCEPTS), 1)]

    ka = [{t40.category(k) for k in s} for s in A]
    kb = [{t40.category(k) for k in s} for s in B]
    cats = sorted(set().union(*ka, *kb))
    crow = mcnemar_table(ka, kb, cats, 1)
    by = {r["unit"]: r for r in crow}
    soft = [by.get(c) for c in ("social", "character")]
    tech = [abs(by[c]["diff"]) for c in ("computer", "software") if c in by]
    holds_c = all(r is not None and r["significant"] for r in soft) and \
        min(abs(r["diff"]) for r in soft if r) > (max(tech) if tech else 0.0)
    o["H8c"] = {"holds": bool(holds_c), "categories": [{**r, "p": float(f"{r['p']:.3g}")} for r in crow]}

    o["bridge_share"] = {g: {f"eps{e}": round(bridge_share(m, e), 3) for e in (0.5, 1.0)}
                         for g, m in (("S", med_s), ("T", med_t)) if m == m}
    return o


# ─── 读入与输出 ─────────────────────────────────────────────────────

def load_pair(b_run: str):
    ids = t34.pool_ids()
    b = t34.b_readings(b_run)
    ids = [i for i in ids if i in b]
    a = t34.archived_a(ids)
    ids = [i for i in ids if i in a]
    return ids, [a[i] for i in ids], [b[i] for i in ids]


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    m = o["meta"]
    w(f"# T42 · H8：换模型的假变化是否集中在软技能（{m['pair']}）\n")
    w(f"> 由 `scripts/t42_h8_soft_skills.py` 生成，{m['run_at']}。按 `artifacts/t33_analysis_plan.md` 改动 4、5、6 执行，只分析这一次。"
      f"B = `{m['b_run']}`；A、B 都有读数的岗位 {o['n_docs']} 条。S = 人际与品格类，T = 电脑与软件类（`scripts/t40_skill_categories.py`）。\n")
    a, b, c = o["H8a"], o["H8b"], o["H8c"]
    w("## 判定\n")
    w("| 假设 | 结果 | 成立 |")
    w("|---|---|---|")
    w(f"| H8a 读数相关 ρ：S 低于 T | S 中位数 {a['rho_median_S']}（{a['n_S']} 个）对 T {a['rho_median_T']}（{a['n_T']} 个），单侧 p = {a['p_one_sided']} | {'是' if a['holds'] else '否'} |")
    w(f"| H8b 显著比例：S 高于 T | S {b['significant_S']}/{b['tested_S']} 对 T {b['significant_T']}/{b['tested_T']}，单侧 p = {b['p_one_sided']} | {'是' if b['holds'] else '否'} |")
    w(f"| H8c 类别层：只有软技能类别明显移动 | 见下表 | {'是' if c['holds'] else '否'} |")
    w("\n按改动 4：H8a、H8b 都成立，写成主要发现之一；只有一个成立，写成部分支持；都不成立，如实报告没有重现。H8c 单独报告。\n")
    if o.get("bridge_share"):
        w("**桥接要重抽旧窗口的比例**：" + "；".join(f"{g} 组 ε=0.5 时 {v['eps0.5']:.0%}、ε=1 时 {v['eps1.0']:.0%}"
                                          for g, v in o["bridge_share"].items()) + "。\n")
    for title, key, col in (("类别层（H8c）", "H8c", None), ("概念层（只描述）", "concepts", None)):
        rows = o[key]["categories"] if key == "H8c" else o[key]
        w(f"## {title}\n")
        w("| 单位 | 组 | A | B | 差 | p | BH 显著 |")
        w("|---|---|---:|---:|---:|---:|---|")
        for r in rows:
            g = r.get("group") or ("S" if r["unit"] in t40.S_GROUP else "T" if r["unit"] in t40.T_GROUP else "")
            w(f"| {r['unit']} | {g} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']:.3g} | {'是' if r['significant'] else ''} |")
        w("")
    w(f"## 技能层（{b['skills_tested_all']} 个技能，BH 显著 {b['significant_all']} 个；只列 S、T 两组）\n")
    w("| 技能 | 组 | A | B | 差 | ρ | p | BH 显著 |")
    w("|---|---|---:|---:|---:|---:|---:|---|")
    for r in o["skills"]:
        if r["group"] in ("S", "T"):
            rho = "—" if r["rho"] is None else f"{r['rho']:.2f}"
            w(f"| {r['unit']} | {r['group']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {rho} | {r['p']:.3g} | {'是' if r['significant'] else ''} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run(b_run: str, tag: str) -> int:
    if os.path.abspath(b_run) == os.path.abspath(t34.B_RUN):
        n = sum(1 for _ in io.open(b_run, encoding="utf-8"))
        if n < len(t34.pool_ids()):
            raise SystemExit(f"pool_r1 只有 {n} 条，还没跑完全池：按改动 3，4B 这一对在全池跑完后才分析")
    group_of = json.load(io.open(CATS, encoding="utf-8"))["group_of_skill"]
    ids, A, B = load_pair(b_run)
    o = h8(A, B, group_of)
    o["meta"] = {"pair": "DeepSeek → " + ("4B" if "4b_ckpt" in b_run.replace("\\", "/") else "GLM"),
                 "b_run": os.path.relpath(b_run, W).replace("\\", "/"), "run_at": datetime.datetime.now().isoformat(timespec="seconds")}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"{tag}.md"))
    print(f"已写出 artifacts/{tag}.{{md,json}}：H8a {o['H8a']['holds']}，H8b {o['H8b']['holds']}，H8c {o['H8c']['holds']}")
    return 0


def self_test() -> int:
    assert abs(mann_whitney_less([1, 2, 3], [4, 5, 6]) - 0.04) < 0.03
    assert mann_whitney_less([4, 5, 6], [1, 2, 3]) > 0.9
    assert abs(fisher_greater(3, 3, 3, 6) - 0.05) < 1e-12
    rng = random.Random(7)
    soft = ["沟通能力", "责任心", "团队合作", "抗压能力", "执行力", "协调能力"]
    tech = ["python", "excel", "sql", "java", "c++", "photoshop"]
    group_of = {**{s: "S" for s in soft}, **{s: "T" for s in tech}}

    def synth(shift: float, n: int = 2000):
        A, B = [], []
        for _ in range(n):
            truth = {s for s in soft + tech if rng.random() < 0.2}
            a = {s for s in truth if rng.random() < 0.9}
            b = set()
            for s in truth:
                keep = 0.9 if s in tech else 0.9 - shift
                if rng.random() < keep:
                    b.add(s)
            A.append(a)
            B.append(b)
        return A, B
    A, B = synth(0.35)
    o = h8(A, B, group_of)
    assert o["H8a"]["holds"] and o["H8b"]["holds"], o["H8a"]
    assert o["H8c"]["holds"], "软技能读数少了，人际、品格两类应当显著下降"
    A, B = synth(0.0)
    o = h8(A, B, group_of)
    assert not o["H8b"]["holds"] and not o["H8c"]["holds"], "两把尺子一样时不应成立"
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--b-run", default=t34.B_RUN)
    ap.add_argument("--tag", default="t42_h8_4b")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("每对尺子只分析一次（分析计划改动 3、5）：确认是那一次，再加 --final")
    return run(a.b_run, a.tag)


if __name__ == "__main__":
    raise SystemExit(main())

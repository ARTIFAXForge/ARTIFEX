# -*- coding: utf-8 -*-
"""T53 · 换尺子的偏移随领域变不变（DIF，探索性；T33 改动 12）

文档池上同一批岗位，A = DeepSeek 存档，B = GLM-5.3（或文档池跑完后的 4B）。分层只用 A 给的领域，归成 6 个领域族（FAMILY，改动 12 写定）。
每个冻结技能只看两把尺子不一致的岗位，列「领域族 × 方向（A 有 B 无 / B 有 A 无）」的表：
  - Pearson χ²，p 值用置换（在不一致的岗位之间打乱方向，10,000 次，种子 20261108），BH（q = 0.05）；
  - 各族的偏移（B 率 − A 率）只描述，不检验。
不一致岗位合计不到 20 条、或只有一层有不一致岗位的技能不检验。不做总判定。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t53_dif.py --pair glm --final
  python scripts/t53_dif.py --pair 4b --final       文档池跑完后
  python scripts/t53_dif.py --self-test
输出：artifacts/t53_dif_<pair>.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import importlib.util
import io
import json
import os
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
CATS = os.path.join(W, "data", "t33", "skills_top200_categories.json")
R, SEED, Q, MIN_DISC = 10_000, 20261108, 0.05, 20
FAMILIES = ("销售与服务", "营销与运营", "职能与管理", "技术", "工业与供应链", "其他")
FAMILY = {  # 领域 → 领域族（改动 12 写定，看结果之前定）；不在表里的领域和没有领域的岗位归「其他」
    **dict.fromkeys(("sales_business_development", "customer_service", "retail_hospitality"), "销售与服务"),
    **dict.fromkeys(("ecommerce_operations", "marketing", "content_operations", "design_creative"), "营销与运营"),
    **dict.fromkeys(("finance_accounting", "human_resources", "administration", "legal_compliance", "general_management",
                     "project_management", "product_management", "financial_services", "research_consulting"), "职能与管理"),
    **dict.fromkeys(("software_development", "software_testing", "it_operations_support", "data_analytics",
                     "artificial_intelligence", "hardware_electronics"), "技术"),
    **dict.fromkeys(("manufacturing_production", "quality_management", "procurement_supply_chain", "logistics_warehousing",
                     "mechanical_electrical_engineering", "construction_real_estate"), "工业与供应链"),
}


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t51 = _load("t51", "t51_field_level.py")       # labels_a()：A 给的领域
t50 = t51.t50                                    # B 的路径
t34 = t50.t34                                    # 文档池、A 的技能、冻结技能
t40 = _load("t40", "t40_skill_categories.py")   # category()


def chi2(c: np.ndarray, m: np.ndarray) -> np.ndarray:
    """方向 × 层的 2×K 表的 Pearson χ²。c：各层「B 有 A 无」的条数（可以是 R×K 的一批），m：各层不一致的条数。"""
    M, C = m.sum(), c.sum(axis=-1, keepdims=True)
    ec, eb = m * C / M, m * (M - C) / M
    with np.errstate(divide="ignore", invalid="ignore"):
        x = np.where(ec > 0, (c - ec) ** 2 / ec, 0.0) + np.where(eb > 0, ((m - c) - eb) ** 2 / eb, 0.0)
    return x.sum(axis=-1)


def perm_test(direction: np.ndarray, layer: np.ndarray, rng) -> tuple:
    """在不一致的岗位之间打乱方向（1 = B 有 A 无），返回 (χ², p)。"""
    ks = np.unique(layer)
    m = np.array([(layer == k).sum() for k in ks])
    obs = float(chi2(np.array([direction[layer == k].sum() for k in ks]), m))
    perm = rng.permuted(np.tile(direction.astype(np.int8), (R, 1)), axis=1)
    sims = chi2(np.stack([perm[:, layer == k].sum(axis=1) for k in ks], axis=1), m)
    return round(obs, 3), (1 + int((sims >= obs - 1e-9).sum())) / (1 + R)


def bh_q(p: list) -> list:
    """BH 调整后的 p 值（q），q ≤ 0.05 即 BH 在 0.05 下拒绝。"""
    n, order, q, prev = len(p), sorted(range(len(p)), key=lambda i: p[i]), [0.0] * len(p), 1.0
    for rank in range(n, 0, -1):
        i = order[rank - 1]
        prev = min(prev, p[i] * n / rank)
        q[i] = prev
    return q


def analyze(A: dict, B: dict, fam: dict, ids: list, frozen: list, group_of: dict, rng) -> dict:
    layer_all = np.array([FAMILIES.index(fam.get(i, "其他")) for i in ids])
    rows = []
    for s in frozen:
        a = np.array([s in A.get(i, set()) for i in ids])
        b = np.array([s in B.get(i, set()) for i in ids])
        disc = a != b
        shift = {FAMILIES[k]: round(float(b[layer_all == k].mean() - a[layer_all == k].mean()), 4)
                 for k in range(len(FAMILIES)) if (layer_all == k).any()}
        r = {"skill": s, "group": group_of.get(s), "category": t40.category(s), "rate_A": round(float(a.mean()), 4),
             "rate_B": round(float(b.mean()), 4), "discordant": int(disc.sum()), "b_only": int((b & ~a).sum()),
             "shift_by_family": shift, "spread": round(max(shift.values()) - min(shift.values()), 4)}
        if disc.sum() >= MIN_DISC and len(np.unique(layer_all[disc])) >= 2:
            r["chi2"], r["p"] = perm_test((b & ~a)[disc], layer_all[disc], rng)
        rows.append(r)
    tested = [r for r in rows if "p" in r]
    for r, q in zip(tested, bh_q([r["p"] for r in tested])):
        r["q"], r["significant"] = round(q, 5), q <= Q
    by = lambda key: {k: {"tested": sum(1 for r in tested if r[key] == k), "significant": sum(1 for r in tested if r[key] == k and r["significant"]),
                          "spread_median": round(float(np.median([r["spread"] for r in rows if r[key] == k])), 4)}
                      for k in sorted({r[key] for r in rows if r[key] is not None})}
    return {"n_docs": len(ids), "family_sizes": {f: int((layer_all == k).sum()) for k, f in enumerate(FAMILIES)},
            "tested": len(tested), "significant": sum(r["significant"] for r in tested),
            "by_group": by("group"), "by_category": by("category"), "skills": rows}


def run(pair: str) -> int:
    ids = t34.pool_ids()
    B = t34.b_readings(t50.B_RUNS[pair])
    if len(B) < len(ids):
        raise SystemExit(f"文档池上 B 只读了 {len(B)}/{len(ids)} 条：跑完后再算")
    A = t34.archived_a(ids)
    fam = {i: FAMILY.get((v or {}).get("field"), "其他") for i, v in t51.labels_a(ids).items()}
    frozen = json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"]
    group_of = json.load(io.open(CATS, encoding="utf-8"))["group_of_skill"]
    o = analyze(A, B, fam, ids, frozen, group_of, np.random.default_rng(SEED))
    o["pair"] = pair
    o["meta"] = {"run_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "b_run": os.path.relpath(t50.B_RUNS[pair], W),
                 "R": R, "seed": SEED, "min_discordant": MIN_DISC, "q": Q}
    out = os.path.join(paths.ARTIFACTS, f"t53_dif_{pair}")
    json.dump(o, io.open(out + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, out + ".md")
    print(f"已写出 artifacts/t53_dif_{pair}.{{md,json}}：检验 {o['tested']} 个技能，BH 显著 {o['significant']} 个")
    return 0


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    w(f"# T53 · 换尺子的偏移随领域变不变（DIF，{o['pair']}）\n")
    w(f"> 由 `scripts/t53_dif.py` 生成，{o['meta']['run_at']}。T33 改动 12，探索性，不做总判定。文档池 {o['n_docs']:,} 条，"
      f"分层用 A（DeepSeek 存档）的领域归成的 6 族；置换 {o['meta']['R']:,} 次，种子 {o['meta']['seed']}，BH q = {o['meta']['q']}。\n")
    w("各族条数：" + "，".join(f"{f} {n:,}" for f, n in o["family_sizes"].items()) + "。\n")
    w(f"## 一、多少技能的偏移随领域变\n\n检验了 {o['tested']} 个技能（不一致岗位 ≥ {o['meta']['min_discordant']} 条），"
      f"方向比例随领域族变（BH 显著）的 {o['significant']} 个。\n")
    w("| 组 | 检验 | 显著 | 各族偏移的最大最小差（中位） |")
    w("|---|---:|---:|---:|")
    for g, v in o["by_group"].items():
        w(f"| {g} | {v['tested']} | {v['significant']} | {v['spread_median']:.3f} |")
    w("\n| T40 类别 | 检验 | 显著 | 各族偏移的最大最小差（中位） |")
    w("|---|---:|---:|---:|")
    for c, v in sorted(o["by_category"].items(), key=lambda kv: -kv[1]["tested"]):
        w(f"| {c} | {v['tested']} | {v['significant']} | {v['spread_median']:.3f} |")
    sig = sorted((r for r in o["skills"] if r.get("significant")), key=lambda r: r["q"])
    w(f"\n## 二、显著的技能（{len(sig)} 个，按 q 排）\n")
    if sig:
        w("| 技能 | 组 | 类别 | A 率 | B 率 | 不一致 | 其中 B 有 A 无 | q | " + " | ".join(f"{f} 偏移" for f in FAMILIES) + " |")
        w("|---|---|---|---:|---:|---:|---:|---:|" + "---:|" * len(FAMILIES))
        for r in sig:
            sh = " | ".join(f"{r['shift_by_family'].get(f, 0):+.3f}" for f in FAMILIES)
            w(f"| {r['skill']} | {r['group'] or '—'} | {r['category']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['discordant']} | "
              f"{r['b_only']} | {r['q']:.4f} | {sh} |")
    w("\n方向比例随领域族变 = 两把尺子有分歧时，「新尺子多抽」和「新尺子少抽」的比例在不同领域不一样。各族偏移 = 这一族里 B 率 − A 率，"
      "只描述：基础率高的族分歧多、偏移也大，这本身不算 DIF。技术类技能多数集中在「技术」一族，跨族比较的把握小。")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    assert [round(x, 4) for x in bh_q([0.01, 0.04, 0.03, 0.5])] == [0.04, 0.0533, 0.0533, 0.5]
    rng = np.random.default_rng(1)
    ids = [f"d{i}" for i in range(3000)]
    fam = {i: FAMILIES[k % 6] for k, i in enumerate(ids)}
    A, B = {}, {}
    for k, i in enumerate(ids):
        f = k % 6
        a_x = rng.random() < 0.3
        b_x = (rng.random() < 0.6) if f == 0 else ((rng.random() < 0.05) if f == 1 else a_x)   # x：族 0 新尺子多抽，族 1 少抽
        a_y = rng.random() < 0.3
        b_y = a_y if rng.random() < 0.8 else rng.random() < 0.3                                  # y：各族一样的随机分歧
        A[i] = {s for s, v in (("x", a_x), ("y", a_y)) if v}
        B[i] = {s for s, v in (("x", b_x), ("y", b_y)) if v}
    o = analyze(A, B, fam, ids, ["x", "y", "z"], {"x": "S", "y": "T"}, np.random.default_rng(SEED))
    sk = {r["skill"]: r for r in o["skills"]}
    assert sk["x"]["significant"] and sk["x"]["shift_by_family"]["销售与服务"] > 0 > sk["x"]["shift_by_family"]["营销与运营"], sk["x"]
    assert not sk["y"]["significant"], sk["y"]
    assert "p" not in sk["z"] and o["tested"] == 2
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pair", choices=sorted(t50.B_RUNS), default="glm")
    ap.add_argument("--final", action="store_true", help="只看一次：确认后才真跑")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("这是只看一次的分析：确认要跑就加 --final")
    return run(a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

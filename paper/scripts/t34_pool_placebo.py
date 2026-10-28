# -*- coding: utf-8 -*-
"""T34 · 真实数据上的跨模型安慰剂与桥接验证（按 artifacts/t33_analysis_plan.md 执行）

旧尺子 A = 语料里的 DeepSeek 抽取（只读存档）；新尺子 B = 本机 4B 在 T33 文档池上的抽取（pool_r1）。
把 B 已跑完的岗位随机对半分成两窗（真实变化为零），比较：
  naive（A 窗 1 vs B 窗 2）、remeasure（B vs B）、bridge_only / bridge_ppi / bridge_reg / ratio（窗 1 抽 10%/30%/50% 用 B 的读数）。
估计与检验直接复用 scripts/t32_bridge_sim.py（与仿真同一实现）；z 检验与 BH 是仓库的实现。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t34_pool_placebo.py --freeze-skills   在 B 跑之前，只用 A 的存档读数定下检验的 200 个技能（写 data/t33/skills_top200.json）
  python scripts/t34_pool_placebo.py --self-test       用合成读数检验本脚本
  python scripts/t34_pool_placebo.py                   正式分析，写 artifacts/t33_results.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import io
import json
import os
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402

_spec = importlib.util.spec_from_file_location("t32", os.path.join(W, "scripts", "t32_bridge_sim.py"))
t32 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t32)                    # 复用仿真里的估计、检验、BH，保证同一实现

POOL = os.path.join(W, "data", "t33", "pool_docs.jsonl")
SKILLS = os.path.join(W, "data", "t33", "skills_top200.json")
B_RUN = os.path.join(W, "data", "model_runs", "4b_ckpt2100", "pool_r1.jsonl")
CORPUS = paths.external("corpus")
OUT = paths.ARTIFACTS
N_SKILLS, R, SEED = 200, 200, 20261030
FRACS = (0.1, 0.3, 0.5)
SIZES = (400, 1000, 2000, None)          # None = 全部已跑完的岗位
METHODS = ("naive", "remeasure", "bridge_only", "bridge_ppi", "bridge_reg", "ratio")


def names(skills) -> set:
    return {normalize_ontology_name(s["name"]) for s in skills or [] if isinstance(s, dict) and (s.get("name") or "").strip()}


def pool_ids() -> list:
    return [json.loads(l)["record_id"] for l in io.open(POOL, encoding="utf-8") if l.strip()]


def archived_a(ids) -> dict:
    want, out = set(ids), {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r["record_id"] in want:
                out[r["record_id"]] = names((r.get("annotation") or {}).get("skills"))
    return out


def freeze_skills() -> int:
    if os.path.exists(B_RUN):
        raise SystemExit("B 已经开始跑这个池子了：检验的技能必须在 B 之前定下，不能重定")
    ids = pool_ids()
    a = archived_a(ids)
    cnt = collections.Counter(s for i in ids for s in a.get(i, ()))
    top = [s for s, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:N_SKILLS]]
    o = {"skills": top, "counts_in_pool_by_A": {s: cnt[s] for s in top}, "pool_size": len(ids),
         "rule": "整个池子上 A（DeepSeek 存档）的出现次数最多的 200 个规范技能名；同次数按名字排序",
         "sha256": hashlib.sha256("\n".join(top).encode("utf-8")).hexdigest()}
    json.dump(o, io.open(SKILLS, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"已定下 {len(top)} 个技能（出现率 {cnt[top[-1]] / len(ids):.3f} 到 {cnt[top[0]] / len(ids):.3f}）：{SKILLS}")
    return 0


def b_readings() -> dict:
    out = {}
    for line in io.open(B_RUN, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            break
        out[r["record_id"]] = names((r.get("parsed") or {}).get("skills"))     # 解析失败 = 没抽到技能，不剔除
    return out


def matrix(sets: list, skills: list) -> np.ndarray:
    col = {s: j for j, s in enumerate(skills)}
    m = np.zeros((len(sets), len(skills)), np.int8)
    for i, ss in enumerate(sets):
        for s in ss:
            j = col.get(s)
            if j is not None:
                m[i, j] = 1
    return m


def one_split(rng, A, B, frac_list):
    """随机对半分；返回各办法在各重抽比例下报出的变化数，以及桥接类可检验的技能比例。"""
    n = A.shape[0]
    perm = rng.permutation(n)
    w1, w2 = perm[: n // 2], perm[n // 2:]
    A1, B1, B2 = A[w1], B[w1], B[w2]
    out = {}
    for f in frac_list:
        Y = np.zeros_like(A1)                         # 真实数据没有金标准：method_z 的 gold_ppi 不用
        z, _ = t32.method_z(rng, A1, B1, B2, Y, Y, f, m_gold=2)
        out[f] = {m: len(t32.bh(t32.pvalues(z[m]))) for m in METHODS}
        out[f]["_testable"] = z["_testable_share"]
    return out


def analyze(A, B, sizes=SIZES, r=R, seed=SEED) -> dict:
    t32.K = A.shape[1]
    rng = np.random.default_rng(seed)
    res = {}
    for size in sizes:
        n = A.shape[0] if size is None else size
        if n > A.shape[0]:
            continue
        cells = {f: {m: [] for m in METHODS} | {"_testable": []} for f in FRACS}
        for _ in range(r):
            idx = rng.choice(A.shape[0], n, replace=False)
            o = one_split(rng, A[idx], B[idx], FRACS)
            for f in FRACS:
                for m in METHODS:
                    cells[f][m].append(o[f][m])
                cells[f]["_testable"].append(o[f]["_testable"])
        res[str(n)] = {str(f): {"testable_share": round(float(np.mean(c["_testable"])), 3),
                                **{m: {"share_splits_any": round(float(np.mean(np.array(c[m]) > 0)), 4),
                                       "mean_false_changes": round(float(np.mean(c[m])), 3)} for m in METHODS}}
                       for f, c in cells.items()}
    return res


def verdicts(res: dict, r=R) -> dict:
    ok = 0.05 + 2 * (0.05 * 0.95 / r) ** 0.5
    sizes = sorted(int(k) for k in res)
    naive = [res[str(n)]["0.3"]["naive"]["share_splits_any"] for n in sizes]
    big = [res[str(n)]["0.3"]["naive"]["share_splits_any"] for n in sizes if n >= 1000]
    h1 = bool(big) and all(x > ok for x in big) and all(b >= a - 1e-9 for a, b in zip(naive, naive[1:]))
    h2 = all(res[str(n)][str(f)]["bridge_reg"]["share_splits_any"] <= ok for n in sizes for f in FRACS if f >= 0.3)
    cells = [res[str(n)][str(f)]["ratio"]["share_splits_any"] for n in sizes for f in FRACS]
    h4 = sum(x > ok for x in cells) >= len(cells) / 2
    return {"controlled_threshold": round(ok, 4), "H1_naive_fails_and_worsens": h1, "H2_bridge_reg_controlled_at_30pct": h2,
            "H4_ratio_uncontrolled": h4}


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    w("# T33 · 真实数据上的跨模型安慰剂与桥接验证\n")
    w(f"> 由 `scripts/t34_pool_placebo.py` 按 `artifacts/t33_analysis_plan.md` 生成。A = 语料里的 DeepSeek 存档，"
      f"B = 本机 4B（pool_r1）。分析用 B 已跑完的 {o['n_done']:,} 条；检验 {o['n_skills']} 个技能（在 B 跑之前用 A 的读数定下）；"
      f"每格 {o['R']} 次随机对半分割（真实变化为零）。\n")
    w("表中是「至少报出一处假变化」的分割比例（名义上限 5%；受控判定线 "
      f"{o['verdicts']['controlled_threshold']}）；括号里是平均每次报出的假变化数。\n")
    for n, by_f in o["results"].items():
        w(f"## 两窗合计 {int(n):,} 条\n")
        w("| 重抽比例 | 可检验 | " + " | ".join(METHODS) + " |")
        w("|---|---:|" + "---:|" * len(METHODS))
        for f, r in by_f.items():
            w(f"| {float(f):.0%} | {r['testable_share']:.0%} | "
              + " | ".join(f"{r[m]['share_splits_any']:.3f} ({r[m]['mean_false_changes']:.2f})" for m in METHODS) + " |")
        w("")
    w("## 判定（分析计划第四节）\n")
    for k, v in o["verdicts"].items():
        w(f"- {k}：{v}")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    rng = np.random.default_rng(3)
    n, k = 1200, 60
    p = np.exp(rng.uniform(np.log(0.03), np.log(0.4), k))
    Y = (rng.random((n, k)) < p).astype(np.int8)
    A = (rng.random((n, k)) < np.where(Y == 1, 0.6, 0.02)).astype(np.int8)
    B = (rng.random((n, k)) < np.where(Y == 1, 0.4, 0.02)).astype(np.int8)       # B 漏得多：直接比应当失控
    res = analyze(A, B, sizes=(1000,), r=40, seed=1)["1000"]
    assert res["0.3"]["naive"]["share_splits_any"] > 0.9, res["0.3"]["naive"]
    assert res["0.3"]["remeasure"]["share_splits_any"] <= 0.15, res["0.3"]["remeasure"]
    assert res["0.5"]["bridge_reg"]["share_splits_any"] <= 0.15, res["0.5"]["bridge_reg"]
    m = matrix([{"a", "b"}, {"c"}], ["a", "c"])
    assert m.tolist() == [[1, 0], [0, 1]]
    print("自检通过：合成数据上直接比失控，同一把尺子与回归桥接受控；读数矩阵构造正确。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze-skills", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.freeze_skills:
        return freeze_skills()
    frozen = json.load(io.open(SKILLS, encoding="utf-8"))
    skills = frozen["skills"]
    b = b_readings()
    ids = [i for i in pool_ids() if i in b]
    a_sets = archived_a(ids)
    A = matrix([a_sets.get(i, set()) for i in ids], skills)
    B = matrix([b[i] for i in ids], skills)
    res = analyze(A, B)
    o = {"n_done": len(ids), "n_skills": len(skills), "R": R, "seed": SEED, "skills_sha256": frozen["sha256"],
         "results": res, "verdicts": verdicts(res)}
    json.dump(o, io.open(os.path.join(OUT, "t33_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t33_results.md"))
    print(json.dumps(o["verdicts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

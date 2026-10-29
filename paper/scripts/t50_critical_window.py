# -*- coding: utf-8 -*-
"""T50 · 临界窗口 n* 与桥接的有效样本量（只描述，给一张图用）

文档池上同一批岗位、两把尺子（A = DeepSeek 存档，B = GLM-5.3 或 4B）的逐技能读数，按 T34 的 200 个冻结技能：
  δ = B 的抽取率 − A 的抽取率（换尺子造成的假变化），p̄ = 两者平均。
  临界窗口 n*：前后两窗各 n 条、窗 1 用 A 窗 2 用 B 时，双侧 z 检验（α = 0.05）把这个假变化报成显著的概率达到 50%
      所需的每窗条数，n* = 2 p̄(1 − p̄)(1.96 / δ)²；另报 80% 时的 n*₈₀（1.96 换成 1.96 + 0.84）。不做 BH 校正，是乐观的下界。
  桥接的效率：窗 1 抽 f 比例用 B 重抽，回归估计的方差约为 σ²[(1 − ρ²)/(fN) + ρ²/N]（与 t32 的 bridge_reg 同一近似），
      相当于窗 1 全用 B 读时的有效样本比例 e(f) = 1 / (ρ² + (1 − ρ²)/f)，ρ 是两把尺子逐条读数的相关（φ）。
按 S、T 组（T40 的分组）分开报中位数。读数和失败的处理同 T34（失败记为没抽到技能）。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t50_critical_window.py --pair glm     B = GLM-5.3（data/t33/glm_pool/glm53flash_pool.jsonl）
  python scripts/t50_critical_window.py --pair 4b      B = 4B（文档池跑完后）
  python scripts/t50_critical_window.py --self-test
输出：artifacts/t50_critical_window_<pair>.{md,json}
"""
from __future__ import annotations

import argparse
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
B_RUNS = {"glm": os.path.join(W, "data", "t33", "glm_pool", "glm53flash_pool.jsonl"),
          "4b": os.path.join(W, "data", "model_runs", "4b_ckpt2100", "pool_r1.jsonl")}
Z50, Z80 = 1.96, 1.96 + 0.8416
FRACS = (0.1, 0.3, 0.5)
CUTS = (500, 1000, 2000, 5000)


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t42 = _load("t42", "t42_h8_soft_skills.py")    # t42.t34：读数、矩阵；t42.CATS：S、T 分组
t34 = t42.t34


def per_skill(A: np.ndarray, B: np.ndarray, skills: list) -> list:
    out = []
    for j, s in enumerate(skills):
        a, b = A[:, j].astype(float), B[:, j].astype(float)
        pa, pb = a.mean(), b.mean()
        d, pbar = pb - pa, (pa + pb) / 2
        rho = float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else float("nan")
        n_star = (lambda z: round(2 * pbar * (1 - pbar) * (z / d) ** 2)) if d else (lambda z: None)
        out.append({"skill": s, "rate_A": round(pa, 4), "rate_B": round(pb, 4), "delta": round(d, 4), "rho": round(rho, 3),
                    "n_star": n_star(Z50), "n_star80": n_star(Z80),
                    "eff": {str(f): round(1 / (rho ** 2 + (1 - rho ** 2) / f), 3) if rho == rho else float("nan") for f in FRACS}})
    return out


def summarize(rows: list, group_of: dict) -> dict:
    def block(rs):
        ns = np.array([r["n_star"] if r["n_star"] is not None else np.inf for r in rs], float)
        rho = np.array([r["rho"] for r in rs if r["rho"] == r["rho"]])
        return {"skills": len(rs), "n_star_median": float(np.median(ns)) if len(ns) else None,
                "n_star_q25": float(np.quantile(ns, .25)) if len(ns) else None,
                "share_n_star_le": {str(c): round(float(np.mean(ns <= c)), 3) for c in CUTS} if len(ns) else {},
                "abs_delta_median": round(float(np.median([abs(r["delta"]) for r in rs])), 4) if rs else None,
                "rho_median": round(float(np.median(rho)), 3) if len(rho) else None,
                "eff_median": {str(f): round(float(np.nanmedian([r["eff"][str(f)] for r in rs])), 3) for f in FRACS} if rs else {}}
    return {"all": block(rows), "S": block([r for r in rows if group_of.get(r["skill"]) == "S"]),
            "T": block([r for r in rows if group_of.get(r["skill"]) == "T"])}


def run(pair: str) -> int:
    ids = t34.pool_ids()
    skills = json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"]
    a, b = t34.archived_a(ids), t34.b_readings(B_RUNS[pair])
    if len(b) < len(ids):
        raise SystemExit(f"B 只读了 {len(b)}/{len(ids)} 条：文档池跑完后再算")
    A, B = t34.matrix([a.get(i, set()) for i in ids], skills), t34.matrix([b[i] for i in ids], skills)
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    rows = per_skill(A, B, skills)
    o = {"pair": pair, "n_docs": len(ids), "summary": summarize(rows, group_of),
         "skills": sorted(rows, key=lambda r: (r["n_star"] is None, r["n_star"] or 0)),
         "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "b_run": os.path.relpath(B_RUNS[pair], W)}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t50_critical_window_{pair}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t50_critical_window_{pair}.md"))
    s = o["summary"]["all"]
    print(f"已写出 artifacts/t50_critical_window_{pair}.{{md,json}}：n* 中位数 {s['n_star_median']:.0f}，"
          f"每窗 1,000 条时 {s['share_n_star_le']['1000']:.0%} 的技能会出现假变化（50% 的概率）")
    return 0


def write_md(o: dict, path: str) -> None:
    name = {"glm": "GLM-5.3-Flash", "4b": "4B（ckpt-2100）"}[o["pair"]]
    L = [f"# T50 · 临界窗口 n* 与桥接的有效样本量：DeepSeek → {name}（只描述）\n",
         f"> 由 `scripts/t50_critical_window.py` 生成，{o['meta']['run_at']}。文档池 {o['n_docs']} 条，T34 的 200 个冻结技能。"
         "n* 不做多重比较校正，是乐观的下界；有效样本比例用回归估计的方差近似。\n",
         "| 组 | 技能数 | n* 中位数 | n* 下四分位 | " + " | ".join(f"n* ≤ {c:,}" for c in CUTS) + " | 偏移绝对值中位数 | ρ 中位数 | "
         + " | ".join(f"e({f})" for f in FRACS) + " |", "|---|" + "---:|" * (3 + len(CUTS) + 2 + len(FRACS))]
    for g, s in o["summary"].items():
        L.append(f"| {g} | {s['skills']} | {s['n_star_median']:.0f} | {s['n_star_q25']:.0f} | "
                 + " | ".join(f"{s['share_n_star_le'][str(c)]:.0%}" for c in CUTS)
                 + f" | {s['abs_delta_median']} | {s['rho_median']} | " + " | ".join(f"{s['eff_median'][str(f)]}" for f in FRACS) + " |")
    L += ["\n读法：每窗 N 条时，n* ≤ N 的技能，换尺子造成的假变化有一半以上的机会被报成显著。"
          "e(f) 是窗 1 只重抽 f 比例时，相当于全部重抽的有效样本比例。\n",
          "## n* 最小的 15 个技能\n", "| 技能 | A | B | δ | ρ | n* | n*₈₀ |", "|---|---:|---:|---:|---:|---:|---:|"]
    L += [f"| {r['skill']} | {r['rate_A']} | {r['rate_B']} | {r['delta']:+.4f} | {r['rho']} | {r['n_star']:,} | {r['n_star80']:,} |"
          for r in o["skills"][:15] if r["n_star"] is not None]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    rng = np.random.default_rng(5)
    n = 20000
    truth = rng.random((n, 2)) < 0.2
    A = (truth & (rng.random((n, 2)) < np.array([0.9, 0.5]))).astype(np.int8)    # 第 2 个技能 A 漏抽一半
    B = (truth & (rng.random((n, 2)) < 0.9)).astype(np.int8)
    r0, r1 = per_skill(A, B, ["same", "shifted"])
    pbar = (r1["rate_A"] + r1["rate_B"]) / 2
    assert abs(r1["n_star"] - 2 * pbar * (1 - pbar) * (1.96 / r1["delta"]) ** 2) < 2, r1
    assert r1["n_star"] < 200 and (r0["n_star"] is None or r0["n_star"] > 5000), (r0, r1)
    assert 0 < r1["eff"]["0.3"] < r1["eff"]["0.5"] < 1 and r1["n_star80"] > r1["n_star"]
    s = summarize([r0, r1], {"same": "T", "shifted": "S"})
    assert s["S"]["skills"] == 1 and s["S"]["share_n_star_le"]["500"] == 1.0 and s["T"]["share_n_star_le"]["500"] == 0.0
    print(f"自检通过：漏抽一半的技能 n* = {r1['n_star']}，没有偏移的技能 n* 很大；e(0.3) = {r1['eff']['0.3']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pair", choices=sorted(B_RUNS))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.pair:
        raise SystemExit("需要 --pair glm|4b")
    return run(a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

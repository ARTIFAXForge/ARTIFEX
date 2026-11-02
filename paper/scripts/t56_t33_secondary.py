# -*- coding: utf-8 -*-
"""T56 · T33 计划第五节登记的两项次要分析（结果只作补充，不改变 H1–H4 的判定）

按 artifacts/t33_analysis_plan.md 第五节：
  ① 按行业分别做：语料的 industry 字段（来源元数据，不依赖任何一把尺子），只做样本 ≥ 200 条的行业。每个行业用它的全部岗位，
     与主分析同一实现（t34 的 analyze：随机对半分 200 次，各办法、重抽 10%/30%/50%）和同一套 200 个冻结技能；另报配对检验（t34 的 paired）。
  ② 用生产门禁 diff_skill_profile（count-free-1.3 默认参数）重做 naive 和 remeasure：窗口大小、分割次数、种子同主分析，
     技能同样只给冻结的 200 个，只换检验的实现。门禁默认要求占比变化至少 10 个百分点，照默认参数用，不改。
两对尺子都做（计划改动 1：两对的结果都报告）：DeepSeek → 4B（pool_r1）、DeepSeek → GLM-5.3（glm53flash_pool）。
只分析一次，真跑要加 --final。输出 artifacts/t56_t33_secondary.{md,json}

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t56_t33_secondary.py --final
  python scripts/t56_t33_secondary.py --self-test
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


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t34 = _load("t34", "t34_pool_placebo.py")     # 读数、矩阵、analyze、paired：与主分析同一实现（也把后端源码放进 sys.path）
from artifex.evolution.pipeline import diff_skill_profile  # noqa: E402
from artifex.evolution.schema import JobSkillTimeline, SkillShare  # noqa: E402

PAIRS = {"4b": ("DeepSeek → 4B（蒸馏）", t34.B_RUN),
         "glm": ("DeepSeek → GLM-5.3（独立）", os.path.join(W, "data", "t33", "glm_pool", "glm53flash_pool.jsonl"))}
MIN_INDUSTRY = 200
MAIN = {"4b": "t33_results.json", "glm": "t33_results_glm.json"}     # 主分析的结果，只用来并排


def load(b_run: str, skills: list) -> tuple:
    docs = [json.loads(l) for l in io.open(t34.POOL, encoding="utf-8") if l.strip()]
    b = t34.b_readings(b_run)
    ids = [d["record_id"] for d in docs if d["record_id"] in b]
    industry = {d["record_id"]: d.get("industry") for d in docs}
    a = t34.archived_a(ids)
    return [industry[i] for i in ids], t34.matrix([a.get(i, set()) for i in ids], skills), t34.matrix([b[i] for i in ids], skills)


def by_industry(inds: list, A, B, skills: list, r: int = t34.R) -> dict:
    cnt = collections.Counter(inds)
    out = {}
    for name in sorted((k for k, v in cnt.items() if v >= MIN_INDUSTRY), key=lambda k: (-cnt[k], k)):
        rows = [j for j, x in enumerate(inds) if x == name]
        res = t34.analyze(A[rows], B[rows], sizes=(None,), r=r)
        out[name] = {"n": len(rows), "results": res[str(len(rows))], "paired": t34.paired(A[rows], B[rows], skills)}
    return out


def gate_count(early, recent, skills: list) -> int:
    """生产门禁在一对窗口上报出的变化数；输入是岗位 × 冻结技能的 0/1 矩阵（出现次数为 0 的技能不传，同 S13）。"""
    def shares(m):
        n = m.shape[0]
        return tuple(SkillShare(skill_id=s, name=s, posting_count=int(c), window_total=n)
                     for s, c in zip(skills, m.sum(axis=0)) if c)
    tl = JobSkillTimeline(job_id="pool", job_version_id="placebo", name="pool", field="pool",
                          early_skills=shares(early), recent_skills=shares(recent))
    return diff_skill_profile(tl).change_count


def gate_placebo(A, B, skills: list, sizes=t34.SIZES, r: int = t34.R, seed: int = t34.SEED) -> dict:
    rng = np.random.default_rng(seed)
    out = {}
    for size in sizes:
        n = A.shape[0] if size is None else size
        if n > A.shape[0]:
            continue
        got = {"naive": [], "remeasure": []}
        for _ in range(r):
            idx = rng.choice(A.shape[0], n, replace=False)
            perm = rng.permutation(n)
            w1, w2 = idx[perm[: n // 2]], idx[perm[n // 2:]]
            got["naive"].append(gate_count(A[w1], B[w2], skills))
            got["remeasure"].append(gate_count(B[w1], B[w2], skills))
        out[str(n)] = {m: {"share_splits_any": round(float(np.mean(np.array(v) > 0)), 4), "mean_false_changes": round(float(np.mean(v)), 3)}
                       for m, v in got.items()}
    return out


def write_md(o: dict, path: str) -> None:
    ok = o["controlled_threshold"]
    L = ["# T56 · T33 计划第五节的两项次要分析（只作补充，不改变 H1–H4 的判定）\n",
         f"> 由 `scripts/t56_t33_secondary.py` 生成，{o['meta']['run_at']}。按 `artifacts/t33_analysis_plan.md` 第五节，只分析这一次。"
         f"200 个冻结技能；每格随机对半分 {o['R']} 次；受控线 {ok}（同主分析）。\n",
         "## ① 按行业分别做（样本 ≥ 200 条的行业，每个行业用全部岗位）\n"]
    for key, p in o["pairs"].items():
        L += [f"### {p['title']}\n", "| 行业 | 条数 | naive | remeasure | bridge_reg 30% | bridge_reg 50% | 30% 时可检验 | 配对显著 / 检验 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for name, v in p["by_industry"].items():
            r3, r5 = v["results"]["0.3"], v["results"]["0.5"]
            L.append(f"| {name} | {v['n']} | {r3['naive']['share_splits_any']:.3f} | {r3['remeasure']['share_splits_any']:.3f} | "
                     f"{r3['bridge_reg']['share_splits_any']:.3f} | {r5['bridge_reg']['share_splits_any']:.3f} | {r3['testable_share']:.0%} | "
                     f"{v['paired']['significant']} / {v['paired']['skills_tested']} |")
        L.append("")
    L += ["表中是「至少报出一处假变化」的分割比例；naive、remeasure 不依赖重抽比例。\n",
          "## ② 生产门禁 diff_skill_profile（count-free-1.3 默认参数）重做 naive 和 remeasure\n",
          "门禁默认：占比变化至少 10 个百分点、z ≥ 1.96、BH 5%、要求某一窗占比 ≥ 15%（或从 ≤ 5% 涌现）。括号里是主分析（t34 的 z 检验 + BH）同一格的值。\n"]
    for key, p in o["pairs"].items():
        L += [f"### {p['title']}\n", "| 两窗合计 | naive：门禁（主分析） | 平均报出 | remeasure：门禁（主分析） | 平均报出 |", "|---:|---|---:|---|---:|"]
        for n, g in p["gate"].items():
            m = p["main"].get(n, {})
            L.append(f"| {int(n):,} | {g['naive']['share_splits_any']:.3f}（{m.get('naive', '—')}） | {g['naive']['mean_false_changes']} | "
                     f"{g['remeasure']['share_splits_any']:.3f}（{m.get('remeasure', '—')}） | {g['remeasure']['mean_false_changes']} |")
        L.append("")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    skills = json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"]
    o = {"R": t34.R, "seed": t34.SEED, "min_industry": MIN_INDUSTRY, "controlled_threshold": round(0.05 + 2 * (0.05 * 0.95 / t34.R) ** 0.5, 4),
         "pairs": {}}
    for key, (title, b_run) in PAIRS.items():
        inds, A, B = load(b_run, skills)
        main = json.load(io.open(os.path.join(paths.ARTIFACTS, MAIN[key]), encoding="utf-8"))["results"]
        o["pairs"][key] = {"title": title, "b_run": os.path.relpath(b_run, W), "n_docs": len(inds),
                           "by_industry": by_industry(inds, A, B, skills),
                           "gate": gate_placebo(A, B, skills),
                           "main": {n: {m: v["0.3"][m]["share_splits_any"] for m in ("naive", "remeasure")} for n, v in main.items()}}
        print(f"{title}：{len(inds)} 条，{len(o['pairs'][key]['by_industry'])} 个行业", flush=True)
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t56_t33_secondary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t56_t33_secondary.md"))
    print("已写出 artifacts/t56_t33_secondary.{md,json}")
    return 0


def self_test() -> int:
    rng = np.random.default_rng(5)
    n, k = 900, 40
    p = np.exp(rng.uniform(np.log(0.15), np.log(0.5), k))
    Y = (rng.random((n, k)) < p).astype(np.int8)
    A = (rng.random((n, k)) < np.where(Y == 1, 0.9, 0.02)).astype(np.int8)
    B = (rng.random((n, k)) < np.where(Y == 1, 0.4, 0.02)).astype(np.int8)       # B 漏得多：差别超过门禁的 10 个百分点
    skills = [f"s{j}" for j in range(k)]
    g = gate_placebo(A, B, skills, sizes=(None,), r=10, seed=1)[str(n)]
    assert g["naive"]["share_splits_any"] == 1.0, g
    assert g["remeasure"]["share_splits_any"] <= 0.2, g                            # 同一把尺子：门禁几乎不报
    assert gate_count(A[:300], A[:300], skills) == 0, "两窗完全相同时不应报变化"
    inds = ["x"] * 500 + ["y"] * 250 + ["z"] * 150
    bi = by_industry(inds, A, B, skills, r=10)
    assert list(bi) == ["x", "y"] and bi["x"]["n"] == 500 and bi["y"]["n"] == 250, list(bi)
    assert bi["x"]["results"]["0.3"]["naive"]["share_splits_any"] > 0.9 and bi["x"]["paired"]["significant"] > k / 2
    print("自检通过：门禁对差别大的两把尺子报变化、对同一把尺子几乎不报；按行业只取样本 ≥ 200 的，各行业单独分析")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--final", action="store_true", help="确认这是计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("加 --final 确认这是计划规定的那一次分析")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

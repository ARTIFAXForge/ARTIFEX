# -*- coding: utf-8 -*-
"""T34 · 真实数据上的跨模型安慰剂与桥接验证（按 artifacts/t33_analysis_plan.md 执行）

旧尺子 A = 语料里的 DeepSeek 抽取（只读存档）；新尺子 B = 本机 4B 在 T33 文档池上的抽取（pool_r1）。
把 B 已跑完的岗位随机对半分成两窗（真实变化为零），比较：
  naive（A 窗 1 vs B 窗 2）、remeasure（B vs B）、bridge_only / bridge_ppi / bridge_reg / ratio（窗 1 抽 10%/30%/50% 用 B 的读数）。
估计与检验直接复用 scripts/t32_bridge_sim.py（与仿真同一实现）；z 检验与 BH 是仓库的实现。

另按分析计划改动 1：同一批岗位上逐技能做 A 与 B 的配对 McNemar 精确检验（BH），量出换尺子让多少技能的抽取率显著变化；
并支持第二对尺子 B′ = GLM（t8_run_legacy.py 跑在文档池上的结果）。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t34_pool_placebo.py --freeze-skills   在 B 跑之前，只用 A 的存档读数定下检验的 200 个技能（写 data/t33/skills_top200.json）
  python scripts/t34_pool_placebo.py --self-test       用合成读数检验本脚本
  python scripts/t34_pool_placebo.py                   正式分析（B = 4B），写 artifacts/t33_results.{md,json}
  python scripts/t34_pool_placebo.py --b-run data/t33/glm_pool/glm53flash_pool.jsonl --tag t33_results_glm
                                                       第二对尺子（B′ = GLM），写 artifacts/t33_results_glm.{md,json}
  python scripts/t34_pool_placebo.py --t8-preview      探索性预览（不在预先登记的计划里）：T5/T8 那 300 条上，A = DeepSeek 存档、
                                                       B = GLM（data/t8/runs/glm53flash_r1.jsonl），同样的分析，写 artifacts/t33_t8_preview.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import io
import json
import math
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


def b_readings(path: str = B_RUN) -> dict:
    """4B 的行（t31）技能在 parsed 里；GLM 的行（t8_run_legacy）在 annotation 里。解析或抽取失败 = 没抽到技能，不剔除。"""
    out = {}
    for line in io.open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            break
        ann = r.get("parsed") if "parsed" in r else (r.get("annotation") if r.get("status") == "succeeded" else None)
        out[r["record_id"]] = names((ann or {}).get("skills"))
    return out


def binom_two_sided(k: int, n: int) -> float:
    """X ~ Bin(n, 1/2) 时 P(X ≤ k) 的两倍（McNemar 精确检验，k = 两种不一致里较少的那种），对数空间里算，n 上千也稳。"""
    if n == 0:
        return 1.0
    logs = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) - n * math.log(2) for i in range(k + 1)]
    top = max(logs)
    return min(1.0, 2 * math.exp(top) * sum(math.exp(v - top) for v in logs))


def paired(A: np.ndarray, B: np.ndarray, skills: list, min_total=10, q=0.05) -> dict:
    """同一批岗位上逐技能比较 A、B 的抽取率（配对 McNemar 精确检验，BH）：真实出现率相同，显著差异全来自换尺子。"""
    pv, rows = {}, []
    n = A.shape[0]
    for j, s in enumerate(skills):
        a, b = int(A[:, j].sum()), int(B[:, j].sum())
        if max(a, b) < min_total:
            continue
        only_a = int(((A[:, j] == 1) & (B[:, j] == 0)).sum())
        only_b = int(((A[:, j] == 0) & (B[:, j] == 1)).sum())
        p = binom_two_sided(min(only_a, only_b), only_a + only_b)
        pv[s] = p
        rows.append({"skill": s, "rate_A": round(a / n, 4), "rate_B": round(b / n, 4), "diff": round((b - a) / n, 4), "p": p})
    rej = t32.benjamini_hochberg_rejections(pv, false_discovery_rate=q)
    d = np.abs([r["diff"] for r in rows]) if rows else np.array([0.0])
    rows.sort(key=lambda r: r["p"])
    return {"n_docs": n, "skills_tested": len(rows), "significant": len(rej),
            "share_significant": round(len(rej) / len(rows), 3) if rows else None,
            "abs_diff_median": round(float(np.median(d)), 4), "abs_diff_p90": round(float(np.quantile(d, 0.9)), 4),
            "top": [{**r, "p": float(f"{r['p']:.3g}")} for r in rows[:12]]}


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
        # 真实数据没有金标准：method_z 的 gold_ppi 不用。两窗按各自的行数建，岗位数为奇数时两窗差一行
        Y1, Y2 = np.zeros_like(A1), np.zeros_like(B2)
        z, _ = t32.method_z(rng, A1, B1, B2, Y1, Y2, f, m_gold=2)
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
    if o.get("exploratory"):
        w("> ⚠️ **探索性预览，不在预先登记的分析计划里**：T5/T8 那 300 条上 A = DeepSeek 存档、B = GLM-5.3-Flash（r1），"
          "每窗约 150 条。正式结论以文档池上的分析为准。\n")
    w(f"> 由 `scripts/t34_pool_placebo.py` 按 `artifacts/t33_analysis_plan.md` 的口径生成。A = 语料里的 DeepSeek 存档，"
      f"B = `{o['b_run']}`。分析用 B 已跑完的 {o['n_done']:,} 条；检验 {o['n_skills']} 个技能（在 B 跑文档池之前用 A 的读数定下）；"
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
    if not o.get("exploratory"):                  # 判定只对文档池的正式分析有意义（预览只有一种窗口大小）
        w("## 判定（分析计划第四节）\n")
        for k, v in o["verdicts"].items():
            w(f"- {k}：{v}")
    pr = o.get("paired")
    if pr:
        w("\n## 同一批岗位上逐技能比较（分析计划改动 1 · 追加分析 A）\n")
        w(f"{pr['n_docs']:,} 条岗位、{pr['skills_tested']} 个技能（任一尺子至少出现 10 次）：**{pr['significant']} 个**的抽取率"
          f"显著不同（{pr['share_significant']:.0%}，配对 McNemar 精确检验，BH 5%）。抽取率之差的绝对值：中位数 "
          f"{pr['abs_diff_median']:.3f}，90 分位 {pr['abs_diff_p90']:.3f}。\n")
        w("| 技能 | A 的抽取率 | B 的抽取率 | 差 | p |")
        w("|---|---:|---:|---:|---:|")
        for r in pr["top"]:
            w(f"| {r['skill']} | {r['rate_A']:.1%} | {r['rate_B']:.1%} | {r['diff']:+.1%} | {r['p']} |")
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
    analyze(A[:41], B[:41], sizes=(None,), r=20, seed=2)          # 奇数份：对半分后两窗差一行（10-31 NYC 1,315 份时越界过）
    m = matrix([{"a", "b"}, {"c"}], ["a", "c"])
    assert m.tolist() == [[1, 0], [0, 1]]
    assert abs(binom_two_sided(0, 10) - 2 / 1024) < 1e-12 and binom_two_sided(5, 10) == 1.0 and binom_two_sided(0, 0) == 1.0
    pr = paired(A, B, [f"s{j}" for j in range(k)])
    assert pr["significant"] > k / 2, pr["significant"]                      # B 漏得多：同一批岗位上大多数技能都显著不同
    assert paired(A, A.copy(), [f"s{j}" for j in range(k)])["significant"] == 0
    print("自检通过：合成数据上直接比失控，同一把尺子与回归桥接受控；读数矩阵构造正确；配对精确检验对同一把尺子不报、对漏抽不同的尺子报。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze-skills", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--b-run", default=B_RUN, help="新尺子在文档池上的结果（默认 4B 的 pool_r1）")
    ap.add_argument("--tag", default="t33_results", help="输出文件名（artifacts/<tag>.{md,json}）")
    ap.add_argument("--t8-preview", action="store_true", help="探索性预览：T5/T8 的 300 条，A = DeepSeek，B = GLM r1")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.freeze_skills:
        return freeze_skills()
    frozen = json.load(io.open(SKILLS, encoding="utf-8"))
    skills = frozen["skills"]
    if a.t8_preview:
        a.b_run = os.path.join(W, "data", "t8", "runs", "glm53flash_r1.jsonl")
        a.tag = "t33_t8_preview"
        doc_ids = [json.loads(l)["record_id"] for l in io.open(os.path.join(W, "data", "t8", "T8_docs.jsonl"), encoding="utf-8") if l.strip()]
    else:
        doc_ids = pool_ids()
    b = b_readings(a.b_run)
    ids = [i for i in doc_ids if i in b]
    a_sets = archived_a(ids)
    A = matrix([a_sets.get(i, set()) for i in ids], skills)
    B = matrix([b[i] for i in ids], skills)
    sizes = tuple(s for s in SIZES if s is None or s <= len(ids))
    res = analyze(A, B, sizes=sizes)
    o = {"b_run": os.path.relpath(a.b_run, W), "n_done": len(ids), "n_skills": len(skills), "R": R, "seed": SEED,
         "exploratory": bool(a.t8_preview),
         "skills_sha256": frozen["sha256"], "results": res, "verdicts": verdicts(res), "paired": paired(A, B, skills)}
    json.dump(o, io.open(os.path.join(OUT, f"{a.tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, f"{a.tag}.md"))
    print(json.dumps(o["verdicts"], ensure_ascii=False), "| paired significant:", o["paired"]["significant"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

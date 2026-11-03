# -*- coding: utf-8 -*-
"""T60 · 英文补定义臂：Qwen2.5-7B → Qwen3-8B 读英文三份数据时写明「品格类算技能」，软技能的差距会不会变小

按 artifacts/t60_english_definition_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。数据在 data/english/runs/：
  原提示词（T55）：{ss,nyc,uj}_qwen25_7b_r1（A）、{ss,nyc,uj}_qwen3_8b_r1（B）
  补定义臂（T60）：{ss,nyc,uj}_qwen25_7b_def_r1、{ss,nyc,uj}_qwen3_8b_def_r1（t59_modelscope.py 第 B 组）
技能名和类别同 T47：t47.readings（norm_en）、t43.category_en。一条岗位带不带某一类记 1/0，Δ = B 的比例 − A 的比例。
四次运行都要读完全部岗位；只用四次都成功的岗位。

  - D1（主要）：三份合在一起，软技能差距 G = |Δ_social| + |Δ_character|；成立：G_def < G_orig，且 G_def − G_orig 的单侧 95% 上界 < 0。
    四次运行一起按岗位重抽 10,000 次、按数据集分层（numpy default_rng，seed 20261109），上界取 95% 分位数
  - D2：各数据集按 T47 E2（t47.e2：任一边 ≥ 10 次，McNemar 精确，BH 0.05）做补定义臂，在它自己两边都成功的岗位上；
    原提示词的数字取 artifacts/t47_e2_<data>_qwen.json（本脚本另用同一函数重算一遍核对）；成立：三份合计的显著比例
    低于原提示词，单侧 Fisher p < 0.05（t42.fisher_greater）
  - D3（操作检查）：三份合在一起，两个模型补定义后带 character 的比例都比原提示词高（点估计）
  - 只描述：每份数据的 G 和 social、character、computer、software 四类的 Δ；每个模型原提示词对补定义臂的逐条技能 Jaccard；
    补定义臂里各数据集显著的技能

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t60_english_definition.py --final
  python scripts/t60_english_definition.py --self-test        合成读数，不碰补定义臂的数据
输出：artifacts/t60_english_definition.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
import random
import statistics
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
EN = os.path.join(W, "data", "english")
DATA = ("ss", "nyc", "uj")
DOCS = {"ss": "skillspan_docs.jsonl", "nyc": "nycjobs_docs.jsonl", "uj": "usajobs_docs.jsonl"}
CATS4 = ("social", "character", "computer", "software")
B_BOOT, SEED = 10_000, 20261109


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t47 = _load("t47", "t47_english_pairs.py")    # readings、e2：T47 同一实现；也带进 t42、t43
t42, t43 = t47.t42, t47.t43


def labels(data: str) -> dict:
    return {"A_orig": f"{data}_qwen25_7b_r1", "B_orig": f"{data}_qwen3_8b_r1",
            "A_def": f"{data}_qwen25_7b_def_r1", "B_def": f"{data}_qwen3_8b_def_r1"}


def cats(skills: set) -> set:
    return {t43.category_en(s) for s in skills}


def soft_gap(ind: dict, x: str, idx=None) -> np.ndarray:
    """ind[run][cat] 是 0/1 向量；idx 是重抽的下标（B × n），没有就用全部。返回 |Δ_social| + |Δ_character|。"""
    def mean(v):
        return v.mean() if idx is None else v[idx].mean(axis=1)
    return sum(np.abs(mean(ind[f"B_{x}"][c]) - mean(ind[f"A_{x}"][c])) for c in ("social", "character"))


def analyze(sets: dict, orig_e2: dict) -> dict:
    """sets[data][run] = {岗位: 技能集合}（只含成功的）；orig_e2[data] = (显著, 检验) 取自 T55 的结果。"""
    per, pooled_ids = {}, []
    for d in DATA:
        s = sets[d]
        ids4 = sorted(set.intersection(*(set(v) for v in s.values())))
        pooled_ids += [(d, i) for i in ids4]
        dd = {}
        for x in ("orig", "def"):
            A = [cats(s[f"A_{x}"][i]) for i in ids4]
            B = [cats(s[f"B_{x}"][i]) for i in ids4]
            dd[x] = {c: round(sum(c in b for b in B) / len(ids4) - sum(c in a for a in A) / len(ids4), 4) for c in CATS4}
            dd[x]["G"] = round(abs(dd[x]["social"]) + abs(dd[x]["character"]), 4)
        def_ids = sorted(set(s["A_def"]) & set(s["B_def"]))
        e = t47.e2([s["A_def"][i] for i in def_ids], [s["B_def"][i] for i in def_ids])
        dd["n_docs_all_four"], dd["n_docs_def"] = len(ids4), len(def_ids)
        dd["def_e2"] = {"tested": e["skills_tested"], "significant": e["skills_significant"],
                        "significant_skills": [r for r in e["skills"] if r["significant"]], "categories": e["E_H8c"]["categories"]}
        dd["orig_e2"] = {"tested": orig_e2[d][1], "significant": orig_e2[d][0]}
        dd["jaccard_orig_vs_def"] = {}
        for m in "AB":
            jid = sorted(set(s[f"{m}_orig"]) & set(s[f"{m}_def"]))
            js = [len(s[f"{m}_orig"][i] & s[f"{m}_def"][i]) / len(s[f"{m}_orig"][i] | s[f"{m}_def"][i])
                  if s[f"{m}_orig"][i] | s[f"{m}_def"][i] else 1.0 for i in jid]
            dd["jaccard_orig_vs_def"][m] = round(statistics.fmean(js), 4) if js else None
        per[d] = dd
    # D1：三份合在一起，按数据集分层重抽
    ind = {run: {c: np.array([c in cats(sets[d][run][i]) for d, i in pooled_ids], float) for c in CATS4}
           for run in ("A_orig", "B_orig", "A_def", "B_def")}
    g_orig, g_def = float(soft_gap(ind, "orig")), float(soft_gap(ind, "def"))
    rng = np.random.default_rng(SEED)
    strata = [np.array([k for k, (d, _) in enumerate(pooled_ids) if d == dd]) for dd in DATA]
    idx = np.concatenate([s[rng.integers(0, len(s), size=(B_BOOT, len(s)))] for s in strata if len(s)], axis=1)
    change = soft_gap(ind, "def", idx) - soft_gap(ind, "orig", idx)
    upper = float(np.quantile(change, 0.95))
    d1 = {"n_docs": len(pooled_ids), "G_orig": round(g_orig, 4), "G_def": round(g_def, 4), "change": round(g_def - g_orig, 4),
          "upper95_one_sided": round(upper, 4), "bootstrap": {"B": B_BOOT, "seed": SEED, "stratified_by": "dataset"},
          "holds": bool(g_def < g_orig and upper < 0)}
    # D2：三份合计
    ko, no = sum(per[d]["orig_e2"]["significant"] for d in DATA), sum(per[d]["orig_e2"]["tested"] for d in DATA)
    kd, nd = sum(per[d]["def_e2"]["significant"] for d in DATA), sum(per[d]["def_e2"]["tested"] for d in DATA)
    p2 = t42.fisher_greater(ko, no, ko + kd, no + nd)
    d2 = {"orig_significant": ko, "orig_tested": no, "def_significant": kd, "def_tested": nd, "fisher_p_one_sided": float(f"{p2:.3g}"),
          "holds": bool(kd / max(nd, 1) < ko / max(no, 1) and p2 < 0.05)}
    # D3：操作检查
    rate = {run: round(float(ind[run]["character"].mean()), 4) for run in ind}
    d3 = {"character_rates": rate, "A_higher": rate["A_def"] > rate["A_orig"], "B_higher": rate["B_def"] > rate["B_orig"]}
    d3["holds"] = d3["A_higher"] and d3["B_higher"]
    return {"D1": d1, "D2": d2, "D3": d3, "per_data": per}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    d1, d2, d3 = o["D1"], o["D2"], o["D3"]
    name = {"ss": "SkillSpan", "nyc": "NYC Jobs", "uj": "USAJOBS"}
    L = ["# T60 · 英文补定义臂：Qwen2.5-7B → Qwen3-8B 写明「品格类算技能」以后的软技能差距\n",
         f"> 由 `scripts/t60_english_definition.py` 生成，{o['meta']['run_at']}。按 `artifacts/t60_english_definition_plan.md` 执行，只分析这一次。"
         f"A = Qwen2.5-7B-Instruct，B = Qwen3-8B；原提示词 = T55 的运行，补定义臂 = 英文提示 v1 多一句定义。三份合计四次都成功的岗位 "
         f"{d1['n_docs']:,} 份；两次机会都失败的：{json.dumps(o['failed'], ensure_ascii=False)}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| D1 软技能差距变小（主要；|Δ社交| + |Δ品格|，三份合计） | {d1['G_orig']:.3f} → {d1['G_def']:.3f}，变化 {d1['change']:+.3f}，"
         f"单侧 95% 上界 {d1['upper95_one_sided']:+.3f}（分层重抽 {d1['bootstrap']['B']:,} 次） | {yes(d1['holds'])} |",
         f"| D2 显著不同的技能变少（三份合计） | 补定义 {d2['def_significant']}/{d2['def_tested']}，原提示词 {d2['orig_significant']}/{d2['orig_tested']}；"
         f"单侧 Fisher p = {d2['fisher_p_one_sided']} | {yes(d2['holds'])} |",
         f"| D3 操作检查：两个模型带品格类的比例都变高 | A {d3['character_rates']['A_orig']:.3f} → {d3['character_rates']['A_def']:.3f}，"
         f"B {d3['character_rates']['B_orig']:.3f} → {d3['character_rates']['B_def']:.3f} | {yes(d3['holds'])} |"]
    if not d3["holds"]:
        L.append("\n**至少一个模型补定义后带品格类的比例没有变高**：按计划第四节，说明模型没有照定义判；D1、D2 照报，但要注明。")
    L += ["\n## 各数据集（只描述）\n", "| 数据 | 岗位 | 原 Δ社交 | 原 Δ品格 | 原 Δ电脑 | 原 Δ软件 | 原 G | 补 Δ社交 | 补 Δ品格 | 补 Δ电脑 | 补 Δ软件 | 补 G | 显著 原 → 补 | Jaccard A / B |",
          "|---|---:|" + "---:|" * 10 + "---|---|"]
    for d, v in o["per_data"].items():
        o_, f_ = v["orig"], v["def"]
        L.append(f"| {name[d]} | {v['n_docs_all_four']} | {o_['social']:+.3f} | {o_['character']:+.3f} | {o_['computer']:+.3f} | {o_['software']:+.3f} | "
                 f"{o_['G']:.3f} | {f_['social']:+.3f} | {f_['character']:+.3f} | {f_['computer']:+.3f} | {f_['software']:+.3f} | {f_['G']:.3f} | "
                 f"{v['orig_e2']['significant']}/{v['orig_e2']['tested']} → {v['def_e2']['significant']}/{v['def_e2']['tested']} | "
                 f"{v['jaccard_orig_vs_def']['A']} / {v['jaccard_orig_vs_def']['B']} |")
    for d, v in o["per_data"].items():
        L += [f"\n### 补定义臂里显著的技能（{name[d]}）\n", "| 技能 | 类别 | A | B | 差 | p |", "|---|---|---:|---:|---:|---:|"]
        L += [f"| {r['unit']} | {r['category']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} |"
              for r in v["def_e2"]["significant_skills"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    sets, failed, orig = {}, {}, {}
    for d in DATA:
        ids_all = [json.loads(l)["record_id"] for l in io.open(os.path.join(EN, DOCS[d]), encoding="utf-8") if l.strip()]
        sets[d] = {}
        for run_name, label in labels(d).items():
            ok, seen = t47.readings(label)
            if seen < len(ids_all):
                raise SystemExit(f"{label} 读了 {seen}，要 {len(ids_all)}：按计划四次运行都读完以后才分析一次")
            sets[d][run_name] = {i: ok[i] for i in ids_all if i in ok}
            failed[label] = seen - len(ok)
        art = json.load(io.open(os.path.join(paths.ARTIFACTS, f"t47_e2_{d}_qwen.json"), encoding="utf-8"))
        ids = sorted(set(sets[d]["A_orig"]) & set(sets[d]["B_orig"]))
        chk = t47.e2([sets[d]["A_orig"][i] for i in ids], [sets[d]["B_orig"][i] for i in ids])
        assert (chk["skills_significant"], chk["skills_tested"]) == (art["skills_significant"], art["skills_tested"]), \
            f"{d}：原提示词的 E2 要与 artifacts/t47_e2_{d}_qwen.json 一致"
        orig[d] = (art["skills_significant"], art["skills_tested"])
    o = analyze(sets, orig)
    o["failed"] = failed
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "labels": {d: labels(d) for d in DATA}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t60_english_definition.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t60_english_definition.md"))
    d1, d2, d3 = o["D1"], o["D2"], o["D3"]
    print(f"已写出 artifacts/t60_english_definition.{{md,json}}：D1 {d1['holds']}（G {d1['G_orig']} → {d1['G_def']}，上界 {d1['upper95_one_sided']:+.3f}），"
          f"D2 {d2['holds']}（{d2['def_significant']}/{d2['def_tested']} 对 {d2['orig_significant']}/{d2['orig_tested']}），D3 {d3['holds']}")
    return 0


def self_test() -> int:
    rng = random.Random(5)
    social, character = ["teamwork", "communication skills", "collaboration"], ["attention to detail", "time management", "organized"]
    tech = ["python", "excel", "sql"]
    assert all(t43.category_en(s) == "social" for s in social) and all(t43.category_en(s) == "character" for s in character)

    def make(n, soft_rate_a, soft_rate_b):
        A, B = {}, {}
        for i in range(n):
            base = {s for s in tech if rng.random() < 0.3}
            A[i] = base | {s for s in social + character if rng.random() < soft_rate_a}
            B[i] = base | {s for s in social + character if rng.random() < soft_rate_b}
        return A, B
    sets, orig = {}, {}
    for d, n in (("ss", 260), ("nyc", 900), ("uj", 700)):
        ao, bo = make(n, 0.15, 0.35)                      # 原提示词：新模型多抽软技能
        ad, bd = make(n, 0.40, 0.42)                      # 写明定义以后：两边都多抽，差距消失
        sets[d] = {"A_orig": ao, "B_orig": bo, "A_def": ad, "B_def": bd}
        ids = sorted(ao)
        e = t47.e2([ao[i] for i in ids], [bo[i] for i in ids])
        orig[d] = (e["skills_significant"], e["skills_tested"])
    o = analyze(sets, orig)
    assert o["D1"]["holds"] and o["D1"]["G_def"] < 0.1 < o["D1"]["G_orig"], o["D1"]
    assert o["D2"]["holds"] and o["D2"]["def_significant"] < o["D2"]["orig_significant"], o["D2"]
    assert o["D3"]["holds"], o["D3"]
    same = {d: {**v, "A_def": v["A_orig"], "B_def": v["B_orig"]} for d, v in sets.items()}
    o2 = analyze(same, orig)
    assert not o2["D1"]["holds"] and o2["D1"]["upper95_one_sided"] == 0 and not o2["D2"]["holds"] and not o2["D3"]["holds"]
    assert o2["per_data"]["nyc"]["jaccard_orig_vs_def"]["A"] == 1.0
    print("自检通过：写明定义后两边都多抽软技能、差距消失时 D1、D2、D3 成立；定义没起作用时三项都不成立；分层重抽与 T47 的 E2 同一实现")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        raise SystemExit("加 --final 确认这是计划规定的那一次分析")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""T54 · 补定义臂：提示词写明品格类算技能以后，同一家升级的差距会不会变小

按 artifacts/t54_definition_arm_plan.md 第三节执行，只分析一次，真跑必须加 --final。四次运行都在 T5 的 300 条上：
  原提示词（U1）：data/t8/runs/ 的 glm47flash_r1（A，旧）、glm53flash_r1（B，新）
  补定义臂：data/t8/def_runs/ 的 glm47flash_def_r1、glm53flash_def_r1（t8_run_legacy 1.6.0 --definition）
每条最多两次机会，两次都失败的不进配对，报条数。技能名、类别和检验都照 T46 的 U1：

  - D1（主要判定）：品格类的差距变小。口径同 U1b：t34.names 的技能名、t40 的类别，岗位提到品格类任一技能记 1，
    Δ = B 的比例 − A 的比例。在四次运行都成功的岗位上算 Δ_orig、Δ_def；四次运行一起按岗位重抽 10,000 次
    （numpy default_rng，种子 20261031），|Δ_def| − |Δ_orig| 的单侧 95% 上界取重抽分布的 95% 分位数。
    成立：|Δ_def| < |Δ_orig|，且上界 < 0。另报 Δ_def 本身是否仍显著（补定义臂两边都成功的岗位上，t42 h8() 的 H8c 那张表）
  - D2：显著不同的技能变少。口径同 U1a：T35 的技能名，任一把尺子出现 ≥ 10 次，配对 McNemar 精确检验，BH q = 0.05，
    补定义臂在自己两边都成功的岗位上。成立：显著比例低于 U1 的 10/36，单侧 Fisher p < 0.05（t42 的 fisher_greater）
  - D3（操作检查，只描述）：四次都成功的岗位上，两个模型在补定义臂里提到品格类的比例都不低于原提示词；
    B（GLM-5.3）没有变高时，D1、D2 按「定义没有起作用」解读
  - 只描述：社交类的 Δ；U1 里显著的技能在补定义臂里的比例；每个模型逐条的 Jaccard（原提示词对补定义臂，T35 技能名）；
    各次运行两次都失败的条数

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t54_definition_arm.py --final
  python scripts/t54_definition_arm.py --self-test        合成读数，不碰补定义臂的数据
输出：artifacts/t54_definition_arm.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import glob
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
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
DEF_RUNS = os.path.join(W, "data", "t8", "def_runs")
RUNS = {"A_orig": os.path.join(W, "data", "t8", "runs", "glm47flash_r1.jsonl"),
        "B_orig": os.path.join(W, "data", "t8", "runs", "glm53flash_r1.jsonl"),
        "A_def": os.path.join(DEF_RUNS, "glm47flash_def_r1.jsonl"),
        "B_def": os.path.join(DEF_RUNS, "glm53flash_def_r1.jsonl")}
U1_JSON = os.path.join(paths.ARTIFACTS, "t46_u1.json")
B_BOOT, SEED, MAX_TRIES = 10_000, 20261031, 2


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")   # full_paired：U1a 的口径；也带进 t35、t42、t17
t35, t42, t17 = t46.t35, t46.t42, t46.t17


def with_keys(rows: dict) -> dict:
    """补上 T35 的技能名，做法与 t17.load_predictions 相同。"""
    for r in rows.values():
        r["_skills"] = t17.skill_keys([s["name"] for s in r.get("skills") or [] if (s.get("name") or "").strip()])
    return rows


def load_run(path: str) -> tuple:
    """一次 T8 运行 → (成功的岗位 → 读数, 每条岗位的尝试次数)。读数的构造同 t17.load_predictions 的 T8 部分。"""
    rows, tries = {}, collections.Counter()
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            tries[r["record_id"]] += 1
            if r.get("status") == "succeeded":
                rows[r["record_id"]] = {"record_id": r["record_id"], **r["annotation"]}
    return with_keys(rows), tries


def failed_after_two(name: str, rows: dict, tries: dict, ids: list) -> int:
    """每条都要读过；没成功的要已经用满两次机会（计划第二节）。返回两次都失败的条数。"""
    unread = sum(1 for i in ids if not tries[i])
    short = sum(1 for i in ids if i not in rows and 0 < tries[i] < MAX_TRIES)
    if unread or short:
        raise SystemExit(f"{name}：{unread} 条还没读，{short} 条失败了还没用第二次机会：按计划补完以后才分析一次")
    return sum(1 for i in ids if i not in rows)


def cats(skills) -> set:
    """一条岗位上出现的类别，U1b（t42 h8() 的 H8c）的口径。"""
    return {t42.t40.category(k) for k in t42.t34.names(skills)}


def analyze(preds: dict, group_of: dict) -> dict:
    """preds：A_orig、B_orig、A_def、B_def → {岗位: 读数}，只含成功的岗位。"""
    ids_orig = sorted(set(preds["A_orig"]) & set(preds["B_orig"]))
    ids_def = sorted(set(preds["A_def"]) & set(preds["B_def"]))
    ids4 = sorted(set(ids_orig) & set(ids_def))
    keys = lambda run, ids: {i: preds[run][i]["_skills"] for i in ids}                     # noqa: E731
    names = lambda run, ids: [t42.t34.names(preds[run][i].get("skills")) for i in ids]     # noqa: E731

    # D2：U1a 的口径；U1 在原提示词两边都成功的岗位上，补定义臂在自己两边都成功的岗位上
    u1 = t46.full_paired(keys("A_orig", ids_orig), keys("B_orig", ids_orig), ids_orig)
    dp = t46.full_paired(keys("A_def", ids_def), keys("B_def", ids_def), ids_def)
    share_u1, share_def = u1["significant"] / max(u1["tested"], 1), dp["significant"] / max(dp["tested"], 1)
    p2 = t42.fisher_greater(u1["significant"], u1["tested"], u1["significant"] + dp["significant"], u1["tested"] + dp["tested"])
    d2 = {"u1_significant": u1["significant"], "u1_tested": u1["tested"], "def_significant": dp["significant"],
          "def_tested": dp["tested"], "n_docs_u1": len(ids_orig), "n_docs_def": len(ids_def),
          "fisher_p_one_sided": float(f"{p2:.3g}"), "holds": bool(share_def < share_u1 and p2 < 0.05)}

    # D1：四次都成功的岗位上，四次运行一起按岗位重抽
    ind = {c: {run: np.array([c in cats(preds[run][i].get("skills")) for i in ids4], float) for run in preds}
           for c in ("character", "social")}
    ch = ind["character"]
    gap = lambda v, x: float(v[f"B_{x}"].mean() - v[f"A_{x}"].mean())                      # noqa: E731
    g_orig, g_def = gap(ch, "orig"), gap(ch, "def")
    idx = np.random.default_rng(SEED).integers(0, len(ids4), size=(B_BOOT, len(ids4)))
    bm = {run: v[idx].mean(axis=1) for run, v in ch.items()}
    change = np.abs(bm["B_def"] - bm["A_def"]) - np.abs(bm["B_orig"] - bm["A_orig"])
    upper = float(np.quantile(change, 0.95))
    h8_orig = t42.h8(names("A_orig", ids4), names("B_orig", ids4), group_of)
    h8_def = t42.h8(names("A_def", ids_def), names("B_def", ids_def), group_of)
    row = lambda h, c: next((r for r in h["H8c"]["categories"] if r["unit"] == c), None)   # noqa: E731
    r = row(h8_orig, "character")
    assert r is not None and (r["rate_A"], r["rate_B"]) == (round(float(ch["A_orig"].mean()), 4),
                                                            round(float(ch["B_orig"].mean()), 4)), "逐条的品格类指标要与 h8() 一致"
    rd = row(h8_def, "character")
    d1 = {"n_docs": len(ids4), "delta_orig": round(g_orig, 4), "delta_def": round(g_def, 4),
          "abs_change": round(abs(g_def) - abs(g_orig), 4), "upper95_one_sided": round(upper, 4),
          "bootstrap": {"B": B_BOOT, "seed": SEED, "rng": "numpy default_rng, integers(0, n, (B, n))"},
          "holds": bool(abs(g_def) < abs(g_orig) and upper < 0),
          "def_gap_itself": None if rd is None else {"n_docs": len(ids_def), **{k: rd[k] for k in ("rate_A", "rate_B", "diff", "p", "significant")}}}

    # D3：操作检查
    m = {run: round(float(v.mean()), 4) for run, v in ch.items()}
    d3 = {"rates": m, "glm47_not_lower": m["A_def"] >= m["A_orig"], "glm53_higher": m["B_def"] > m["B_orig"],
          "both_not_lower": m["A_def"] >= m["A_orig"] and m["B_def"] >= m["B_orig"]}

    # 只描述
    so, drow = ind["social"], {x["skill"]: x for x in dp["rows"]}
    rate = lambda run, k: round(sum(k in preds[run][i]["_skills"] for i in ids_def) / max(len(ids_def), 1), 3)   # noqa: E731
    desc = {"social": {"delta_orig": round(gap(so, "orig"), 4), "delta_def": round(gap(so, "def"), 4)},
            "u1_significant_skills": [{"skill": x["skill"], "u1_rate_a": x["rate_a"], "u1_rate_b": x["rate_b"],
                                       "def_rate_a": rate("A_def", x["skill"]), "def_rate_b": rate("B_def", x["skill"]),
                                       "def_p": drow[x["skill"]]["p"] if x["skill"] in drow else None,
                                       "def_significant": bool(x["skill"] in drow and drow[x["skill"]]["significant"])}
                                      for x in u1["rows"] if x["significant"]],
            "jaccard_orig_vs_def": {}, "h8c_orig": h8_orig["H8c"]["categories"], "h8c_def": h8_def["H8c"]["categories"],
            "def_paired": dp["rows"]}
    for model in ("A", "B"):
        jid = sorted(set(preds[f"{model}_orig"]) & set(preds[f"{model}_def"]))
        js = [t35.jaccard(preds[f"{model}_orig"][i]["_skills"], preds[f"{model}_def"][i]["_skills"]) for i in jid]
        desc["jaccard_orig_vs_def"][model] = {"n_docs": len(jid), "mean": round(statistics.fmean(js), 4) if js else None,
                                              "median": round(statistics.median(js), 4) if js else None}
    return {"n_docs": {"u1": len(ids_orig), "def": len(ids_def), "all_four": len(ids4)}, "D1": d1, "D2": d2, "D3": d3,
            "descriptive": desc}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    d1, d2, d3, ds, g = o["D1"], o["D2"], o["D3"], o["descriptive"], o["D1"]["def_gap_itself"]
    model = {"A": "GLM-4.7", "B": "GLM-5.3"}
    L = ["# T54 · 补定义臂：写明品格类算技能以后，同一家升级的差距\n",
         f"> 由 `scripts/t54_definition_arm.py` 生成，{o['meta']['run_at']}。按 `artifacts/t54_definition_arm_plan.md` 执行，只分析这一次。"
         "A = GLM-4.7-Flash，B = GLM-5.3-Flash；原提示词 = U1 的两次运行，补定义臂 = 7 月提示词多一句定义。"
         f"四次都成功的岗位 {o['n_docs']['all_four']} 条（原提示词两边都成功 {o['n_docs']['u1']} 条，补定义臂 {o['n_docs']['def']} 条）；"
         f"两次机会都失败的：{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| D1 品格类的差距变小（主要判定） | Δ_orig {d1['delta_orig']:+.3f} → Δ_def {d1['delta_def']:+.3f}；差距的绝对值变化 "
         f"{d1['abs_change']:+.3f}，单侧 95% 上界 {d1['upper95_one_sided']:+.3f}（按岗位重抽 {d1['bootstrap']['B']:,} 次） | {yes(d1['holds'])} |",
         f"| D2 显著不同的技能变少 | 补定义臂 {d2['def_significant']}/{d2['def_tested']}，U1 {d2['u1_significant']}/{d2['u1_tested']}；"
         f"单侧 Fisher p = {d2['fisher_p_one_sided']} | {yes(d2['holds'])} |",
         f"| D3 操作检查（只描述）：品格类比例都不低于原提示词 | A {d3['rates']['A_orig']:.3f} → {d3['rates']['A_def']:.3f}，"
         f"B {d3['rates']['B_orig']:.3f} → {d3['rates']['B_def']:.3f}；B 变高：{yes(d3['glm53_higher'])} | {yes(d3['both_not_lower'])} |"]
    if not d3["glm53_higher"]:
        L.append("\n**GLM-5.3 在补定义臂里提到品格类的比例没有变高**：按计划第三节，D1、D2 按「定义没有起作用」解读，"
                 "不能当成对「要靠判断」解释的检验。")
    if g:
        L.append(f"\n补定义臂里品格类的差本身（{g['n_docs']} 条，U1b 的检验）：A {g['rate_A']:.3f}、B {g['rate_B']:.3f}，"
                 f"差 {g['diff']:+.3f}，p = {g['p']}，BH 显著：{yes(g['significant'])}。")
    L += ["\n## 只描述\n",
          f"- 社交类的 Δ：原提示词 {ds['social']['delta_orig']:+.3f}，补定义臂 {ds['social']['delta_def']:+.3f}（四次都成功的岗位）",
          "- 每个模型逐条的 Jaccard（原提示词对补定义臂，T35 技能名）：" + "；".join(
              f"{model[k]} 平均 {v['mean']}、中位数 {v['median']}（{v['n_docs']} 条）" for k, v in ds["jaccard_orig_vs_def"].items()),
          "\n### U1 里显著的技能在补定义臂里（T35 口径）\n",
          "| 技能 | U1 A | U1 B | 补定义 A | 补定义 B | 补定义 p | 补定义显著 |", "|---|---:|---:|---:|---:|---:|---|"]
    L += [f"| {r['skill']} | {r['u1_rate_a']:.3f} | {r['u1_rate_b']:.3f} | {r['def_rate_a']:.3f} | {r['def_rate_b']:.3f} | "
          f"{'—' if r['def_p'] is None else r['def_p']} | {yes(r['def_significant'])} |" for r in ds["u1_significant_skills"]]
    for title, key in (("原提示词，四次都成功的岗位", "h8c_orig"), ("补定义臂，两边都成功的岗位", "h8c_def")):
        L += [f"\n### 类别层（{title}）\n", "| 类别 | A | B | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
        L += [f"| {r['unit']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} | {yes(r['significant'])} |"
              for r in ds[key]]
    L += ["\n### 补定义臂里显著的技能（T35 口径）\n", "| 技能 | A | B | p |", "|---|---:|---:|---:|"]
    L += [f"| {r['skill']} | {r['rate_a']:.3f} | {r['rate_b']:.3f} | {r['p']} |" for r in ds["def_paired"] if r["significant"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    if glob.glob(os.path.join(DEF_RUNS, "glm47flash_def_r1.s*of*.jsonl")):
        raise SystemExit("glm47flash_def_r1 还有没合并的分份结果：先跑 t8_run_legacy.py --merge-shards")
    ids = [json.loads(l)["record_id"] for l in io.open(DOCS, encoding="utf-8") if l.strip()]
    preds, failed = {}, {}
    for run_name, p in RUNS.items():
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划四次运行都跑完以后才分析一次")
        rows, tries = load_run(p)
        failed[run_name] = failed_after_two(run_name, rows, tries, ids)
        preds[run_name] = {i: rows[i] for i in ids if i in rows}
    ref = t17.load_predictions()                     # 原提示词两次运行的读数要与 U1 当时用的完全相同
    for run_name in ("A_orig", "B_orig"):
        old = ref["T8_" + os.path.basename(RUNS[run_name])[:-6]]
        assert {i: old[i]["_skills"] for i in ids if i in old} == {i: r["_skills"] for i, r in preds[run_name].items()}, run_name
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    o = analyze(preds, group_of)
    u1 = json.load(io.open(U1_JSON, encoding="utf-8"))
    assert (o["D2"]["u1_significant"], o["D2"]["u1_tested"]) == (u1["test_a"]["significant"], u1["test_a"]["tested"]), \
        "U1a 要与 artifacts/t46_u1.json 一致"
    o["D1"]["delta_orig_u1_all"] = next(r["diff"] for r in u1["h8"]["H8c"]["categories"] if r["unit"] == "character")
    o["failed"] = failed
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "runs": {k: os.path.relpath(v, W) for k, v in RUNS.items()}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t54_definition_arm.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t54_definition_arm.md"))
    d1, d2, d3 = o["D1"], o["D2"], o["D3"]
    print(f"已写出 artifacts/t54_definition_arm.{{md,json}}：D1 {d1['holds']}（Δ {d1['delta_orig']:+.3f} → {d1['delta_def']:+.3f}，"
          f"上界 {d1['upper95_one_sided']:+.3f}），D2 {d2['holds']}（{d2['def_significant']}/{d2['def_tested']} 对 U1 "
          f"{d2['u1_significant']}/{d2['u1_tested']}，p = {d2['fisher_p_one_sided']}），D3 GLM-5.3 变高 {d3['glm53_higher']}")
    return 0


def self_test() -> int:
    rng = random.Random(1)
    ids = [f"d{i}" for i in range(300)]
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    chars = [k for k in group_of if t42.t40.category(k) == "character"][:6]
    tech = [k for k, g in group_of.items() if g == "T" and t42.t40.category(k) != "character"][:6]
    assert len(chars) == len(tech) == 6
    base = {i: [n for n in chars + tech if rng.random() < 0.2] for i in ids}
    drop = {i: {n for n in chars if rng.random() < 0.6} for i in ids}
    mk = lambda f: with_keys({i: {"record_id": i, "skills": [{"name": n} for n in f(i)]} for i in ids})   # noqa: E731
    works = {"A_orig": mk(lambda i: base[i]), "B_orig": mk(lambda i: [n for n in base[i] if n not in drop[i]]),   # 原提示词：B 少抽六成品格类
             "A_def": mk(lambda i: base[i]), "B_def": mk(lambda i: base[i])}                                     # 写明定义以后：B 不再少抽
    o = analyze(works, group_of)
    assert o["D1"]["holds"] and o["D1"]["delta_def"] == 0 and o["D1"]["delta_orig"] < -0.1, o["D1"]
    assert o["D2"]["holds"] and o["D2"]["def_significant"] == 0 and o["D2"]["u1_significant"] > 0, o["D2"]
    assert o["D3"]["glm53_higher"] and o["D3"]["both_not_lower"], o["D3"]
    assert o["descriptive"]["u1_significant_skills"] and not any(r["def_significant"] for r in o["descriptive"]["u1_significant_skills"])
    same = {**works, "A_def": works["A_orig"], "B_def": works["B_orig"]}              # 定义没起作用：与原提示词一样
    o2 = analyze(same, group_of)
    assert not o2["D1"]["holds"] and o2["D1"]["upper95_one_sided"] >= 0 and not o2["D2"]["holds"] and not o2["D3"]["glm53_higher"]
    assert o2["descriptive"]["jaccard_orig_vs_def"]["B"]["mean"] == 1.0
    rows = {i: works["A_def"][i] for i in ids[1:]}                                     # 一条两次都失败：不进配对，D1 在 299 条上算
    assert failed_after_two("x", rows, collections.Counter({**{i: 1 for i in ids[1:]}, ids[0]: 2}), ids) == 1
    try:
        failed_after_two("x", rows, collections.Counter({i: 1 for i in ids}), ids)
        raise AssertionError("只用了一次机会的失败条目应当被挡住")
    except SystemExit:
        pass
    assert analyze({**works, "A_def": rows}, group_of)["n_docs"] == {"u1": 300, "def": 299, "all_four": 299}
    print("自检通过：写明定义后差距消失时 D1、D2 成立、D3 看到 GLM-5.3 变高；定义没起作用时三项都不成立；"
          "只失败过一次的条目会被挡住，两次都失败的不进配对")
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

# -*- coding: utf-8 -*-
"""T46 · T5 那 300 条上的另外两种换尺子：U1 同一家升级、U2 同名重跑

  U1：GLM-4.7-Flash → GLM-5.3-Flash（r1），按 artifacts/t43_generality_plan.md 第四节
  U2：7 月语料里的 deepseek-v4-flash → 现在用同一个名字调用（dsv4flash_samename_r1），按同一计划的改动 2
每组只分析一次，真跑必须加 --final；两边的运行都要读完全部 300 条（失败的条目照 T35 的做法不进配对）。

  - U1a / U2a：逐技能配对 McNemar 精确检验（任一把尺子出现 ≥ 10 次，BH q = 0.05），技能名用 T35 的口径（T17 的
    skill_keys）。判定「造出了假变化」：显著个数 > 0，且显著比例高于同模型重跑（GLM-5.3 r1 对 r2）的（单侧 Fisher，α = 0.05）
  - U1b / U2b：H8 三项，规则同 T33 改动 4、6（t42 的 h8()）；技能名用文档池的口径（t34.names），与冻结的 200 个技能名单一致
  - U2c（次要）：H9，用 T33 改动 8 冻结的照抄率（t44 的 h9()）
  - 只描述：同一批岗位上换厂商（DeepSeek → GLM-5.3 r1）、蒸馏（DeepSeek → 4B）两对的显著个数并排；
    U2 另报接口报的模型名、带思考内容的比例、token 用量，与 7 月存档对比
  - U2 的附带一轮（改动 2，有条件，只描述）：--pair u2n 用同样的口径比 7 月存档和同名关思考（dsv4flash_samename_nothink_r1），
    另报「同名关思考 → 同名默认」一对（同一个模型，只差思考），用来分开「换了权重」和「默认开了思考」两件事

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t46_t5_pairs.py --pair u1 --final
  python scripts/t46_t5_pairs.py --pair u2 --final
  python scripts/t46_t5_pairs.py --pair u2n --final   U2 的附带一轮，只描述
  python scripts/t46_t5_pairs.py --self-test        合成读数，不碰真实数据
输出：artifacts/t46_<pair>.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import importlib.util
import io
import json
import os
import random
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
RUNS = os.path.join(W, "data", "t8", "runs")
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t35 = _load("t35", "t35_instruments.py")     # 也带进 t17（读预测、skill_keys）
t42 = _load("t42", "t42_h8_soft_skills.py")  # h8()、fisher_greater、t34.names
t44 = _load("t44", "t44_anchoring.py")       # h9()、冻结的照抄率
t17 = t35.t17

TEACHER = "teacher_deepseek-v4-flash_prompt1.2.0"
PAIRS = {
    "u1": ("T8_glm47flash_r1", "T8_glm53flash_r1", "U1 同一家升级：GLM-4.7-Flash → GLM-5.3-Flash"),
    "u2": (TEACHER, "T8_dsv4flash_samename_r1", "U2 同名重跑：7 月的 deepseek-v4-flash → 现在用同一个名字调用"),
    "u2n": (TEACHER, "T8_dsv4flash_samename_nothink_r1", "U2 的附带一轮（只描述）：7 月的 deepseek-v4-flash → 同一个名字、关思考"),
}
BASELINE = ("T8_glm53flash_r1", "T8_glm53flash_r2")
CONTEXT = {"换厂商：DeepSeek → GLM-5.3 r1": (TEACHER, "T8_glm53flash_r1"),
           "蒸馏：DeepSeek → 4B": (TEACHER, "4b_ckpt2100_T5_r1")}
CONTEXT_U2N = {"只差思考：同名关思考 → 同名默认（开思考）": ("T8_dsv4flash_samename_nothink_r1", "T8_dsv4flash_samename_r1")}


def attempted(name: str) -> int:
    """T8 运行文件里出现过的岗位数（成功、失败都算），用来判断这次运行读完了没有。"""
    if not name.startswith("T8_"):
        return 10 ** 9                         # 存档和 4B 早就齐了
    p = os.path.join(RUNS, name[3:] + ".jsonl")
    if not os.path.exists(p):
        return 0
    return len({json.loads(l)["record_id"] for l in io.open(p, encoding="utf-8") if l.strip()})


def full_paired(x: dict, y: dict, ids: list) -> dict:
    """T35 的逐技能配对检验，同一口径、同一阈值，但列出全部技能和是否显著。"""
    from artifex.evolution.pipeline import benjamini_hochberg_rejections
    rows, pv = [], {}
    for k in sorted({k for i in ids for k in x[i] | y[i]}):
        a, b = sum(k in x[i] for i in ids), sum(k in y[i] for i in ids)
        if max(a, b) < t35.MIN_EVENTS:
            continue
        pv[k] = t35.mcnemar_exact(sum(k in x[i] and k not in y[i] for i in ids), sum(k in y[i] and k not in x[i] for i in ids))
        rows.append({"skill": k, "rate_a": round(a / len(ids), 3), "rate_b": round(b / len(ids), 3)})
    rej = set(benjamini_hochberg_rejections(pv, false_discovery_rate=0.05))
    for r in rows:
        r["p"], r["significant"] = float(f"{pv[r['skill']]:.3g}"), r["skill"] in rej
    rows.sort(key=lambda r: r["p"])
    return {"n_docs": len(ids), "tested": len(rows), "significant": len(rej), "rows": rows}


def keys_of(preds: dict, name: str, ids: list) -> dict:
    return {i: preds[name][i]["_skills"] for i in ids}


def served_summary(ids: list, name: str = "T8_dsv4flash_samename_r1") -> dict:
    """U2 只描述：现在的回复（接口报的模型名、思考内容、token）与 7 月存档的同项。"""
    now = [json.loads(l) for l in io.open(os.path.join(RUNS, name[3:] + ".jsonl"), encoding="utf-8") if l.strip()]
    now = [r for r in now if r.get("status") == "succeeded" and r["record_id"] in set(ids)]
    july = {}
    for line in io.open(paths.external("corpus"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("record_id") in set(ids) and r.get("model_name") == "deepseek-v4-flash":
            july[r["record_id"]] = r
    kinds = collections.Counter(tuple(r.get("part_kinds") or []) for r in now)
    med = lambda xs: float(statistics.median(xs)) if xs else None   # noqa: E731
    return {"served_model": dict(collections.Counter(r.get("served_model") for r in now)),
            "now_part_kinds": {" + ".join(k): v for k, v in kinds.most_common()},
            "now_with_thinking": sum("thinking" in (r.get("part_kinds") or []) for r in now), "now_n": len(now),
            "now_median_input": med([r["input_tokens"] for r in now]), "now_median_output": med([r["output_tokens"] for r in now]),
            "now_median_reasoning": med([r.get("reasoning_tokens") or 0 for r in now]),
            "july_median_input": med([r["input_tokens"] for r in july.values()]),
            "july_median_output": med([r["output_tokens"] for r in july.values()]),
            "july_part_kinds": {" + ".join(k): v for k, v in collections.Counter(
                tuple(p.get("part_kind") for p in (r.get("raw_model_output") or {}).get("parts", [])) for r in july.values()).most_common()}}


def analyze(pair: str, preds: dict, group_of: dict, rates: dict | None) -> dict:
    a, b, title = PAIRS[pair]
    ids = sorted(set(preds[a]) & set(preds[b]))
    main = full_paired(keys_of(preds, a, ids), keys_of(preds, b, ids), ids)
    bids = sorted(set(preds[BASELINE[0]]) & set(preds[BASELINE[1]]))
    base = full_paired(keys_of(preds, BASELINE[0], bids), keys_of(preds, BASELINE[1], bids), bids)
    p = t42.fisher_greater(main["significant"], main["tested"], main["significant"] + base["significant"],
                           main["tested"] + base["tested"])
    share, bshare = main["significant"] / max(main["tested"], 1), base["significant"] / max(base["tested"], 1)
    o = {"pair": pair, "title": title, "a": a, "b": b, "n_docs": len(ids),
         "test_a": {"significant": main["significant"], "tested": main["tested"], "baseline_significant": base["significant"],
                    "baseline_tested": base["tested"], "fisher_p_one_sided": float(f"{p:.3g}"),
                    "holds": bool(main["significant"] > 0 and share > bshare and p < 0.05)},
         "paired": main["rows"]}
    A = [t42.t34.names(preds[a][i].get("skills")) for i in ids]
    B = [t42.t34.names(preds[b][i].get("skills")) for i in ids]
    o["h8"] = t42.h8(A, B, group_of)
    if rates is not None:
        o["h9"] = t44.h9(A, B, rates, random.Random(t44.SEED))
    o["context"] = {}
    for label, (x, y) in {**CONTEXT, **(CONTEXT_U2N if pair == "u2n" else {})}.items():
        if x in preds and y in preds:
            cid = sorted(set(preds[x]) & set(preds[y]))
            r = full_paired(keys_of(preds, x, cid), keys_of(preds, y, cid), cid)
            o["context"][label] = {"significant": r["significant"], "tested": r["tested"], "n_docs": len(cid)}
    return o


def write_md(o: dict, path: str) -> None:
    ta, h8 = o["test_a"], o["h8"]
    yes = lambda v: "是" if v else "否"   # noqa: E731
    p = o["pair"].upper()
    L = [f"# T46 · {o['title']}\n",
         f"> 由 `scripts/t46_t5_pairs.py` 生成，{o['meta']['run_at']}。按 `artifacts/t43_generality_plan.md` 执行，只分析这一次。"
         f"A = `{o['a']}`，B = `{o['b']}`，两边都成功的岗位 {o['n_docs']} 条。\n"
         + ("\n> 这一轮按改动 2 只描述：下表的「成立」只是照 U2 的口径算出来，不作判定。\n" if o["pair"] == "u2n" else ""),
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| {p}a 换尺子造出假变化 | {ta['significant']}/{ta['tested']} 个技能显著；同模型重跑 {ta['baseline_significant']}/"
         f"{ta['baseline_tested']}；单侧 Fisher p = {ta['fisher_p_one_sided']} | {yes(ta['holds'])} |",
         f"| {p}b H8a 读数相关 S 低于 T | S {h8['H8a']['rho_median_S']}（{h8['H8a']['n_S']} 个）对 T {h8['H8a']['rho_median_T']}"
         f"（{h8['H8a']['n_T']} 个），p = {h8['H8a']['p_one_sided']} | {yes(h8['H8a']['holds'])} |",
         f"| {p}b H8b 显著比例 S 高于 T | S {h8['H8b']['significant_S']}/{h8['H8b']['tested_S']} 对 T {h8['H8b']['significant_T']}/"
         f"{h8['H8b']['tested_T']}，p = {h8['H8b']['p_one_sided']} | {yes(h8['H8b']['holds'])} |",
         f"| {p}b H8c 类别层只有软技能类别明显移动（主要判定） | 见下表 | {yes(h8['H8c']['holds'])} |"]
    if "h9" in o and "holds" in o["h9"]:
        L.append(f"| U2c H9 照抄率预测稳定（次要） | Spearman {o['h9']['spearman_verbatim_rho']}，p = {o['h9']['p_one_sided']}"
                 f"（{o['h9']['skills']} 个技能） | {yes(o['h9']['holds'])} |")
    L += ["\n300 条的功效有限：H8a、H8b 不成立不能当反证（计划第四节）。\n", "## 同一批岗位上的几对尺子（只描述）\n",
          "| 这一对 | 显著 / 检验的技能 |", "|---|---:|", f"| {o['title']} | {ta['significant']} / {ta['tested']} |",
          f"| 同模型重跑：GLM-5.3 r1 → r2 | {ta['baseline_significant']} / {ta['baseline_tested']} |"]
    L += [f"| {k} | {v['significant']} / {v['tested']} |" for k, v in o["context"].items()]
    L += ["\n## 类别层（H8c）\n", "| 类别 | A | B | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {r['unit']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} | {yes(r['significant'])} |"
          for r in h8["H8c"]["categories"]]
    L += ["\n## 显著的技能（T35 口径）\n", "| 技能 | A | B | p |", "|---|---:|---:|---:|"]
    L += [f"| {r['skill']} | {r['rate_a']:.3f} | {r['rate_b']:.3f} | {r['p']} |" for r in o["paired"] if r["significant"]]
    if "served" in o:
        s = o["served"]
        L += ["\n## 同名重跑的回复（只描述）\n",
              f"- 接口报的模型名：{s['served_model']}；带思考内容的回复 {s['now_with_thinking']}/{s['now_n']}",
              f"- 回复各部分：现在 {s['now_part_kinds']}；7 月 {s['july_part_kinds']}",
              f"- token 中位数：现在输入 {s['now_median_input']}、输出 {s['now_median_output']}（其中思考 {s['now_median_reasoning']}）；"
              f"7 月输入 {s['july_median_input']}、输出 {s['july_median_output']}"]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run(pair: str) -> int:
    a, b, _ = PAIRS[pair]
    need = sum(1 for l in io.open(DOCS, encoding="utf-8") if l.strip())
    short = [n for n in (a, b) if attempted(n) < need]
    if short:
        raise SystemExit(f"{short} 还没读完 {need} 条：按计划每组在两边都跑完后才分析一次")
    preds = t17.load_predictions()
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    rates = json.load(io.open(t44.ANCHOR, encoding="utf-8"))["skills"] if pair in ("u2", "u2n") else None
    o = analyze(pair, preds, group_of, rates)
    if pair in ("u2", "u2n"):
        o["served"] = served_summary(sorted(set(preds[a]) & set(preds[b])), b)
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t46_{pair}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t46_{pair}.md"))
    print(f"已写出 artifacts/t46_{pair}.{{md,json}}：{pair.upper()}a {o['test_a']['holds']}（{o['test_a']['significant']}/"
          f"{o['test_a']['tested']}），H8a {o['h8']['H8a']['holds']}，H8b {o['h8']['H8b']['holds']}，H8c {o['h8']['H8c']['holds']}"
          + (f"，H9 {o['h9'].get('holds')}" if "h9" in o else ""))
    return 0


def self_test() -> int:
    rng = random.Random(1)
    ids = [f"d{i}" for i in range(300)]
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    soft = [k for k, g in group_of.items() if g == "S"][:8]
    tech = [k for k, g in group_of.items() if g == "T"][:8]
    base = {}
    for i in ids:
        names = [n for n in soft + tech if rng.random() < 0.2]
        base[i] = {"skills": [{"name": n} for n in names], "_skills": set(names)}
    drop = {i: {n for n in soft if rng.random() < 0.6} for i in ids}                 # 换尺子：软技能少抽六成，技术技能不动
    preds = {"T8_glm53flash_r1": base, "T8_glm53flash_r2": base,                     # 同模型重跑：完全相同，0 个显著
             "T8_glm47flash_r1": {i: {"skills": [s for s in v["skills"] if s["name"] not in drop[i]],
                                      "_skills": v["_skills"] - drop[i]} for i, v in base.items()}}
    o = analyze("u1", preds, group_of, None)
    assert o["test_a"]["holds"] and o["test_a"]["baseline_significant"] == 0, o["test_a"]
    sig = {r["skill"] for r in o["paired"] if r["significant"]}
    assert set(soft) <= sig and not sig & set(tech), sig
    assert o["context"] == {}, "没有存档和 4B 时不报对照"
    assert attempted("teacher_x") > 300 and attempted("T8_no_such_run_for_self_test") == 0
    print("自检通过：植入的软技能偏移被检出、技术技能不报，同模型重跑 0 个显著时判定成立；未读完的运行会被挡住")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pair", choices=sorted(PAIRS))
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.pair and a.final):
        raise SystemExit("需要 --pair，并加 --final 确认这是计划规定的那一次分析")
    return run(a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""T58 · 流程升级臂：同一个 GLM-5.3，7 月流程（r1）对团队现行流程（head_r1），同一批岗位的读数变了多少

按 artifacts/t58_pipeline_switch_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。都在 T5 的 300 条上：
  旧：data/t8/runs/glm53flash_r1（7 月流程 f00a493，t8_run_legacy）
  新：data/t8/head_runs/glm53flash_head_r1（现行流程 7d8ac4d，t58_run_current）
  重跑基线：data/t8/runs/ 的 glm53flash_r1 对 glm53flash_r2（同一口径重算，须等于 artifacts/t46_u1.json 的 0/30）
每条最多两次机会，两次都失败的不进配对，报条数；第三次及以后的尝试不算（读法同 t57_level_definition.load_run）。

  - P1（主要判定，U1a 的规则和函数）：T35 技能名，任一边出现 ≥ 10 次的技能，McNemar 精确检验，BH q = 0.05
    （t46.full_paired），在两边都成功的岗位上；成立：显著 > 0，显著比例高于重跑基线，单侧 Fisher p < 0.05（t42.fisher_greater）
  - 只描述（不计入 H8c 那一类登记检验的计数）：t42.h8 的 H8a、H8b、H8c；等级和领域的分布、TVD、κ、一致率
    （等级六类同 T57，领域按各自的领域码，缺的记为「缺」）；每条岗位的技能数、逐条技能 Jaccard（T35 技能名；
    重跑那一对同样算一遍作对照）；变化最大的技能；运行情况（两次机会都失败的条数、需要修复或重新生成的条数、
    接口报的模型名、token）；对照行（抄自 artifacts/t46_u1.json、t46_u2.json：同一家升级、换厂商、同名重跑）

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t58_pipeline_switch.py --final
  python scripts/t58_pipeline_switch.py --self-test        合成读数，不碰现行流程那次运行的数据
输出：artifacts/t58_pipeline_switch.{md,json}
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
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = {"old": os.path.join(W, "data", "t8", "runs", "glm53flash_r1.jsonl"),
        "new": os.path.join(W, "data", "t8", "head_runs", "glm53flash_head_r1.jsonl"),
        "r2": os.path.join(W, "data", "t8", "runs", "glm53flash_r2.jsonl")}
U1_JSON, U2_JSON = (os.path.join(paths.ARTIFACTS, f) for f in ("t46_u1.json", "t46_u2.json"))
MISSING = "missing"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")             # full_paired：U1a 的口径；也带进 t35、t42、t17
t57 = _load("t57", "t57_level_definition.py")     # load_run、failed_after_two、level_of：两次机会的读法、等级六类
t35, t42, t17 = t46.t35, t46.t42, t46.t17


def gap(a: list, b: list) -> dict:
    """同一批岗位上两边的类别标签 → 分布、TVD、κ（t17.kappa）、一致率。"""
    if not a:
        return {"n": 0}
    classes = sorted(set(a) | set(b))
    ca, cb = collections.Counter(a), collections.Counter(b)
    tvd = 0.5 * sum(abs(ca[c] - cb[c]) for c in classes) / len(a)
    return {"n": len(a), "tvd": round(tvd, 4), "kappa": t17.kappa(list(zip(a, b))),
            "agreement": round(sum(x == y for x, y in zip(a, b)) / len(a), 4),
            "dist_old": dict(ca.most_common()), "dist_new": dict(cb.most_common())}


def med(v):
    return statistics.median(v) if v else None


def diagnostics(rows: list) -> dict:
    """现行流程那次运行的情况（只描述）：成功行里用了几次调用、修复还是重新生成、接口报的模型名、token。"""
    ok = [r for r in rows if r.get("status") == "succeeded"]
    return {"succeeded_rows": len(ok), "failed_rows": sum(r.get("status") != "succeeded" for r in rows),
            "attempts": dict(sorted(collections.Counter(r.get("attempts") for r in ok).items(), key=lambda kv: str(kv[0]))),
            "retry_mode": dict(collections.Counter(r.get("retry_mode") or "none" for r in ok).most_common()),
            "served_model": dict(collections.Counter(r.get("served_model") for r in ok).most_common()),
            "median_input_tokens": med([r.get("input_tokens") for r in ok if r.get("input_tokens") is not None]),
            "median_output_tokens": med([r.get("output_tokens") for r in ok if r.get("output_tokens") is not None]),
            "total_tokens": sum((r.get("input_tokens") or 0) + (r.get("output_tokens") or 0) for r in ok)}


def analyze(preds: dict, group_of: dict) -> dict:
    """preds：old、new、r2 → {岗位: 读数}（只含成功的，带 _skills）。"""
    ids = sorted(set(preds["old"]) & set(preds["new"]))
    keys = lambda run, xs: {i: preds[run][i]["_skills"] for i in xs}                         # noqa: E731
    main = t46.full_paired(keys("old", ids), keys("new", ids), ids)
    bids = sorted(set(preds["old"]) & set(preds["r2"]))
    base = t46.full_paired(keys("old", bids), keys("r2", bids), bids)
    p = t42.fisher_greater(main["significant"], main["tested"], main["significant"] + base["significant"],
                           main["tested"] + base["tested"])
    share, bshare = main["significant"] / max(main["tested"], 1), base["significant"] / max(base["tested"], 1)
    p1 = {"significant": main["significant"], "tested": main["tested"], "n_docs": len(ids),
          "baseline_significant": base["significant"], "baseline_tested": base["tested"], "baseline_n_docs": len(bids),
          "fisher_p_one_sided": float(f"{p:.3g}"), "holds": bool(main["significant"] > 0 and share > bshare and p < 0.05)}
    A = [t42.t34.names(preds["old"][i].get("skills")) for i in ids]
    B = [t42.t34.names(preds["new"][i].get("skills")) for i in ids]
    jac = lambda x, y, xs: [t35.jaccard(preds[x][i]["_skills"], preds[y][i]["_skills"]) for i in xs]   # noqa: E731
    j_new, j_rerun = jac("old", "new", ids), jac("old", "r2", bids)
    n_sk = lambda run: [len(preds[run][i]["_skills"]) for i in ids]                          # noqa: E731
    field = lambda run: [preds[run][i].get("field") or MISSING for i in ids]                 # noqa: E731
    desc = {"h8": t42.h8(A, B, group_of),
            "level": gap([t57.level_of(preds["old"][i]) for i in ids], [t57.level_of(preds["new"][i]) for i in ids]),
            "field": gap(field("old"), field("new")),
            "skills_per_posting": {"old_mean": round(statistics.fmean(n_sk("old")), 2), "new_mean": round(statistics.fmean(n_sk("new")), 2),
                                   "old_median": med(n_sk("old")), "new_median": med(n_sk("new"))},
            "jaccard": {"pipeline_mean": round(statistics.fmean(j_new), 4), "pipeline_median": round(med(j_new), 4),
                        "rerun_mean": round(statistics.fmean(j_rerun), 4), "rerun_median": round(med(j_rerun), 4)},
            "significant_skills": [r for r in main["rows"] if r["significant"]],
            "paired": main["rows"]}
    return {"n_docs": len(ids), "P1": p1, "descriptive": desc}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"                       # noqa: E731
    p1, ds, dg, ctx = o["P1"], o["descriptive"], o["diagnostics"], o["context"]
    lv, fd, sk, jc = ds["level"], ds["field"], ds["skills_per_posting"], ds["jaccard"]
    L = ["# T58 · 流程升级臂：同一个 GLM-5.3，7 月流程对团队现行流程\n",
         f"> 由 `scripts/t58_pipeline_switch.py` 生成，{o['meta']['run_at']}。按 `artifacts/t58_pipeline_switch_plan.md` 执行，只分析这一次。"
         "旧 = GLM-5.3 r1（7 月流程 f00a493：抽取器、提示词、Schema 都是 1.2.0）；新 = 同一个模型、同样的解码设置，"
         "团队现行流程（7d8ac4d：llm-job-extractor/1.6.0、提示词 1.3.3、Schema 1.3.0，JSON 对象输出）。"
         f"两边都成功的岗位 {o['n_docs']} 条；两次机会都失败的：{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| P1 流程升级让同一批岗位的技能读数变了（主要判定，U1a 的规则） | 显著 {p1['significant']}/{p1['tested']}，"
         f"重跑基线 {p1['baseline_significant']}/{p1['baseline_tested']}；单侧 Fisher p = {p1['fisher_p_one_sided']} | {yes(p1['holds'])} |",
         "\n对照（抄自 T46，同一批岗位、同一口径）：" + "；".join(f"{k} {v}" for k, v in ctx.items()) + "。",
         "\n## 只描述（不计入 H8c 那一类登记检验）\n",
         f"- 每条岗位的技能数（T35 技能名）：平均 {sk['old_mean']} → {sk['new_mean']}，中位数 {sk['old_median']} → {sk['new_median']}",
         f"- 逐条技能 Jaccard：流程升级 平均 {jc['pipeline_mean']}、中位数 {jc['pipeline_median']}；"
         f"重跑（r1 对 r2）平均 {jc['rerun_mean']}、中位数 {jc['rerun_median']}",
         f"- 等级（六类，同 T57）：TVD {lv['tvd']}，κ {lv['kappa']}，一致率 {lv['agreement']:.1%}；"
         f"旧 `{json.dumps(lv['dist_old'], ensure_ascii=False)}`，新 `{json.dumps(lv['dist_new'], ensure_ascii=False)}`",
         f"- 领域：TVD {fd['tvd']}，κ {fd['kappa']}，一致率 {fd['agreement']:.1%}",
         f"- 运行情况：成功的行里调用次数 `{json.dumps(dg['attempts'], ensure_ascii=False)}`，修复或重新生成 "
         f"`{json.dumps(dg['retry_mode'], ensure_ascii=False)}`，接口报的模型名 `{json.dumps(dg['served_model'], ensure_ascii=False)}`，"
         f"输入 token 中位数 {dg['median_input_tokens']}、输出 {dg['median_output_tokens']}，合计 {dg['total_tokens']:,}",
         "\n### 显著不同的技能（T35 口径）\n", "| 技能 | 旧 | 新 | p |", "|---|---:|---:|---:|"]
    L += [f"| {r['skill']} | {r['rate_a']:.3f} | {r['rate_b']:.3f} | {r['p']} |" for r in ds["significant_skills"]]
    h = ds["h8"]
    L += ["\n### 类别层（t42.h8，只描述）\n",
          f"H8a {yes(h['H8a']['holds'])}，H8b {yes(h['H8b']['holds'])}，H8c {yes(h['H8c']['holds'])}。\n",
          "| 类别 | 旧 | 新 | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {r['unit']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} | {yes(r['significant'])} |"
          for r in h["H8c"]["categories"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    ids = [json.loads(l)["record_id"] for l in io.open(DOCS, encoding="utf-8") if l.strip()]
    preds, failed = {}, {}
    for name, p in RUNS.items():
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划跑完以后才分析一次")
        rows, tries = t57.load_run(p)
        failed[name] = t57.failed_after_two(name, rows, tries, ids)
        preds[name] = {i: rows[i] for i in ids if i in rows}
    ref = t17.load_predictions()                     # 旧的两次运行的读数要与 T17、U1 当时用的完全相同
    for name, label in (("old", "T8_glm53flash_r1"), ("r2", "T8_glm53flash_r2")):
        assert {i: ref[label][i]["_skills"] for i in ids if i in ref[label]} == \
               {i: r["_skills"] for i, r in preds[name].items()}, name
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    o = analyze(preds, group_of)
    u1, u2 = (json.load(io.open(p, encoding="utf-8")) for p in (U1_JSON, U2_JSON))
    assert (o["P1"]["baseline_significant"], o["P1"]["baseline_tested"]) == \
           (u1["test_a"]["baseline_significant"], u1["test_a"]["baseline_tested"]), "重跑基线要与 artifacts/t46_u1.json 一致"
    o["context"] = {"同一家升级 GLM-4.7 → GLM-5.3（U1）": f"{u1['test_a']['significant']}/{u1['test_a']['tested']}",
                    "同名重跑 DeepSeek 7 月 → 11 月（U2）": f"{u2['test_a']['significant']}/{u2['test_a']['tested']}",
                    **{k: f"{v['significant']}/{v['tested']}" for k, v in u1["context"].items()}}
    o["diagnostics"] = diagnostics([json.loads(l) for l in io.open(RUNS["new"], encoding="utf-8") if l.strip()])
    o["failed"] = failed
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "runs": {k: os.path.relpath(v, W) for k, v in RUNS.items()}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t58_pipeline_switch.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t58_pipeline_switch.md"))
    p1 = o["P1"]
    print(f"已写出 artifacts/t58_pipeline_switch.{{md,json}}：P1 {p1['holds']}（{p1['significant']}/{p1['tested']} 对重跑 "
          f"{p1['baseline_significant']}/{p1['baseline_tested']}，p = {p1['fisher_p_one_sided']}）")
    return 0


def self_test() -> int:
    rng = random.Random(1)
    ids = [f"d{i}" for i in range(300)]
    group_of = json.load(io.open(t42.CATS, encoding="utf-8"))["group_of_skill"]
    chars = [k for k in group_of if t42.t40.category(k) == "character"][:6]
    tech = [k for k, g in group_of.items() if g == "T" and t42.t40.category(k) != "character"][:6]
    assert len(chars) == len(tech) == 6
    base = {i: [n for n in chars + tech if rng.random() < 0.25] for i in ids}
    drop = {i: {n for n in chars if rng.random() < 0.6} for i in ids}
    mk = lambda f, lv: {i: {"record_id": i, "level": lv(i), "field": "software_development",                 # noqa: E731
                            "skills": [{"name": n} for n in f(i)]} for i in ids}
    for rows in (works := {"old": mk(lambda i: base[i], lambda i: "intermediate"),
                           "r2": mk(lambda i: base[i], lambda i: "intermediate"),
                           "new": mk(lambda i: [n for n in base[i] if n not in drop[i]], lambda i: "junior")}).values():
        for r in rows.values():
            r["_skills"] = t17.skill_keys([s["name"] for s in r["skills"]])
    o = analyze(works, group_of)                         # 新流程少抽六成品格类：P1 成立，重跑基线为 0
    assert o["P1"]["holds"] and o["P1"]["significant"] > 0 and o["P1"]["baseline_significant"] == 0, o["P1"]
    assert o["descriptive"]["level"]["tvd"] == 1 and o["descriptive"]["level"]["kappa"] is not None
    assert o["descriptive"]["field"]["agreement"] == 1 and o["descriptive"]["jaccard"]["rerun_mean"] == 1
    assert o["descriptive"]["skills_per_posting"]["new_mean"] < o["descriptive"]["skills_per_posting"]["old_mean"]
    same = {**works, "new": works["old"]}                # 流程升级什么也没改：P1 不成立
    o2 = analyze(same, group_of)
    assert not o2["P1"]["holds"] and o2["P1"]["significant"] == 0 and o2["descriptive"]["jaccard"]["pipeline_mean"] == 1
    a, b = ["x", "x", "y", "y"], ["x", "y", "y", "y"]    # 手算：TVD 0.25，κ 0.5
    assert gap(a, b)["tvd"] == 0.25 and gap(a, b)["kappa"] == 0.5
    rows = [{"status": "succeeded", "attempts": 1, "served_model": "glm-5.3-flash", "input_tokens": 10, "output_tokens": 5},
            {"status": "succeeded", "attempts": 2, "retry_mode": "repair", "served_model": "glm-5.3-flash", "input_tokens": 30,
             "output_tokens": 9}, {"status": "failed"}]
    dg = diagnostics(rows)
    assert dg["attempts"] == {"1": 1, "2": 1} or dg["attempts"] == {1: 1, 2: 1}
    assert dg["retry_mode"] == {"none": 1, "repair": 1} and dg["failed_rows"] == 1 and dg["total_tokens"] == 54
    assert analyze({**works, "new": {i: works["new"][i] for i in ids[1:]}}, group_of)["n_docs"] == 299
    print("自检通过：新流程少抽品格类时 P1 成立、重跑基线为 0；什么也没改时 P1 不成立；TVD、κ 手算一致；运行情况统计正确；"
          "缺一条时只在两边都成功的岗位上算")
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

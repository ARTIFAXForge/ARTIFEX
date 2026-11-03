# -*- coding: utf-8 -*-
"""T62 · 量化也算换尺子吗：Qwen3-8B 原版（bf16）→ 官方 4 位量化版（AWQ），同一批 GoEmotions 评论和 NYC 岗位（Q1、Q2、Q3）

按 artifacts/t62_quantization_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。数据由 t62_modelscope.py --import-results
放进来：GoEmotions 的运行在 data/goemotions/runs/，NYC 的在 data/english/runs/，第 D 组的记录在 data/goemotions/_t62_D/。
  - Q1（主要，GoEmotions，T59 A1 的函数和规则）：原版 r1 对量化版 r1，t46.full_paired（任一边出现 ≥ 10 次，McNemar 精确检验，
    BH 0.05）；重跑参照：原版 r1 对 r2；成立：显著 > 0，显著比例高于参照，单侧 Fisher p < 0.05（t42.fisher_greater）
  - Q2（主要，NYC，T55 Q1 的函数和规则）：t47.e2(原版 r1, 量化版 r1)，参照 t47.e2(原版 r1, 原版 r2)，t47.rerun_test
  - Q3（次要，GoEmotions，T59 A2 的函数和规则）：t34.analyze(原版 r1, 量化版 r1, sizes=(400, 1000, 2000, 5000, 全部), r=200,
    seed=20261111)，t34.verdicts：naive 在 ≥ 1,000 的每档都超过 0.081 且随窗口变大不下降，bridge_reg 在 30%、50% 的每档 ≤ 0.081
  - 只描述：GoEmotions 各类别的变化、NYC 的类别层（E-H8c）；原版对量化版逐条相同的比例；量化版 r1 对 r2（显著类别数、逐条相同）；
    对金标准的宏平均 F1；两次都失败的条数、token 中位数；起服务用的那一档（精度）和 4 位权重的文件清单
只认前两次尝试里的成功：GoEmotions 用 t59_goemotions.load_labels；英文的运行脚本本来只给两次机会，另外核对没有只试过一次就失败的。

用法（在 paper/ 下）：
  python scripts/t62_quantization.py --final
  python scripts/t62_quantization.py --self-test        合成数据，不碰云上的结果
输出：artifacts/t62_quantization.{md,json}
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
GE = os.path.join(W, "data", "goemotions")
EN = os.path.join(W, "data", "english")
RECORDS = os.path.join(GE, "_t62_D")
GE_RUNS = {"bf16": "ge_qwen3_8b_r1", "bf16_rerun": "ge_qwen3_8b_r2", "awq": "ge_qwen3_8b_awq_r1", "awq_rerun": "ge_qwen3_8b_awq_r2"}
NYC_RUNS = {"bf16": "nyc_qwen3_8b_r1", "bf16_rerun": "nyc_qwen3_8b_r2", "awq": "nyc_qwen3_8b_awq_r1"}
SIZES, R_Q3, SEED_Q3 = (400, 1000, 2000, 5000, None), 200, 20261111


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t59g = _load("t59_goemotions", "t59_goemotions.py")   # load_labels、failed_after_two、gold、f1_table、LABELS；带进 t46、t34、t42
t46, t34, t42 = t59g.t46, t59g.t34, t59g.t42
t47 = _load("t47", "t47_english_pairs.py")             # readings、e2、rerun_test：T55 Q1 同一实现
LABELS = t59g.LABELS


def ge_switch(order: list, runs: dict, a: str, b: str, ra: str, rb: str) -> tuple:
    """A1 的口径：a 对 b，参照 ra 对 rb。返回 (判定, a 对 b 的逐类表, 用到的评论)。"""
    ids = [i for i in order if i in runs[a] and i in runs[b]]
    rids = [i for i in order if i in runs[ra] and i in runs[rb]]
    lab = lambda run, xs: {i: runs[run][i]["labels"] for i in xs}                          # noqa: E731
    main = t46.full_paired(lab(a, ids), lab(b, ids), ids)
    base = t46.full_paired(lab(ra, rids), lab(rb, rids), rids)
    p = t42.fisher_greater(main["significant"], main["tested"], main["significant"] + base["significant"], main["tested"] + base["tested"])
    share, bshare = main["significant"] / max(main["tested"], 1), base["significant"] / max(base["tested"], 1)
    verdict = {"significant": main["significant"], "tested": main["tested"], "n_docs": len(ids),
               "rerun_significant": base["significant"], "rerun_tested": base["tested"], "rerun_n_docs": len(rids),
               "fisher_p_one_sided": float(f"{p:.3g}"), "holds": bool(main["significant"] > 0 and share > bshare and p < 0.05)}
    return verdict, main, ids


def identical(runs: dict, a: str, b: str, ids: list) -> dict:
    return {"both_ok": len(ids), "identical_output": sum(runs[a][i].get("raw") == runs[b][i].get("raw") for i in ids),
            "identical_set": sum(runs[a][i]["labels"] == runs[b][i]["labels"] for i in ids)}


def analyze(sample: list, ge: dict, nyc: dict, nyc_order: list, r_q3: int = R_Q3, sizes=SIZES) -> dict:
    """ge：bf16、bf16_rerun、awq、awq_rerun → {评论: {"labels": 集合, "raw": 列表}}；nyc：bf16、bf16_rerun、awq → {岗位: 技能集合}。"""
    order = [c["record_id"] for c in sample]
    by_id = {c["record_id"]: c for c in sample}
    # Q1
    q1, main, ids = ge_switch(order, ge, "bf16", "awq", "bf16", "bf16_rerun")
    # Q2
    ids2 = [i for i in nyc_order if i in nyc["bf16"] and i in nyc["awq"]]
    rids2 = [i for i in nyc_order if i in nyc["bf16"] and i in nyc["bf16_rerun"]]
    m2 = t47.e2([nyc["bf16"][i] for i in ids2], [nyc["awq"][i] for i in ids2])
    b2 = t47.e2([nyc["bf16"][i] for i in rids2], [nyc["bf16_rerun"][i] for i in rids2])
    q2 = {**t47.rerun_test(m2, b2), "n_docs": len(ids2), "rerun_n_docs": len(rids2)}
    # Q3
    A = t34.matrix([ge["bf16"][i]["labels"] for i in ids], list(LABELS))
    B = t34.matrix([ge["awq"][i]["labels"] for i in ids], list(LABELS))
    res = t34.analyze(A, B, sizes=sizes, r=r_q3, seed=SEED_Q3)
    v = t34.verdicts(res, r=r_q3)
    q3 = {"verdicts": v, "naive_fails_and_worsens": v["H1_naive_fails_and_worsens"],
          "bridge_reg_controlled": v["H2_bridge_reg_controlled_at_30pct"],
          "holds": bool(v["H1_naive_fails_and_worsens"] and v["H2_bridge_reg_controlled_at_30pct"]), "results": res, "R": r_q3,
          "seed": SEED_Q3}
    # 只描述
    rows = {r["skill"]: r for r in main["rows"]}
    shift = [{"label": lb, "rate_bf16": rows[lb]["rate_a"], "rate_awq": rows[lb]["rate_b"], "diff": round(rows[lb]["rate_b"] - rows[lb]["rate_a"], 3),
              "p": rows[lb]["p"], "significant": rows[lb]["significant"]} for lb in LABELS if lb in rows]
    awq_rr, _, awq_ids = ge_switch(order, ge, "awq", "awq_rerun", "bf16", "bf16_rerun")
    golds = {i: t59g.gold(by_id[i]) for i in by_id}
    gids = [i for i in ids if golds[i]]
    lab = lambda run, xs: {i: ge[run][i]["labels"] for i in xs}                            # noqa: E731
    desc = {"shift": sorted(shift, key=lambda s: -abs(s["diff"])),
            "identical_bf16_vs_awq": identical(ge, "bf16", "awq", ids),
            "awq_rerun": {"significant": awq_rr["significant"], "tested": awq_rr["tested"], "n_docs": awq_rr["n_docs"],
                          **identical(ge, "awq", "awq_rerun", awq_ids)},
            "f1_vs_gold": {"n_docs": len(gids), "bf16": t59g.f1_table(lab("bf16", gids), golds, gids),
                           "awq": t59g.f1_table(lab("awq", gids), golds, gids)},
            "labels_per_comment": {run: round(statistics.fmean(len(ge[run][i]["labels"]) for i in ids), 3) for run in ("bf16", "awq")},
            "nyc": {"skills": m2["skills"][:40], "categories": m2["E_H8c"]["categories"],
                    "identical_set": sum(nyc["bf16"][i] == nyc["awq"][i] for i in ids2)}}
    return {"n_sample": len(sample), "Q1": q1, "Q2": q2, "Q3": q3, "descriptive": desc}


def load_nyc(label: str, order: list) -> tuple:
    """t47.readings；另核对每个岗位都读过、失败的都用过第二次机会（同 T55 的规则）。"""
    path = os.path.join(EN, "runs", f"{label}.jsonl")
    if not os.path.exists(path):
        raise SystemExit(f"{path} 还不存在：按计划全部运行跑完以后才分析一次")
    tries = collections.Counter(json.loads(l)["record_id"] for l in io.open(path, encoding="utf-8") if l.strip())
    read, _seen = t47.readings(label)
    unread = sum(1 for i in order if not tries[i])
    short = sum(1 for i in order if i not in read and tries[i] < 2)
    if unread or short:
        raise SystemExit(f"{label}：{unread} 份还没读，{short} 份失败了还没用第二次机会")
    return read, sum(1 for i in order if i not in read)


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    q1, q2, q3, ds = o["Q1"], o["Q2"], o["Q3"], o["descriptive"]
    L = ["# T62 · 量化也算换尺子吗：Qwen3-8B 原版（bf16）→ 官方 4 位量化版（AWQ）\n",
         f"> 由 `scripts/t62_quantization.py` 生成，{o['meta']['run_at']}。按 `artifacts/t62_quantization_plan.md` 执行，只分析这一次。"
         f"两次机会都失败的：{'、'.join(f'{k} {v} 条' for k, v in o['failed'].items())}。"
         f"起服务用的那一档：{o['records'].get('rung')}；4 位权重：{o['records'].get('manifest')}。\n",
         "## 判定\n", "| 检验 | 结果 | 成立 |", "|---|---|---|",
         f"| Q1 GoEmotions：同一批评论，量化造出变化（主要） | 显著 {q1['significant']}/{q1['tested']} 个类别（{q1['n_docs']:,} 条）；"
         f"原版重跑 {q1['rerun_significant']}/{q1['rerun_tested']}；单侧 Fisher p = {q1['fisher_p_one_sided']} | {yes(q1['holds'])} |",
         f"| Q2 NYC Jobs：同一批岗位，量化造出变化（主要） | 显著 {q2['significant']}/{q2['tested']} 个技能（{q2['n_docs']:,} 份）；"
         f"原版重跑 {q2['rerun_significant']}/{q2['rerun_tested']}；单侧 Fisher p = {q2['fisher_p_one_sided']} | {yes(q2['holds'])} |",
         f"| Q3 GoEmotions：直接比较报假变化、桥接压得住（次要） | 直接比较不受控且越大越糟：{yes(q3['naive_fails_and_worsens'])}；"
         f"bridge_reg 在 30%、50% 时受控：{yes(q3['bridge_reg_controlled'])}（判定线 {q3['verdicts']['controlled_threshold']}） | {yes(q3['holds'])} |",
         "\n## Q3 各档（至少报出一处假变化的分割比例）\n", "| 窗口总数 | 重抽 | naive | remeasure | bridge_reg | ratio |",
         "|---:|---:|---:|---:|---:|---:|"]
    for n, by_f in q3["results"].items():
        for f, cell in by_f.items():
            L.append(f"| {n} | {f} | {cell['naive']['share_splits_any']:.3f} | {cell['remeasure']['share_splits_any']:.3f} | "
                     f"{cell['bridge_reg']['share_splits_any']:.3f} | {cell['ratio']['share_splits_any']:.3f} |")
    idt, rr = ds["identical_bf16_vs_awq"], ds["awq_rerun"]
    L += ["\n## 只描述\n",
          f"- 原版对量化版逐条输出相同：{idt['identical_output']}/{idt['both_ok']}（类别集合相同 {idt['identical_set']}）",
          f"- 量化版自己重跑：显著 {rr['significant']}/{rr['tested']} 个类别；逐条输出相同 {rr['identical_output']}/{rr['both_ok']}",
          f"- 对金标准的宏平均 F1（{ds['f1_vs_gold']['n_docs']:,} 条）：原版 {ds['f1_vs_gold']['bf16']['macro_f1']}，量化版 {ds['f1_vs_gold']['awq']['macro_f1']}",
          f"- 每条评论的类别数：`{json.dumps(ds['labels_per_comment'])}`；NYC 两边技能集合完全相同的岗位 {ds['nyc']['identical_set']}",
          "\n### GoEmotions 各类出现率（按变化幅度排）\n", "| 类别 | 原版 | 量化版 | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {s['label']} | {s['rate_bf16']:.3f} | {s['rate_awq']:.3f} | {s['diff']:+.3f} | {s['p']} | {yes(s['significant'])} |" for s in ds["shift"]]
    L += ["\n### NYC 类别层（E-H8c 的表）\n", "| 类别 | 原版 | 量化版 | 差 | p | 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {c['unit']} | {c['rate_A']:.3f} | {c['rate_B']:.3f} | {c['diff']:+.3f} | {c['p']} | {yes(c['significant'])} |" for c in ds["nyc"]["categories"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run() -> int:
    sample = [json.loads(l) for l in io.open(t59g.SAMPLE, encoding="utf-8") if l.strip()]
    ids = [c["record_id"] for c in sample]
    ge, failed, tokens = {}, {}, {}
    for key, label in GE_RUNS.items():
        p = os.path.join(GE, "runs", f"{label}.jsonl")
        if not os.path.exists(p):
            raise SystemExit(f"{p} 还不存在：按计划全部运行跑完以后才分析一次")
        rows, tries = t59g.load_labels(p)
        failed[label] = t59g.failed_after_two(label, rows, tries, ids)
        ge[key] = rows
        tokens[label] = statistics.median([r["output_tokens"] for r in rows.values() if r["output_tokens"] is not None])
    nyc_order = [json.loads(l)["record_id"] for l in io.open(os.path.join(EN, t47.DATA["nyc"][0]), encoding="utf-8") if l.strip()]
    nyc = {}
    for key, label in NYC_RUNS.items():
        nyc[key], failed[label] = load_nyc(label, nyc_order)
    state = json.load(io.open(os.path.join(RECORDS, "state.json"), encoding="utf-8")) if os.path.exists(os.path.join(RECORDS, "state.json")) else {}
    man_p = os.path.join(RECORDS, "model_manifest_qwen3_8b_awq.json")
    man = json.load(io.open(man_p, encoding="utf-8")) if os.path.exists(man_p) else {}
    o = analyze(sample, ge, nyc, nyc_order)
    o["failed"], o["median_output_tokens"] = failed, tokens
    o["records"] = {"rung": state.get("rung_qwen3_8b_awq"), "pilot": state.get("pilot"),
                    "manifest": {"repo": man.get("repo"), "files": len(man.get("files", {})), "fetched_at": man.get("fetched_at"),
                                 "bytes": sum(s for s, _ in man.get("files", {}).values())} if man else None}
    o["meta"] = {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "ge_runs": GE_RUNS, "nyc_runs": NYC_RUNS}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, "t62_quantization.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t62_quantization.md"))
    print(f"已写出 artifacts/t62_quantization.{{md,json}}：Q1 {o['Q1']['holds']}（{o['Q1']['significant']}/{o['Q1']['tested']}），"
          f"Q2 {o['Q2']['holds']}（{o['Q2']['significant']}/{o['Q2']['tested']}），Q3 {o['Q3']['holds']}")
    return 0


def self_test() -> int:
    # GoEmotions 的合成数据照 t59_goemotions 自检的做法（同一个种子、同样的抽法）：量化版系统性多判前 6 类
    rng = random.Random(3)
    q = {lb: 0.35 + 0.6 * k / (len(LABELS) - 1) for k, lb in enumerate(LABELS)}
    base = {lb: 0.03 + 0.12 * rng.random() for lb in LABELS}
    shifted = set(LABELS[:6])
    sample, ge = [], {k: {} for k in GE_RUNS}
    for i in range(2400):
        truth = {lb for lb in LABELS if rng.random() < base[lb]}
        ratings = []
        for _ in range(3):
            ratings.append({"rater_id": 0, "labels": [lb for lb in LABELS if (lb in truth and rng.random() < q[lb]) or
                                                      (lb not in truth and rng.random() < (1 - q[lb]) * 0.05)]})
        rid = f"c{i}"
        sample.append({"record_id": rid, "text": "x", "ratings": ratings})
        bf = {lb for lb in LABELS if (lb in truth and rng.random() < q[lb]) or (lb not in truth and rng.random() < (1 - q[lb]) * 0.05)}
        awq = set(bf) | {lb for lb in shifted if rng.random() < 0.10}
        for k, st in (("bf16", bf), ("bf16_rerun", bf), ("awq", awq), ("awq_rerun", awq)):
            ge[k][rid] = {"labels": set(st), "raw": sorted(st)}
    tech = ["python", "sql", "excel", "java"]
    soft = ["teamwork", "communication skills", "attention to detail", "leadership"]
    nyc, order = {k: {} for k in NYC_RUNS}, [f"n{i}" for i in range(1300)]
    for i in order:
        s = {k for k in tech + soft if rng.random() < 0.2}
        nyc["bf16"][i], nyc["bf16_rerun"][i] = set(s), set(s)
        nyc["awq"][i] = set(s) | {k for k in soft + ["excel"] if rng.random() < 0.12}     # 5 个技能系统性多抽
    o = analyze(sample, ge, nyc, order, r_q3=40, sizes=(400, 1000, None))
    assert o["Q1"]["holds"] and o["Q1"]["rerun_significant"] == 0 and o["Q1"]["significant"] >= len(shifted) - 1, o["Q1"]
    assert o["Q2"]["holds"] and o["Q2"]["rerun_significant"] == 0 and o["Q2"]["significant"] >= 4, o["Q2"]
    assert o["Q3"]["naive_fails_and_worsens"] and o["Q3"]["bridge_reg_controlled"], o["Q3"]["verdicts"]
    assert o["descriptive"]["awq_rerun"]["identical_output"] == 2400 and o["descriptive"]["awq_rerun"]["significant"] == 0
    same = {"bf16": ge["bf16"], "bf16_rerun": ge["bf16"], "awq": ge["bf16"], "awq_rerun": ge["bf16"]}
    nsame = {"bf16": nyc["bf16"], "bf16_rerun": nyc["bf16"], "awq": nyc["bf16"]}
    o2 = analyze(sample, same, nsame, order, r_q3=40, sizes=(400, 1000, None))
    assert not o2["Q1"]["holds"] and not o2["Q2"]["holds"] and not o2["Q3"]["naive_fails_and_worsens"], (o2["Q1"], o2["Q2"])
    assert o2["descriptive"]["identical_bf16_vs_awq"]["identical_output"] == 2400
    print("自检通过：量化版系统性多判几类时 Q1、Q2、Q3 成立、重跑为 0；什么也没变时都不成立；逐条相同的计数正确")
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

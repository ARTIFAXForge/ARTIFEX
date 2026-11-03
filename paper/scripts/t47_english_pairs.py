# -*- coding: utf-8 -*-
"""T47 · 英文复现：同一批英文岗位上，换模型的读数差异（E2、E2′）

按 artifacts/t43_generality_plan.md 第四节（E2，SkillSpan）和第六节（E2′，NYC Jobs、USAJOBS）执行：
  - 逐技能配对 McNemar 精确检验（任一把尺子出现 ≥ 10 次，BH q = 0.05），报显著个数
  - 类别层按 H8c 的规则判定（E-H8c）：social、character 都显著，并且这两类里较小的差（绝对值）大于
    computer、software 里较大的那个
技能名：转小写、去掉首尾标点、合并空白（计划第三节）；类别用 t43_english.py 的 category_en()。
配对检验和 BH 与 H8c 用同一实现（t42 的 mcnemar_table）。每个数据集只分析一次，真跑要加 --final，
两边的运行都要读完全部岗位。E1（与 SkillSpan 专家标注的一致性）和 E3（安慰剂、真实月份对比）另做。

--pair qwen 按 artifacts/t55_qwen_pair_plan.md 第四节做 Qwen 那一对（T55）：旧、新两个 tag 取自导入的
data/english/runs/_t55/state.json（main 或 fallback），三份数据一次做完（--data all）：
  - Q1（主要）：NYC 上旧对新 r1 的显著比例高于新 r1 对新 r2（同一口径，单侧 Fisher，p < 0.05）
  - Q2（主要）：每份数据的 E-H8c，至少 2 份成立算支持
  - 只描述：各运行两次机会都失败的条数、格式第一次就通过的比例、token 中位数，NYC r1 对 r2 逐字相同的比例，试跑
E3 用 t49 --pair qwen，E1 用 t48 --pair qwen。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t47_english_pairs.py --data ss --final        SkillSpan：ss_glm47_r1 对 ss_glm53_r1
  python scripts/t47_english_pairs.py --data nyc --final       NYC Jobs
  python scripts/t47_english_pairs.py --data uj --final        USAJOBS
  python scripts/t47_english_pairs.py --pair qwen --data all --final    T55：三份数据和 Q1、Q2
  python scripts/t47_english_pairs.py --pair qwen35 --data all --final  T61（探索性）：Qwen3-8B → Qwen3.5-9B，同样的算法只描述
  python scripts/t47_english_pairs.py --self-test
输出：artifacts/t47_e2_<data>.{md,json}；Qwen 那一对是 t47_e2_<data>_qwen.{md,json} 和 t47_qwen_summary.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
import statistics
import string
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
EN = os.path.join(W, "data", "english")
DATA = {"ss": ("skillspan_docs.jsonl", "ss_glm47_r1", "ss_glm53_r1", "SkillSpan（E2）"),
        "nyc": ("nycjobs_docs.jsonl", "nyc_glm47_r1", "nyc_glm53_r1", "NYC Jobs（E2′）"),
        "uj": ("usajobs_docs.jsonl", "uj_glm47_r1", "uj_glm53_r1", "USAJOBS（E2′）")}
MIN_EVENTS = 10
T55_STATE = os.path.join(EN, "runs", "_t55", "state.json")         # t55_qwen_pair.py --import-results 放进来的记录
QWEN = {"qwen35_9b": "Qwen3.5-9B", "qwen3_8b": "Qwen3-8B", "qwen25_7b": "Qwen2.5-7B-Instruct"}
QWEN_PAIRS = {"main": ("qwen3_8b", "qwen35_9b"), "fallback": ("qwen25_7b", "qwen3_8b")}   # 同 t55 的 PAIRS：(旧, 新)


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t42 = _load("t42", "t42_h8_soft_skills.py")   # mcnemar_table：与 H8c 同一实现
t43 = _load("t43", "t43_english.py")          # category_en()


def norm_en(name: str) -> str:
    """计划第三节：转小写、去掉首尾标点、合并空白。"""
    return " ".join(name.lower().strip().strip(string.punctuation + "“”‘’").split())


def readings(label: str) -> dict:
    """一次英文运行里成功的岗位 → 规范化后的技能名集合；另返回出现过的岗位数（成功、失败都算）。"""
    p = os.path.join(EN, "runs", f"{label}.jsonl")
    out, seen = {}, set()
    if os.path.exists(p):
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                seen.add(r["record_id"])
                if r.get("status") == "succeeded":
                    out[r["record_id"]] = {norm_en(s["name"]) for s in r.get("skills") or [] if norm_en(s.get("name") or "")}
    return out, len(seen)


def qwen_pair(state_path: str | None = None) -> tuple:
    """T55 实际做成的那一对（state.json 记着 main 还是 fallback）：返回 (旧 tag, 新 tag)。"""
    state_path = state_path or T55_STATE
    if not os.path.exists(state_path):
        raise SystemExit("没有 T55 的记录：先用 t55_qwen_pair.py --import-results 导入云上的结果")
    state = json.load(io.open(state_path, encoding="utf-8"))
    if state.get("stopped"):
        raise SystemExit(f"T55 停在「{state['stopped']}」：Qwen 这一对没有做成")
    return QWEN_PAIRS[state["pair"]]


def labels(data: str, pair: str = "glm") -> tuple:
    """(A 的 label, B 的 label, A 的模型名, B 的模型名)；Qwen 那一对的 A 是旧模型。"""
    if pair == "glm":
        return DATA[data][1], DATA[data][2], "GLM-4.7-Flash", "GLM-5.3-Flash"
    if pair == "qwen35":                      # T61：T55 原定的那一对，旧 = T55 已有的 Qwen3-8B 运行，新 = Qwen3.5-9B
        return f"{data}_qwen3_8b_r1", f"{data}_qwen35_9b_r1", QWEN["qwen3_8b"], QWEN["qwen35_9b"]
    old, new = qwen_pair()
    return f"{data}_{old}_r1", f"{data}_{new}_r1", QWEN[old], QWEN[new]


def run_rows(label: str) -> list:
    p = os.path.join(EN, "runs", f"{label}.jsonl")
    return [json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def run_profile(label: str) -> dict:
    """只描述：两次机会都失败的条数、格式第一次就通过的比例（这一条的原始回复里只有一个 HTTP 200）、token 中位数。"""
    rows = run_rows(label)
    ok = {r["record_id"]: r for r in rows if r.get("status") == "succeeded"}
    first = 0
    for rid in ok:
        p = os.path.join(EN, "runs", "_raw", label, f"{rid}.jsonl")
        if os.path.exists(p):
            first += sum(json.loads(l).get("status") == 200 for l in io.open(p, encoding="utf-8") if l.strip()) == 1
    med = lambda xs: float(statistics.median(xs)) if xs else None   # noqa: E731
    return {"docs": len({r["record_id"] for r in rows}), "succeeded": len(ok), "failed_both": len({r["record_id"] for r in rows}) - len(ok),
            "first_pass_share": round(first / len(ok), 4) if ok else None,
            "median_input_tokens": med([r["input_tokens"] for r in ok.values() if r.get("input_tokens") is not None]),
            "median_output_tokens": med([r["output_tokens"] for r in ok.values() if r.get("output_tokens") is not None])}


def rerun_test(main: dict, base: dict) -> dict:
    """Q1（同 U1a）：换代的显著比例高于同一模型重跑的显著比例，单侧 Fisher，p < 0.05。"""
    k, n, kb, nb = main["skills_significant"], main["skills_tested"], base["skills_significant"], base["skills_tested"]
    p = t42.fisher_greater(k, n, k + kb, n + nb)
    return {"significant": k, "tested": n, "rerun_significant": kb, "rerun_tested": nb, "fisher_p_one_sided": float(f"{p:.3g}"),
            "holds": bool(k > 0 and k / max(n, 1) > kb / max(nb, 1) and p < 0.05)}


def e2(A: list, B: list) -> dict:
    skills = sorted(set().union(*A, *B))
    rows = t42.mcnemar_table(A, B, skills, MIN_EVENTS)
    ka = [{t43.category_en(k) for k in s} for s in A]
    kb = [{t43.category_en(k) for k in s} for s in B]
    crow = t42.mcnemar_table(ka, kb, sorted(set().union(*ka, *kb)), 1)
    by = {r["unit"]: r for r in crow}
    soft = [by.get(c) for c in ("social", "character")]
    tech = [abs(by[c]["diff"]) for c in ("computer", "software") if c in by]
    holds = all(r is not None and r["significant"] for r in soft) and \
        min(abs(r["diff"]) for r in soft if r) > (max(tech) if tech else 0.0)
    return {"n_docs": len(A), "skills_tested": len(rows), "skills_significant": sum(r["significant"] for r in rows),
            "skills": [{**r, "category": t43.category_en(r["unit"]), "p": float(f"{r['p']:.3g}")} for r in rows],
            "E_H8c": {"holds": bool(holds), "categories": [{**r, "p": float(f"{r['p']:.3g}")} for r in crow]}}


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    who = {"qwen": "Qwen 那一对（T55）", "qwen35": "Qwen3.5-9B 探索组（T61，只描述）"}.get(o.get("pair"), "英文复现")
    plan = {"qwen": "t55_qwen_pair_plan", "qwen35": "t61_qwen35_exploratory_plan"}.get(o.get("pair"), "t43_generality_plan")
    L = [f"# T47 · {who}：{o['title']}\n",
         f"> 由 `scripts/t47_english_pairs.py` 生成，{o['meta']['run_at']}。"
         f"按 `artifacts/{plan}.md` 执行，只分析这一次。"
         f"A = `{o['a']}`（{o.get('name_a', 'GLM-4.7-Flash')}），B = `{o['b']}`（{o.get('name_b', 'GLM-5.3-Flash')}）；"
         f"两边都成功的岗位 {o['n_docs']} 份。\n",
         f"- **逐技能**：任一把尺子出现 ≥ {MIN_EVENTS} 次的 {o['skills_tested']} 个技能里，{o['skills_significant']} 个抽取率显著不同（BH 5%）。",
         f"- **E-H8c（类别层只有软技能类别明显移动）**：{yes(o['E_H8c']['holds'])}。\n"]
    if "Q1" in o:
        q = o["Q1"]
        L.insert(-1, f"- **Q1 换代对重跑**：换代 {q['significant']}/{q['tested']}，同一模型重跑（`{o['rerun']}`）"
                     f"{q['rerun_significant']}/{q['rerun_tested']}；单侧 Fisher p = {q['fisher_p_one_sided']}；成立：{yes(q['holds'])}。")
    L += ["## 类别层\n", "| 类别 | A | B | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {r['unit']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} | {yes(r['significant'])} |"
          for r in o["E_H8c"]["categories"]]
    L += ["\n## 显著的技能\n", "| 技能 | 类别 | A | B | 差 | p |", "|---|---|---:|---:|---:|---:|"]
    L += [f"| {r['unit']} | {r['category']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} |"
          for r in o["skills"] if r["significant"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run(data: str, pair: str = "glm") -> dict:
    docs_file, title = DATA[data][0], DATA[data][3]
    a, b, name_a, name_b = labels(data, pair)
    ids_all = [json.loads(l)["record_id"] for l in io.open(os.path.join(EN, docs_file), encoding="utf-8") if l.strip()]
    (ra, na), (rb, nb) = readings(a), readings(b)
    if na < len(ids_all) or nb < len(ids_all):
        raise SystemExit(f"{a} 读了 {na}、{b} 读了 {nb}，要 {len(ids_all)}：按计划两边都跑完后才分析一次")
    ids = [i for i in ids_all if i in ra and i in rb]
    o = {"data": data, "title": title, "a": a, "b": b, **e2([ra[i] for i in ids], [rb[i] for i in ids]),
         "failed_a": na - len(ra), "failed_b": nb - len(rb), "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}}
    tag = {"glm": "", "qwen": "_qwen", "qwen35": "_qwen35"}[pair]
    if pair in ("qwen", "qwen35"):
        o.update(pair=pair, name_a=name_a, name_b=name_b)
        if data == "nyc":                             # Q1：同一模型重跑做参照（计划第四节）
            r2 = b.replace("_r1", "_r2")
            rr, n2 = readings(r2)
            if n2 < len(ids_all):
                raise SystemExit(f"{r2} 读了 {n2}，要 {len(ids_all)}：重跑参照也要读完")
            ids2 = [i for i in ids_all if i in rb and i in rr]
            o.update(rerun=r2, Q1=rerun_test(o, e2([rb[i] for i in ids2], [rr[i] for i in ids2])))
            raw_b = {r["record_id"]: r["skills"] for r in run_rows(b) if r.get("status") == "succeeded"}
            raw_r = {r["record_id"]: r["skills"] for r in run_rows(r2) if r.get("status") == "succeeded"}
            o["rerun_identical"] = {"both_ok": len(ids2), "identical": sum(raw_b[i] == raw_r[i] for i in ids2)}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t47_e2_{data}{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t47_e2_{data}{tag}.md"))
    print(f"已写出 artifacts/t47_e2_{data}{tag}.{{md,json}}：{o['skills_significant']}/{o['skills_tested']} 个技能显著，"
          f"E-H8c {o['E_H8c']['holds']}" + (f"，Q1 {o['Q1']['holds']}" if "Q1" in o else ""))
    return o


def qwen_summary(per: dict, state: dict) -> dict:
    """Q2：E-H8c 至少 2 份数据成立算支持；Q1 取 NYC；另附各运行的描述和试跑记录。"""
    n_hold = sum(per[d]["E_H8c"]["holds"] for d in ("ss", "nyc", "uj"))
    labels_all = sorted({per[d]["a"] for d in per} | {per[d]["b"] for d in per} | {per["nyc"]["rerun"]})
    return {"pair": state["pair"], "old": per["ss"]["name_a"], "new": per["ss"]["name_b"],
            "Q1": per["nyc"]["Q1"], "Q2": {"holds_in": [d for d in ("ss", "nyc", "uj") if per[d]["E_H8c"]["holds"]],
                                           "n_holds": n_hold, "supported": n_hold >= 2},
            "E2": {d: {"significant": per[d]["skills_significant"], "tested": per[d]["skills_tested"], "n_docs": per[d]["n_docs"]}
                   for d in ("ss", "nyc", "uj")},
            "rerun_identical": per["nyc"]["rerun_identical"], "runs": {l: run_profile(l) for l in labels_all},
            "pilot": state.get("pilot", {}), "pilot_timing": state.get("pilot_timing", {}),
            "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}}


def write_summary_md(s: dict, path: str, pair: str = "qwen") -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    q1, q2, ri = s["Q1"], s["Q2"], s["rerun_identical"]
    t61 = pair == "qwen35"                    # T61 是探索性的：同样的算法，只描述，不算登记的检验
    kind = "（探索性，只描述）" if t61 else "（主要）"
    L = [f"# T47 · {'Qwen3.5-9B 探索组（T61）' if t61 else 'Qwen 那一对（T55）'}：{s['old']} → {s['new']}\n",
         f"> 由 `scripts/t47_english_pairs.py --pair {pair}` 生成，{s['meta']['run_at']}。按 "
         f"`artifacts/{'t61_qwen35_exploratory_plan' if t61 else 't55_qwen_pair_plan'}.md` 执行，"
         + ("只分析这一次。T55 原定的那一对，旧模型用 T55 已有的运行。\n" if t61 else
            f"只分析这一次。实际用的是 {'主选' if s['pair'] == 'main' else '备选'}的一对。\n"),
         f"- **Q1{kind}换代的假变化超出重跑噪声**：NYC 上换代 {q1['significant']}/{q1['tested']} 个技能显著，同一模型重跑 "
         f"{q1['rerun_significant']}/{q1['rerun_tested']}；单侧 Fisher p = {q1['fisher_p_one_sided']}；成立：{yes(q1['holds'])}。",
         f"- **Q2{kind}E-H8c**：成立的数据 {', '.join(q2['holds_in']) or '无'}（{q2['n_holds']}/3）；至少 2 份成立算支持：{yes(q2['supported'])}。",
         "- **逐技能（E2/E2′）**：" + "；".join(f"{d} {v['significant']}/{v['tested']}（{v['n_docs']} 份）" for d, v in s["E2"].items()) + "。",
         f"- **NYC 新模型 r1 对 r2 逐字相同**：{ri['identical']}/{ri['both_ok']}。\n",
         "## 各运行（只描述）\n", "| 运行 | 岗位 | 成功 | 两次都失败 | 格式第一次就通过 | 输入 token 中位数 | 输出 token 中位数 |",
         "|---|---:|---:|---:|---:|---:|---:|"]
    L += [f"| `{l}` | {v['docs']} | {v['succeeded']} | {v['failed_both']} | {v['first_pass_share']} | {v['median_input_tokens']} | "
          f"{v['median_output_tokens']} |" for l, v in s["runs"].items()]
    L += ["\n## 试跑（state.json）\n", "```", json.dumps(s["pilot"], ensure_ascii=False, indent=1), "```"]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run_qwen() -> int:
    state = json.load(io.open(T55_STATE, encoding="utf-8")) if os.path.exists(T55_STATE) else {}
    qwen_pair()                                       # 没有记录或没做成就停下
    per = {d: run(d, "qwen") for d in ("ss", "nyc", "uj")}
    s = qwen_summary(per, state)
    json.dump(s, io.open(os.path.join(paths.ARTIFACTS, "t47_qwen_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_summary_md(s, os.path.join(paths.ARTIFACTS, "t47_qwen_summary.md"))
    print(f"已写出 artifacts/t47_qwen_summary.{{md,json}}：Q1 {s['Q1']['holds']}，Q2 {s['Q2']['n_holds']}/3 → 支持 {s['Q2']['supported']}")
    return 0


T61_STATE = os.path.join(EN, "runs", "_t61_C2", "state.json")     # T61 改动 1：t62_modelscope.py --import-results 放进来的第 C2 组记录


def run_qwen35(state_path: str | None = None) -> int:
    """T61（探索性，只描述）：Qwen3-8B → Qwen3.5-9B，三份数据的 E2/E2′、E-H8c，NYC 上对照 Qwen3.5-9B 的 r1 对 r2。"""
    state_path = state_path or T61_STATE
    if not os.path.exists(state_path):
        raise SystemExit("没有 T61 的记录：先用 t59_modelscope.py --import-results 导入魔搭第 C 组的结果")
    state = json.load(io.open(state_path, encoding="utf-8"))
    if state.get("stopped"):
        raise SystemExit(f"T61 停在「{state['stopped']}」：Qwen3.5-9B 没有跑起来，没有可分析的")
    per = {d: run(d, "qwen35") for d in ("ss", "nyc", "uj")}
    s = qwen_summary(per, {**state, "pair": "main"})
    json.dump(s, io.open(os.path.join(paths.ARTIFACTS, "t47_qwen35_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_summary_md(s, os.path.join(paths.ARTIFACTS, "t47_qwen35_summary.md"), "qwen35")
    print(f"已写出 artifacts/t47_qwen35_summary.{{md,json}}（探索性）：Q1 {s['Q1']['holds']}，E-H8c {s['Q2']['n_holds']}/3")
    return 0


def self_test() -> int:
    import random
    assert norm_en("  Team-work. ") == "team-work" and norm_en("“Python”") == "python" and norm_en("Problem   Solving!") == "problem solving"
    assert t43.category_en("teamwork") == "social" and t43.category_en("attention to detail") == "character"
    rng = random.Random(3)
    A, B = [], []
    for _ in range(400):                                                  # 软技能在 B 里少抽一半，技术技能、领域技能不变
        s = {n for n in ("teamwork", "communication", "attention to detail", "reliability", "python", "sql", "excel",
                         "welding") if rng.random() < 0.3}
        A.append(s)
        B.append({n for n in s if n not in ("teamwork", "communication", "attention to detail", "reliability") or rng.random() < 0.5})
    o = e2(A, B)
    sig = {r["unit"] for r in o["skills"] if r["significant"]}
    assert {"teamwork", "communication", "attention to detail", "reliability"} <= sig and not sig & {"python", "sql", "excel"}, sig
    assert o["E_H8c"]["holds"], o["E_H8c"]
    o2 = e2(A, A)
    assert o2["skills_significant"] == 0 and not o2["E_H8c"]["holds"], "同一份读数不应有显著差异"
    qwen_self_test(rng)
    print("自检通过：植入的软技能偏移被检出、技术技能不报；E-H8c 判定正确；同一份读数没有显著差异；"
          "Qwen 那一对的取 label、Q1、Q2、描述和整个流程正确，GLM 一对的 label 不变")
    return 0


def qwen_self_test(rng) -> None:
    """--pair qwen：label 取法、Q1 的 Fisher、Q2 的 2/3，用临时目录把整个流程走一遍（不碰真实数据和 artifacts）。"""
    import tempfile
    global EN, T55_STATE
    assert labels("nyc") == ("nyc_glm47_r1", "nyc_glm53_r1", "GLM-4.7-Flash", "GLM-5.3-Flash")
    t55 = _load("t55", "t55_qwen_pair.py")
    assert QWEN_PAIRS == t55.PAIRS and all(t55.MODELS[k]["repo"] == "Qwen/" + v for k, v in QWEN.items())
    assert rerun_test({"skills_significant": 12, "skills_tested": 60}, {"skills_significant": 0, "skills_tested": 60})["holds"]
    assert not rerun_test({"skills_significant": 3, "skills_tested": 60}, {"skills_significant": 3, "skills_tested": 60})["holds"]
    saved = EN, T55_STATE, paths.ARTIFACTS
    tmp = tempfile.mkdtemp(prefix="t47_qwen_")
    EN, T55_STATE, paths.ARTIFACTS = tmp, os.path.join(tmp, "runs", "_t55", "state.json"), os.path.join(tmp, "artifacts")
    try:
        os.makedirs(os.path.join(tmp, "runs", "_t55"))
        os.makedirs(paths.ARTIFACTS)
        try:
            qwen_pair()
            raise AssertionError("没有 state.json 时应停下")
        except SystemExit:
            pass
        json.dump({"pair": "fallback", "pilot": {"qwen35_9b": {"feasible": False}}}, io.open(T55_STATE, "w", encoding="utf-8"))
        assert labels("uj", "qwen") == ("uj_qwen25_7b_r1", "uj_qwen3_8b_r1", "Qwen2.5-7B-Instruct", "Qwen3-8B")
        soft, tech = ["teamwork", "communication", "attention to detail", "reliability"], ["python", "sql", "excel"]
        for d, (docs_file, *_rest) in DATA.items():
            n = 300
            with io.open(os.path.join(tmp, docs_file), "w", encoding="utf-8") as f:
                f.writelines(json.dumps({"record_id": f"{d}{i}"}) + "\n" for i in range(n))
            base = [{x for x in soft + tech if rng.random() < 0.3} for _ in range(n)]
            moved = d != "uj"                         # ss、nyc 植入软技能偏移，uj 不植入：Q2 应是 2/3
            runs = {f"{d}_qwen25_7b_r1": base,
                    f"{d}_qwen3_8b_r1": [{x for x in s if x not in soft or not moved or rng.random() < 0.4} for s in base]}
            if d == "nyc":
                runs["nyc_qwen3_8b_r2"] = runs["nyc_qwen3_8b_r1"]
            for label, sets in runs.items():
                with io.open(os.path.join(tmp, "runs", f"{label}.jsonl"), "w", encoding="utf-8") as f:
                    for i, s in enumerate(sets):
                        failed = i == 0 and label.endswith("_r1")
                        f.write(json.dumps({"record_id": f"{d}{i}", "status": "failed" if failed else "succeeded",
                                            "skills": [] if failed else [{"name": x, "evidence": x} for x in sorted(s)],
                                            "input_tokens": 100 + i, "output_tokens": 50}) + "\n")
                        os.makedirs(os.path.join(tmp, "runs", "_raw", label), exist_ok=True)
                        with io.open(os.path.join(tmp, "runs", "_raw", label, f"{d}{i}.jsonl"), "w", encoding="utf-8") as g:
                            g.writelines(json.dumps({"status": 200}) + "\n" for _ in range(1 + (i % 4 == 1)))
        assert run_qwen() == 0
        s = json.load(io.open(os.path.join(paths.ARTIFACTS, "t47_qwen_summary.json"), encoding="utf-8"))
        assert s["Q1"]["holds"] and s["Q1"]["rerun_significant"] == 0, s["Q1"]
        assert s["Q2"]["holds_in"] == ["ss", "nyc"] and s["Q2"]["supported"], s["Q2"]
        assert s["rerun_identical"]["identical"] == s["rerun_identical"]["both_ok"] == 299, s["rerun_identical"]
        prof = s["runs"]["nyc_qwen25_7b_r1"]
        assert prof["failed_both"] == 1 and prof["succeeded"] == 299 and 0.7 < prof["first_pass_share"] < 0.8, prof
        assert os.path.exists(os.path.join(paths.ARTIFACTS, "t47_e2_uj_qwen.md")) and s["pilot"]["qwen35_9b"]["feasible"] is False
        # --pair qwen35（T61）：旧 = 上面那份 Qwen3-8B r1，新 = Qwen3.5-9B；只在 ss 上植入软技能偏移
        assert labels("ss", "qwen35") == ("ss_qwen3_8b_r1", "ss_qwen35_9b_r1", "Qwen3-8B", "Qwen3.5-9B")
        st61 = os.path.join(tmp, "runs", "_t59_C", "state.json")
        try:
            run_qwen35(st61)
            raise AssertionError("没有 T61 的记录时应停下")
        except SystemExit:
            pass
        for d in DATA:
            old = [json.loads(l) for l in io.open(os.path.join(tmp, "runs", f"{d}_qwen3_8b_r1.jsonl"), encoding="utf-8")]
            outs = {f"{d}_qwen35_9b_r1": old} | ({"nyc_qwen35_9b_r2": old} if d == "nyc" else {})
            for label, rows in outs.items():
                with io.open(os.path.join(tmp, "runs", f"{label}.jsonl"), "w", encoding="utf-8") as f:
                    for r in rows:
                        if d == "ss" and r["status"] == "succeeded":
                            r = {**r, "skills": [x for x in r["skills"] if x["name"] not in soft or rng.random() < 0.3]}
                        f.write(json.dumps({**r, "status": "succeeded"} if r["status"] == "failed" else r) + "\n")
        os.makedirs(os.path.dirname(st61))
        json.dump({"arm": "C", "rung": [12288, []], "pilot": {"qwen35_9b": {"feasible": True}}}, io.open(st61, "w", encoding="utf-8"))
        assert run_qwen35(st61) == 0
        s35 = json.load(io.open(os.path.join(paths.ARTIFACTS, "t47_qwen35_summary.json"), encoding="utf-8"))
        assert s35["old"] == "Qwen3-8B" and s35["new"] == "Qwen3.5-9B" and s35["Q2"]["holds_in"] == ["ss"], s35["Q2"]
        assert os.path.exists(os.path.join(paths.ARTIFACTS, "t47_e2_nyc_qwen35.json"))
        assert json.load(io.open(os.path.join(paths.ARTIFACTS, "t47_qwen_summary.json"), encoding="utf-8")) == s, "T55 的结果不应被改动"
        json.dump({"arm": "C", "stopped": "qwen35_9b infeasible"}, io.open(st61, "w", encoding="utf-8"))
        try:
            run_qwen35(st61)
            raise AssertionError("T61 没跑起来时应停下")
        except SystemExit:
            pass
        json.dump({"pair": "main", "stopped": "qwen3_8b infeasible"}, io.open(T55_STATE, "w", encoding="utf-8"))
        try:
            qwen_pair()
            raise AssertionError("T55 没做成时应停下")
        except SystemExit:
            pass
    finally:
        EN, T55_STATE, paths.ARTIFACTS = saved


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", choices=sorted(DATA) + ["all"])
    ap.add_argument("--pair", choices=["glm", "qwen", "qwen35"], default="glm",
                    help="glm = T43 的 GLM 一对；qwen = T55；qwen35 = T61（Qwen3-8B → Qwen3.5-9B，探索性）")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.data and a.final):
        raise SystemExit("需要 --data，并加 --final 确认这是计划规定的那一次分析")
    if a.pair in ("qwen", "qwen35"):
        if a.data != "all":
            raise SystemExit("Qwen 的一对三份数据一起做：用 --data all")
        return run_qwen() if a.pair == "qwen" else run_qwen35()
    if a.data == "all":
        raise SystemExit("GLM 一对每份数据各自分析：--data ss|nyc|uj")
    run(a.data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""T52 · 人都说不准的，换模型也最容易变（只描述，T33 分析计划改动 11）

按类别（T40 的 category()）把三件事放进一张表：
  人工一致性：T5 的 67 条双标上，类别层 = 两人都提到这一类的岗位 ÷ 至少一人提到的；
      技能层 = 这一类里两人都写了的技能之和 ÷ 至少一人写了的技能之和（技能用 T17 的 skill_keys）；
  照抄率：T5 上这一类技能在岗位原文里逐字出现的比例（T35 的 verbatim()），人工首标、DeepSeek、GLM-5.3 r1、4B r1 各一个，
      只用四个来源都有的岗位；
  换模型的移动：文档池上这一类的岗位占比 A、B 和差（与 H8c 同一段代码：t42 的 mcnemar_table），
      以及这一类冻结技能的逐技能读数相关 ρ 的中位数（t42 的 phi，两把尺子各 ≥ 10 次，同 H8a）。
另按 S（social、character）、T（computer、software）两组汇总；跨类别报 Spearman（只描述，不报 p 值），
只用双标里这一类至少被提到 20 次、而且至少 3 个技能有 ρ 的类别。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t52_mechanism.py --export data/annotation_results/T5_export_20261028-2256.json --pair glm
  python scripts/t52_mechanism.py --export ... --pair 4b        文档池跑完后
  python scripts/t52_mechanism.py --self-test
输出：artifacts/t52_mechanism_<pair>.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import datetime
import importlib.util
import io
import json
import os
import statistics
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
MIN_MENTIONS, MIN_RHO_SKILLS = 20, 3
GROUPS = {"S": ("social", "character"), "T": ("computer", "software")}


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")           # 带进 t35（含 t17）、t42（含 t34、t40）和老师的运行名
t35, t42, t17 = t46.t35, t46.t42, t46.t17
t40, t34 = t42.t40, t42.t34
t50 = _load("t50", "t50_critical_window.py")    # 文档池上 B 的运行文件
MODELS = {"DeepSeek": t46.TEACHER, "GLM-5.3": "T8_glm53flash_r1", "4B": "4b_ckpt2100_T5_r1"}


def human_agreement(dbl: dict) -> dict:
    """dbl：{岗位: (标注员 1 的技能集合, 标注员 2 的)}。"""
    acc = collections.defaultdict(lambda: collections.Counter())
    for s1, s2 in dbl.values():
        c1, c2 = collections.defaultdict(set), collections.defaultdict(set)
        for k in s1:
            c1[t40.category(k)].add(k)
        for k in s2:
            c2[t40.category(k)].add(k)
        for c in set(c1) | set(c2):
            a, b = c1.get(c, set()), c2.get(c, set())
            acc[c].update(docs_either=1, docs_both=int(bool(a and b)), skills_both=len(a & b), skills_either=len(a | b),
                          mentions=len(a) + len(b))
    return {c: dict(v) for c, v in acc.items()}


def agreement_rates(v: dict) -> dict:
    return {"cat_agree": round(v["docs_both"] / v["docs_either"], 3) if v.get("docs_either") else None,
            "skill_agree": round(v["skills_both"] / v["skills_either"], 3) if v.get("skills_either") else None}


def verbatim_counts(sets_by_doc: dict, meta: dict) -> dict:
    """{类别: [逐字出现的个数, 总个数]}。"""
    out = collections.defaultdict(lambda: [0, 0])
    for rid, ks in sets_by_doc.items():
        vb = t35.verbatim(ks, meta[rid]["jd_text"])
        for k in ks:
            o = out[t40.category(k)]
            o[0] += k in vb
            o[1] += 1
    return dict(out)


def pool_shift(A: list, B: list, frozen: list) -> tuple:
    ka = [{t40.category(k) for k in s} for s in A]
    kb = [{t40.category(k) for k in s} for s in B]
    rows = t42.mcnemar_table(ka, kb, sorted(set().union(*ka, *kb)), 1)
    rho = collections.defaultdict(list)
    for s in frozen:
        r = t42.phi(A, B, s)
        if r is not None:
            rho[t40.category(s)].append(r)
    shift = {r["unit"]: {"rate_A": round(r["rate_A"], 4), "rate_B": round(r["rate_B"], 4), "diff": round(r["diff"], 4),
                         "significant": bool(r["significant"])} for r in rows}
    return shift, dict(rho)


def spearman(x: list, y: list) -> float | None:
    if len(x) < 3:
        return None
    rank = lambda v: np.argsort(np.argsort(v, kind="stable"), kind="stable").astype(float)   # noqa: E731  并列很少，不做平均秩
    return round(float(np.corrcoef(rank(np.array(x)), rank(np.array(y)))[0, 1]), 3)


def assemble(hum: dict, verb: dict, shift: dict, rho: dict) -> dict:
    cats = sorted(set(hum) | set(shift), key=lambda c: -hum.get(c, {}).get("mentions", 0))
    table = []
    for c in cats:
        h = hum.get(c, {})
        table.append({"category": c, "mentions": h.get("mentions", 0), **agreement_rates(h),
                      "verbatim": {m: round(v[c][0] / v[c][1], 3) if c in v and v[c][1] else None for m, v in verb.items()},
                      "verbatim_n": {m: v[c][1] if c in v else 0 for m, v in verb.items()},
                      **shift.get(c, {}), "rho_median": round(statistics.median(rho[c]), 3) if rho.get(c) else None,
                      "rho_n": len(rho.get(c, []))})
    groups = {}
    for g, members in GROUPS.items():
        hs = collections.Counter()
        for c in members:
            hs.update(hum.get(c, {}))
        vb = {m: [sum(v[c][i] for c in members if c in v) for i in (0, 1)] for m, v in verb.items()}
        rs = [r for c in members for r in rho.get(c, [])]
        groups[g] = {**agreement_rates(hs), "verbatim": {m: round(a / n, 3) if n else None for m, (a, n) in vb.items()},
                     "rho_median": round(statistics.median(rs), 3) if rs else None, "rho_n": len(rs)}
    used = [r for r in table if r["mentions"] >= MIN_MENTIONS and r["rho_n"] >= MIN_RHO_SKILLS and r["skill_agree"] is not None]
    old = next(iter(verb)) if verb else None
    corr = {"categories": [r["category"] for r in used],
            "human_skill_agree_vs_rho": spearman([r["skill_agree"] for r in used], [r["rho_median"] for r in used]),
            "verbatim_old_vs_rho": spearman([r["verbatim"][old] or 0 for r in used], [r["rho_median"] for r in used]) if old else None,
            "human_skill_agree_vs_abs_diff": spearman([r["skill_agree"] for r in used], [-abs(r.get("diff", 0)) for r in used])}
    return {"table": table, "groups": groups, "spearman": corr}


def run(export: str, pair: str) -> int:
    ids = t34.pool_ids()
    b = t34.b_readings(t50.B_RUNS[pair])
    if len(b) < len(ids):
        raise SystemExit(f"文档池上 B 只读了 {len(b)}/{len(ids)} 条：跑完后再算")
    gold, preds, meta = t17.parse_export(export), t17.load_predictions(), t17.docs_meta()
    dbl = {rid: (a[0]["skills"], a[1]["skills"]) for rid, a in gold.items() if len(a) >= 2}
    common = sorted(set(gold).intersection(*(preds[n] for n in MODELS.values())) & set(meta))
    sources = {"DeepSeek": {i: preds[MODELS["DeepSeek"]][i]["_skills"] for i in common},
               "人工首标": {i: gold[i][0]["skills"] for i in common},
               "GLM-5.3": {i: preds[MODELS["GLM-5.3"]][i]["_skills"] for i in common},
               "4B": {i: preds[MODELS["4B"]][i]["_skills"] for i in common}}
    verb = {m: verbatim_counts(s, meta) for m, s in sources.items()}            # 第一个是旧尺子 DeepSeek，跨类别相关用它
    a = t34.archived_a(ids)
    frozen = json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"]
    shift, rho = pool_shift([a.get(i, set()) for i in ids], [b[i] for i in ids], frozen)
    o = {"pair": pair, "n_doubles": len(dbl), "n_t5_common": len(common), "n_pool": len(ids),
         **assemble(human_agreement(dbl), verb, shift, rho),
         "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "export": os.path.basename(export),
                  "min_mentions": MIN_MENTIONS, "min_rho_skills": MIN_RHO_SKILLS}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t52_mechanism_{pair}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t52_mechanism_{pair}.md"))
    s = o["spearman"]
    print(f"已写出 artifacts/t52_mechanism_{pair}.{{md,json}}：{len(s['categories'])} 个类别；人工一致性对 ρ 的 Spearman "
          f"{s['human_skill_agree_vs_rho']}，照抄率对 ρ {s['verbatim_old_vs_rho']}")
    return 0


def write_md(o: dict, path: str) -> None:
    name = {"glm": "GLM-5.3-Flash", "4b": "4B（ckpt-2100）"}[o["pair"]]
    f = lambda v, d=3: "—" if v is None else f"{v:.{d}f}"   # noqa: E731
    src = list(next(iter(o["table"]))["verbatim"]) if o["table"] else []
    L = [f"# T52 · 人都说不准的，换模型也最容易变（只描述）：DeepSeek → {name}\n",
         f"> 由 `scripts/t52_mechanism.py` 生成，{o['meta']['run_at']}。按 `artifacts/t33_analysis_plan.md` 改动 11，只描述、不做判定。"
         f"人工一致性用 T5 的 {o['n_doubles']} 条双标（`{o['meta']['export']}`）；照抄率用 T5 上四个来源都有的 {o['n_t5_common']} 条；"
         f"移动用文档池 {o['n_pool']} 条。\n",
         "| 类别 | 双标提及 | 人工类别层 | 人工技能层 | 照抄率（" + "、".join(src) + "） | 文档池 A | B | 差 | ρ 中位数（技能数） |",
         "|---|---:|---:|---:|---|---:|---:|---:|---|"]
    for r in o["table"]:
        L.append(f"| {r['category']} | {r['mentions']} | {f(r['cat_agree'], 2)} | {f(r['skill_agree'], 2)} | "
                 + " / ".join(f(r["verbatim"][m], 2) for m in src)
                 + f" | {f(r.get('rate_A'))} | {f(r.get('rate_B'))} | {('%+.3f' % r['diff']) if 'diff' in r else '—'} | "
                 f"{f(r['rho_median'], 2)}（{r['rho_n']}） |")
    L += ["\n## 两组汇总\n", "| 组 | 人工类别层 | 人工技能层 | 照抄率（" + "、".join(src) + "） | ρ 中位数（技能数） |", "|---|---:|---:|---|---|"]
    for g, r in o["groups"].items():
        L.append(f"| {g} | {f(r['cat_agree'], 2)} | {f(r['skill_agree'], 2)} | " + " / ".join(f(r["verbatim"][m], 2) for m in src)
                 + f" | {f(r['rho_median'], 2)}（{r['rho_n']}） |")
    s = o["spearman"]
    L += [f"\n## 跨类别的 Spearman（只描述，{len(s['categories'])} 个类别：{', '.join(s['categories'])}）\n",
          f"- 人工技能层一致性对 ρ 中位数：{s['human_skill_agree_vs_rho']}",
          f"- 旧尺子（DeepSeek）的照抄率对 ρ 中位数：{s['verbatim_old_vs_rho']}",
          f"- 人工技能层一致性对移动的大小（取负的差的绝对值，越大越稳）：{s['human_skill_agree_vs_abs_diff']}"]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    dbl = {"d1": ({"python", "沟通能力"}, {"python", "沟通"}), "d2": ({"责任心"}, set()), "d3": (set(), {"java"})}
    h = human_agreement(dbl)
    cs, cc = t40.category("python"), t40.category("沟通能力")
    assert h[cs]["docs_either"] == 2 and h[cs]["docs_both"] == 1 and h[cs]["skills_both"] == 1 and h[cs]["skills_either"] == 2, h
    assert agreement_rates(h[cs]) == {"cat_agree": 0.5, "skill_agree": 0.5}
    assert h[cc]["skills_both"] == 0 or t40.category("沟通") != cc
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0 and spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    rng = np.random.default_rng(0)
    n = 400
    A = [{s for s, p in (("python", .3), ("沟通能力", .3)) if rng.random() < p} for _ in range(n)]
    B = [{s for s in x if s == "python" or rng.random() < 0.5} for x in A]       # 软技能在 B 里少抽一半
    shift, rho = pool_shift(A, B, ["python", "沟通能力"])
    assert rho[cs][0] > 0.99 and rho[cc][0] < 0.9 and shift[cc]["diff"] < -0.1 and abs(shift[cs]["diff"]) < 1e-9, (shift, rho)
    print(f"自检通过：人工一致性按类别计数正确；Spearman 方向正确；植入的软技能偏移在类别层和 ρ 上都看得到（{cs}、{cc}）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", help="T5 的 Label Studio 导出（与 T35 相同）")
    ap.add_argument("--pair", choices=sorted(t50.B_RUNS), default="glm")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.export:
        raise SystemExit("需要 --export")
    return run(a.export, a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

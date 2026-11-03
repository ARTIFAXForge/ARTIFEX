# -*- coding: utf-8 -*-
"""T49 · 英文 E3：NYC Jobs、USAJOBS 上的安慰剂（E3a）和真实月份对比（E3b）

按 artifacts/t43_generality_plan.md 第六节 E3a、E3b 和改动 5 执行。旧尺子 A = GLM-4.7-Flash，新尺子 B = GLM-5.3-Flash，
只用两边都成功的岗位。技能名用 t47 的 norm_en，类别用 t43 的 category_en（11 类关键词 + domain，共 12 类）。
  E3a 安慰剂：全部岗位随机对半分 R = 200 次（seed 20261104），比较 naive、remeasure、bridge_reg（窗 1 重抽 10%、30%、50%）
      报出至少一处假变化的分割比例。直接调用 t34 的 analyze()：与中文 T33 同一实现，含次数不够时改用 Fisher 精确检验。
      受控 = 比例 ≤ 0.081。判定：naive 不受控，bridge_reg 在重抽 ≥ 30% 时受控；技能层、类别层分别判。
  E3b 真实月份：NYC 2026-09 对 2026-10，USAJOBS 2025-03 对 2026-03。参照 = 两个月都用 B；naive = 早的月用 A、晚的月用 B；
      bridge_reg = 早的月用 A，再随机抽 30% 用 B 的读数（抽样重复 200 次，seed 20261107）。
      指标：判为显著变化的集合与参照的 Jaccard（两边都为空记 1）。判定：bridge 的平均 Jaccard 高于 naive；技能层、类别层分别报。
检验家族：技能层 = 任一把尺子在分析岗位上出现 ≥ 20 次的技能；类别层 = 全部 12 类。
每个数据集只分析一次，真跑要加 --final，两边的运行都要读完全部岗位。

--pair qwen 按 artifacts/t55_qwen_pair_plan.md 第四节 Q3 做 Qwen 那一对：A = 旧模型、B = 新模型（取自 T55 导入的
state.json，同 t47 --pair qwen），别的口径一字不改。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t49_english_e3.py --data nyc --final
  python scripts/t49_english_e3.py --data uj --final
  python scripts/t49_english_e3.py --pair qwen --data nyc --final     T55 的 Q3（USAJOBS 同理）
  python scripts/t49_english_e3.py --pair qwen35 --data nyc --final   T61（探索性，只描述；USAJOBS 同理）
  python scripts/t49_english_e3.py --self-test
输出：artifacts/t49_e3_<data>.{md,json}；Qwen 那一对是 t49_e3_<data>_qwen.{md,json}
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
EN = os.path.join(W, "data", "english")
DATA = {"nyc": ("nycjobs_docs.jsonl", "nyc_glm47_r1", "nyc_glm53_r1", "posting_date", "2026-09", "2026-10", "NYC Jobs"),
        "uj": ("usajobs_docs.jsonl", "uj_glm47_r1", "uj_glm53_r1", "month", "2025-03", "2026-03", "USAJOBS")}
R, SEED_A = 200, 20261104
REPS_B, SEED_B, FRAC_B = 200, 20261107, 0.3
MIN_SKILL = 20
FRACS = ("0.1", "0.3", "0.5")


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t34 = _load("t34", "t34_pool_placebo.py")      # analyze()、matrix()；t34.t32 是估计量、精确检验与 BH
t32 = t34.t32
t43 = _load("t43", "t43_english.py")          # category_en()
t47 = _load("t47", "t47_english_pairs.py")    # norm_en()、读运行结果
CATS = [c for c, _ in t43.EN_RULES] + ["domain"]


def skill_family(A: list, B: list) -> list:
    ca, cb = collections.Counter(s for x in A for s in x), collections.Counter(s for x in B for s in x)
    return sorted({s for c in (ca, cb) for s, v in c.items() if v >= MIN_SKILL})


def e3a(A: np.ndarray, B: np.ndarray, r: int = R) -> dict:
    cell = next(iter(t34.analyze(A, B, sizes=(None,), r=r, seed=SEED_A).values()))
    ok = 0.05 + 2 * (0.05 * 0.95 / r) ** 0.5
    naive_bad = cell["0.3"]["naive"]["share_splits_any"] > ok
    reg_ok = all(cell[f]["bridge_reg"]["share_splits_any"] <= ok for f in ("0.3", "0.5"))
    return {"threshold": round(ok, 4), "units": A.shape[1], "naive_uncontrolled": naive_bad,
            "bridge_reg_controlled_ge30": reg_ok, "holds": naive_bad and reg_ok, "cells": cell}


def jaccard(x: set, y: set) -> float:
    return len(x & y) / len(x | y) if x | y else 1.0


def e3b(A: np.ndarray, B: np.ndarray, early: list, late: list, units: list, reps: int = REPS_B) -> dict:
    t32.K = A.shape[1]
    A1, B1, B2 = A[early], B[early], B[late]
    rng = np.random.default_rng(SEED_B)
    Y1, Y2 = np.zeros_like(A1), np.zeros_like(B2)            # 没有金标准：method_z 的 gold_ppi 不用
    js = []
    for _ in range(reps):
        z, _ = t32.method_z(rng, A1, B1, B2, Y1, Y2, FRAC_B, m_gold=2)
        sig = {m: {units[int(k[1:])] for k in t32.bh(t32.pvalues(z[m]))} for m in ("naive", "remeasure", "bridge_reg")}
        js.append(jaccard(sig["bridge_reg"], sig["remeasure"]))
    ref, naive = sig["remeasure"], sig["naive"]                # 这两个不随抽样变
    jn = jaccard(naive, ref)
    return {"n_early": len(early), "n_late": len(late), "units": len(units), "reference": sorted(ref),
            "naive_extra": sorted(naive - ref), "naive_missed": sorted(ref - naive), "naive_jaccard": round(jn, 4),
            "bridge_jaccard_mean": round(float(np.mean(js)), 4),
            "bridge_jaccard_p10_p90": [round(float(np.quantile(js, q)), 4) for q in (0.1, 0.9)],
            "holds": bool(np.mean(js) > jn)}


def analyze(A_sets: list, B_sets: list, months: list, early_m: str, late_m: str, r: int = R, reps: int = REPS_B) -> dict:
    skills = skill_family(A_sets, B_sets)
    ka = [{t43.category_en(s) for s in x} for x in A_sets]
    kb = [{t43.category_en(s) for s in x} for x in B_sets]
    early = [i for i, m in enumerate(months) if m == early_m]
    late = [i for i, m in enumerate(months) if m == late_m]
    out = {}
    for level, units, a, b in (("skill", skills, A_sets, B_sets), ("category", CATS, ka, kb)):
        A, B = t34.matrix(a, units), t34.matrix(b, units)
        out[level] = {"E3a": e3a(A, B, r), "E3b": e3b(A, B, early, late, units, reps)}
    return out


def run(data: str, pair: str = "glm") -> int:
    docs_file, _, _, month_key, early_m, late_m, title = DATA[data]
    a, b, name_a, name_b = t47.labels(data, pair)
    docs = [json.loads(l) for l in io.open(os.path.join(EN, docs_file), encoding="utf-8") if l.strip()]
    (ra, na), (rb, nb) = t47.readings(a), t47.readings(b)
    if na < len(docs) or nb < len(docs):
        raise SystemExit(f"{a} 读了 {na}、{b} 读了 {nb}，要 {len(docs)}：按计划两边都跑完后才分析一次")
    keep = [d for d in docs if d["record_id"] in ra and d["record_id"] in rb]
    o = {"data": data, "title": title, "a": a, "b": b, "n_docs": len(keep), "failed_a": na - len(ra), "failed_b": nb - len(rb),
         "months": [early_m, late_m],
         **analyze([ra[d["record_id"]] for d in keep], [rb[d["record_id"]] for d in keep],
                   [d[month_key][:7] for d in keep], early_m, late_m),
         "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "R": R, "seed_e3a": SEED_A,
                  "reps_e3b": REPS_B, "seed_e3b": SEED_B, "frac_e3b": FRAC_B, "min_skill": MIN_SKILL}}
    tag = {"glm": "", "qwen": "_qwen", "qwen35": "_qwen35"}[pair]
    if pair in ("qwen", "qwen35"):
        o.update(pair=pair, name_a=name_a, name_b=name_b)
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t49_e3_{data}{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t49_e3_{data}{tag}.md"))
    print(f"已写出 artifacts/t49_e3_{data}{tag}.{{md,json}}：E3a 技能层 {o['skill']['E3a']['holds']}、类别层 {o['category']['E3a']['holds']}；"
          f"E3b 技能层 {o['skill']['E3b']['holds']}、类别层 {o['category']['E3b']['holds']}")
    return 0


def write_md(o: dict, path: str) -> None:
    yes = lambda v: "是" if v else "否"   # noqa: E731
    names = {"skill": "技能层", "category": "类别层"}
    pair = o.get("pair")
    who = {"qwen": "Qwen 那一对（T55）的 E3", "qwen35": "Qwen3.5-9B 探索组（T61）的 E3，只描述"}.get(pair, "英文 E3")
    L = [f"# T49 · {who}：{o['title']} 上的桥接验证\n",
         f"> 由 `scripts/t49_english_e3.py` 生成，{o['meta']['run_at']}。"
         + {"qwen": "按 `artifacts/t55_qwen_pair_plan.md` 第四节 Q3 执行（口径同 T43 第六节与改动 5），只分析这一次。",
            "qwen35": "按 `artifacts/t61_qwen35_exploratory_plan.md` 执行（探索性，口径同 T43 第六节与改动 5），只分析这一次。"}.get(
             pair, "按 `artifacts/t43_generality_plan.md` 第六节与改动 5 执行，只分析这一次。")
         + f"A = `{o['a']}`（{o.get('name_a', 'GLM-4.7-Flash')}，旧），B = `{o['b']}`（{o.get('name_b', 'GLM-5.3-Flash')}，新）；"
         f"两边都成功的岗位 {o['n_docs']} 份"
         f"（失败：A {o['failed_a']}、B {o['failed_b']}）。\n",
         f"## E3a 安慰剂（随机对半分 {o['meta']['R']} 次，真实变化为零）\n",
         "报出至少一处假变化的分割比例（平均假变化数）。受控 = 比例 ≤ 阈值。\n",
         "| 层 | 检验单位数 | naive | remeasure | bridge_reg 10% | bridge_reg 30% | bridge_reg 50% | 阈值 | naive 不受控 | bridge_reg ≥30% 受控 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---|---|"]
    for lv in ("skill", "category"):
        e, c = o[lv]["E3a"], o[lv]["E3a"]["cells"]
        cell = lambda f, m: f"{c[f][m]['share_splits_any']:.3f}（{c[f][m]['mean_false_changes']:.2f}）"   # noqa: E731
        L.append(f"| {names[lv]} | {e['units']} | {cell('0.3', 'naive')} | {cell('0.3', 'remeasure')} | "
                 + " | ".join(cell(f, "bridge_reg") for f in FRACS)
                 + f" | {e['threshold']} | {yes(e['naive_uncontrolled'])} | {yes(e['bridge_reg_controlled_ge30'])} |")
    L += [f"\n## E3b 真实月份对比（{o['months'][0]} 对 {o['months'][1]}）\n",
          f"参照 = 两个月都用 B。bridge_reg 在早的月里随机抽 {int(o['meta']['frac_e3b'] * 100)}% 用 B 的读数，抽样重复 {o['meta']['reps_e3b']} 次。\n",
          "| 层 | 岗位（早/晚） | 参照的显著个数 | naive 多报 | naive 漏报 | naive 的 Jaccard | bridge 的平均 Jaccard [P10, P90] | bridge 更接近参照 |",
          "|---|---|---:|---:|---:|---:|---|---|"]
    for lv in ("skill", "category"):
        e = o[lv]["E3b"]
        L.append(f"| {names[lv]} | {e['n_early']}/{e['n_late']} | {len(e['reference'])} | {len(e['naive_extra'])} | {len(e['naive_missed'])} | "
                 f"{e['naive_jaccard']:.3f} | {e['bridge_jaccard_mean']:.3f} [{e['bridge_jaccard_p10_p90'][0]:.3f}, "
                 f"{e['bridge_jaccard_p10_p90'][1]:.3f}] | {yes(e['holds'])} |")
    e = o["category"]["E3b"]
    L += ["", f"类别层：参照判为显著的 {', '.join(e['reference']) or '无'}；naive 多报 {', '.join(e['naive_extra']) or '无'}；"
          f"naive 漏报 {', '.join(e['naive_missed']) or '无'}。技能层的名单见 JSON。"]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    """合成数据：A 对前 6 个「软」技能漏抽一半，B 不漏；晚的月里 hard_0 的真实出现率翻倍。"""
    rng = np.random.default_rng(1)
    names = [f"soft_{j}" for j in range(6)] + [f"hard_{j}" for j in range(14)]
    n, k = 2000, len(names)
    p = rng.uniform(0.08, 0.3, k)
    months = ["early"] * (n // 2) + ["late"] * (n // 2)
    truth = rng.random((n, k)) < p
    truth[n // 2:, 6] = rng.random(n // 2) < min(2 * p[6], 0.9)
    sens_a = np.where(np.arange(k) < 6, 0.45, 0.9)
    A = truth & (rng.random((n, k)) < sens_a)
    B = truth & (rng.random((n, k)) < 0.9)
    to_sets = lambda M: [{names[j] for j in np.flatnonzero(row)} for row in M]   # noqa: E731
    sk = analyze(to_sets(A), to_sets(B), months, "early", "late", r=40, reps=20)["skill"]
    assert sk["E3a"]["naive_uncontrolled"], sk["E3a"]["cells"]["0.3"]["naive"]
    assert sk["E3a"]["cells"]["0.5"]["bridge_reg"]["share_splits_any"] <= 0.15, sk["E3a"]["cells"]["0.5"]["bridge_reg"]
    b = sk["E3b"]
    assert "hard_0" in b["reference"] and set(b["naive_extra"]) >= {f"soft_{j}" for j in range(6)}, b
    assert b["holds"] and b["bridge_jaccard_mean"] > 0.6, b
    assert all(t47.labels(d)[:2] == DATA[d][1:3] for d in DATA)     # GLM 一对的 label 不因 --pair 改变
    assert all(t47.labels(d, "qwen35")[:2] == (f"{d}_qwen3_8b_r1", f"{d}_qwen35_9b_r1") for d in DATA)   # T61
    print(f"自检通过：naive 在安慰剂里不受控、bridge_reg 受控；真实月份里 naive 多报 {len(b['naive_extra'])} 个、"
          f"Jaccard {b['naive_jaccard']}，bridge 平均 {b['bridge_jaccard_mean']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", choices=sorted(DATA))
    ap.add_argument("--pair", choices=["glm", "qwen", "qwen35"], default="glm",
                    help="glm = T43 的 GLM 一对；qwen = T55；qwen35 = T61（Qwen3-8B → Qwen3.5-9B，探索性）")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.data and a.final):
        raise SystemExit("需要 --data，并加 --final 确认这是计划规定的那一次分析")
    return run(a.data, a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

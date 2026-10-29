# -*- coding: utf-8 -*-
"""T47 · 英文复现：同一批英文岗位上，换模型的读数差异（E2、E2′）

按 artifacts/t43_generality_plan.md 第四节（E2，SkillSpan）和第六节（E2′，NYC Jobs、USAJOBS）执行：
  - 逐技能配对 McNemar 精确检验（任一把尺子出现 ≥ 10 次，BH q = 0.05），报显著个数
  - 类别层按 H8c 的规则判定（E-H8c）：social、character 都显著，并且这两类里较小的差（绝对值）大于
    computer、software 里较大的那个
技能名：转小写、去掉首尾标点、合并空白（计划第三节）；类别用 t43_english.py 的 category_en()。
配对检验和 BH 与 H8c 用同一实现（t42 的 mcnemar_table）。每个数据集只分析一次，真跑要加 --final，
两边的运行都要读完全部岗位。E1（与 SkillSpan 专家标注的一致性）和 E3（安慰剂、真实月份对比）另做。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t47_english_pairs.py --data ss --final        SkillSpan：ss_glm47_r1 对 ss_glm53_r1
  python scripts/t47_english_pairs.py --data nyc --final       NYC Jobs
  python scripts/t47_english_pairs.py --data uj --final        USAJOBS
  python scripts/t47_english_pairs.py --self-test
输出：artifacts/t47_e2_<data>.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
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
    L = [f"# T47 · 英文复现：{o['title']}\n",
         f"> 由 `scripts/t47_english_pairs.py` 生成，{o['meta']['run_at']}。按 `artifacts/t43_generality_plan.md` 执行，只分析这一次。"
         f"A = `{o['a']}`（GLM-4.7-Flash），B = `{o['b']}`（GLM-5.3-Flash）；两边都成功的岗位 {o['n_docs']} 份。\n",
         f"- **逐技能**：任一把尺子出现 ≥ {MIN_EVENTS} 次的 {o['skills_tested']} 个技能里，{o['skills_significant']} 个抽取率显著不同（BH 5%）。",
         f"- **E-H8c（类别层只有软技能类别明显移动）**：{yes(o['E_H8c']['holds'])}。\n",
         "## 类别层\n", "| 类别 | A | B | 差 | p | BH 显著 |", "|---|---:|---:|---:|---:|---|"]
    L += [f"| {r['unit']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} | {yes(r['significant'])} |"
          for r in o["E_H8c"]["categories"]]
    L += ["\n## 显著的技能\n", "| 技能 | 类别 | A | B | 差 | p |", "|---|---|---:|---:|---:|---:|"]
    L += [f"| {r['unit']} | {r['category']} | {r['rate_A']:.3f} | {r['rate_B']:.3f} | {r['diff']:+.3f} | {r['p']} |"
          for r in o["skills"] if r["significant"]]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def run(data: str) -> int:
    docs_file, a, b, title = DATA[data]
    ids_all = [json.loads(l)["record_id"] for l in io.open(os.path.join(EN, docs_file), encoding="utf-8") if l.strip()]
    (ra, na), (rb, nb) = readings(a), readings(b)
    if na < len(ids_all) or nb < len(ids_all):
        raise SystemExit(f"{a} 读了 {na}、{b} 读了 {nb}，要 {len(ids_all)}：按计划两边都跑完后才分析一次")
    ids = [i for i in ids_all if i in ra and i in rb]
    o = {"data": data, "title": title, "a": a, "b": b, **e2([ra[i] for i in ids], [rb[i] for i in ids]),
         "failed_a": na - len(ra), "failed_b": nb - len(rb), "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds")}}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t47_e2_{data}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t47_e2_{data}.md"))
    print(f"已写出 artifacts/t47_e2_{data}.{{md,json}}：{o['skills_significant']}/{o['skills_tested']} 个技能显著，E-H8c {o['E_H8c']['holds']}")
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
    print("自检通过：植入的软技能偏移被检出、技术技能不报；E-H8c 判定正确；同一份读数没有显著差异")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", choices=sorted(DATA))
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.data and a.final):
        raise SystemExit("需要 --data，并加 --final 确认这是计划规定的那一次分析")
    return run(a.data)


if __name__ == "__main__":
    raise SystemExit(main())

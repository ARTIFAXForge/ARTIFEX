# -*- coding: utf-8 -*-
"""T38 · 按 JD 写明的年限给全语料定等级：在几千条上、不受锚定影响地复验「等级向中间压缩」

S9 只在第一轮人工复核的 1,622 条上看过等级偏差，而那批复核是看着模型答案做的（锚定）。
这里用 S9 同一套确定性规则（年限下限 → 等级：实习 intern；应届/不限、1–2 年 junior；3–4 年 intermediate；
5–7 年 senior；8 年以上 expert），在语料里所有由 deepseek-v4-flash 抽取、JD 写明了年限或实习、应届线索的岗位上，
看模型给的等级与规则的差：低年限档模型偏高、高年限档模型偏低 = 两端向中间压缩。

规则本身先在 T5 上验证：写明年限的那些岗位，人工是按《标注细则》判的，规则与人工首标的一致率要足够高，
规则才能当伪金标准用（可选，给 --export 时做）。
用法（在 paper/ 下，用后端的 Python）：
  python scripts/t38_year_rule_levels.py [--export data/annotation_results/T5_export_20261028-2256.json]
输出：artifacts/t38_year_rule_levels.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
OUT = paths.ARTIFACTS
CORPUS = paths.external("corpus")
MODEL = "deepseek-v4-flash"

_spec = importlib.util.spec_from_file_location("s9", os.path.join(W, "scripts", "s9_level_definition.py"))
s9 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s9)                     # 复用年限抽取、分档与映射（与 S9、T17 同一套）


def jd_text(r: dict) -> str:
    cr = r.get("cleaning_result") or {}
    return "\n".join(s.get("text", "") for s in cr.get("segments") or [] if s.get("kind") != "title")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", help="T5 的 Label Studio 导出：先在 T5 上验证规则与人工首标的一致率")
    a = ap.parse_args()
    by = collections.defaultdict(list)
    n_all = 0
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("model_name") != MODEL:
            continue
        n_all += 1
        b = s9.bucket(r.get("title") or (r.get("cleaning_result") or {}).get("normalized_title") or "", jd_text(r))
        lv = (r.get("annotation") or {}).get("level")
        by[b].append(lv)
    o = {"model": MODEL, "records": n_all, "buckets": {}}
    explicit = 0
    for b in s9.BUCKETS:
        lv = [x for x in by.get(b, []) if x in s9.ORDER]
        rule = s9.MAPPING.get(b)
        row = {"n": len(by.get(b, [])), "rule_level": rule, "model_dist": dict(collections.Counter(lv).most_common())}
        if rule:
            explicit += row["n"]
            diffs = [s9.ORDER[x] - s9.ORDER[rule] for x in lv]
            row["model_matches_rule"] = round(sum(d == 0 for d in diffs) / len(diffs), 4) if diffs else None
            row["model_above_rule"] = round(sum(d > 0 for d in diffs) / len(diffs), 4) if diffs else None
            row["model_below_rule"] = round(sum(d < 0 for d in diffs) / len(diffs), 4) if diffs else None
            row["mean_model_minus_rule"] = round(sum(diffs) / len(diffs), 3) if diffs else None
        o["buckets"][b] = row
    o["records_with_explicit_signal"] = explicit

    if a.export:
        spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
        t17 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t17)
        gold = t17.parse_export(a.export)
        meta = t17.docs_meta()
        pairs = collections.defaultdict(list)
        for rid, anns in gold.items():
            m = meta.get(rid)
            if not m:
                continue
            b = s9.bucket(m.get("title") or "", m.get("jd_text") or "")
            rule = s9.MAPPING.get(b)
            h = anns[0].get("level")
            if rule and h in s9.ORDER:
                pairs[b].append(h == rule)
        allp = [x for v in pairs.values() for x in v]
        o["rule_vs_t5_human"] = {"n": len(allp), "agreement": round(sum(allp) / len(allp), 4) if allp else None,
                                 "by_bucket": {b: {"n": len(v), "agreement": round(sum(v) / len(v), 4)} for b, v in pairs.items()}}

    json.dump(o, io.open(os.path.join(OUT, "t38_year_rule_levels.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    L = ["# T38 · 按 JD 写明的年限给全语料定等级\n",
         f"> 由 `scripts/t38_year_rule_levels.py` 生成。语料里由 {MODEL} 抽取的 {n_all:,} 条中，写明了年限、实习或应届线索的 "
         f"{explicit:,} 条按 S9 的确定性规则定等级（不受锚定影响），与模型给的等级对比。\n"]
    if "rule_vs_t5_human" in o:
        rv = o["rule_vs_t5_human"]
        L.append(f"**规则本身的验证**：在 T5 写明年限的 {rv['n']} 条上，规则与人工首标（盲标）一致 {rv['agreement']:.1%}。"
                 "各档：" + "；".join(f"{b} {v['agreement']:.0%}（n={v['n']}）" for b, v in rv["by_bucket"].items()) + "\n")
    L += ["| 年限档 | 条数 | 规则给的等级 | 模型与规则一致 | 模型偏高 | 模型偏低 | 模型减规则（平均档数） |",
          "|---|---:|---|---:|---:|---:|---:|"]
    for b, row in o["buckets"].items():
        if row["rule_level"]:
            L.append(f"| {b} | {row['n']:,} | {row['rule_level']} | {row['model_matches_rule']:.1%} | {row['model_above_rule']:.1%} | "
                     f"{row['model_below_rule']:.1%} | {row['mean_model_minus_rule']:+.2f} |")
    nb = o["buckets"].get("未写年限", {})
    L.append(f"\n未写年限的 {nb.get('n', 0):,} 条没有规则可用，模型给的等级分布：`{json.dumps(nb.get('model_dist', {}), ensure_ascii=False)}`\n")
    L.append("读法：低年限档「模型减规则」为正、高年限档为负，就是两端向中间压缩。")
    io.open(os.path.join(OUT, "t38_year_rule_levels.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("已写出 artifacts/t38_year_rule_levels.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

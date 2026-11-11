# -*- coding: utf-8 -*-
"""E20 · 建「多把尺子」面板：每条带工资的招聘一行，带上各把尺子读出的等级和技能类别。不做任何工资分析。

输入（只读）：
  data/analysis_dataset.jsonl   带工资的分析样本（e4 生成；工资、城市、行业、原文的学历与经验要求、T5 抽样设计）
  语料快照                       DeepSeek 7 月存档的读数（ds_jul），以及 JD 正文（只用来标记正文里有没有写薪酬数字）
  CS 论文的运行结果              验证池上的 GLM-5.3、蒸馏 4B；T5 上的 9 组读数（见 epaths.RUNS）
  T5 盲标导出                    人工等级和技能（每条取第一位标注员，口径同 CS 论文 t17_eval_t5.parse_export）
  skills_top200_categories.json  CS 论文在 GLM 读验证池之前定下的 200 个技能及其 Deming & Kahn 类别

技能类别的口径（同 CS 论文 t42 的类别层）：技能名用 normalize_ontology_name 规范化（同 t34.names），
每个技能名按 t40_skill_categories.category 的关键词规则归到 Deming & Kahn (2018) 的类别（规则只看技能名，
对每把尺子一视同仁；归不进任何一类的记为 domain）。一条招聘在某把尺子下「有某类技能」= 该尺子抽出的技能里至少有一个属于这一类。
输出（不入库）：data/panel.jsonl；outputs/panel_coverage.{json,md}（只有条数）。
用法（在 paper/econ/scripts 下，用后端的 Python）：python e20_build_panel.py
"""
from __future__ import annotations

import collections
import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402
sys.path.insert(0, os.path.join(epaths.PAPER, "scripts"))
import t40_skill_categories as t40  # noqa: E402  CS 论文的类别规则（在 GLM 读验证池之前写定）

SPLIT = re.compile(r"[,，、;；/\n]+")
# JD 正文里写了薪酬数字（用于「等级是不是从薪酬看出来的」的稳健性检查；宁可多标）
PAY_NUM = [re.compile(r"(?:月薪|年薪|底薪|工资|薪资|薪酬|月入|收入|待遇|薪)[^。；;\n，,]{0,15}?\d+(?:\.\d+)?\s*(?:[kKwW]|千|万|元|\d{3})"),
           re.compile(r"\d+(?:\.\d+)?\s*[kK]\s*[-—~～至到]\s*\d+(?:\.\d+)?\s*[kK]"),
           re.compile(r"\d{4,6}\s*[-—~～至到]\s*\d{4,6}\s*(?:元|/月)")]
PAY_WORD = re.compile(r"月薪|年薪|底薪|工资|薪资|薪酬|月入")
KEEP = ("record_id", "y", "y_lo", "y_hi", "city", "remote_hire", "industry", "edu_req", "exp_years_min",
        "in_t5", "pi_t5", "in_t5_frame", "in_4b_train")


def names(skills) -> set:
    return {normalize_ontology_name(s["name"]) for s in skills or [] if isinstance(s, dict) and (s.get("name") or "").strip()}


def reading(ann, top200):
    if not isinstance(ann, dict) or ann.get("level") not in elib.LEVELS:
        return None
    nm = names(ann.get("skills"))
    return {"lv": ann["level"], "c": sorted({t40.category(s) for s in nm}),
            "n": len(ann.get("skills") or []), "n200": sum(1 for s in nm if s in top200)}


def load_run(path: str, key: str) -> dict:
    """record_id → 读数（同一条有多行时取最后一行；抽取失败记为 None）。"""
    out = {}
    with io.open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                break
            out[r["record_id"]] = r.get("parsed") if key == "parsed" else (r.get("annotation") if r.get("status") == "succeeded" else None)
    return out


def _who(a):
    c = a.get("completed_by")
    return c.get("id") if isinstance(c, dict) else c


def human_labels(path: str, cat_of: dict) -> dict:
    """record_id → [第一位标注员, 第二位…]（每人一条：取各自最后修改的那条，按各自首次提交时间排序）。不保留账号。"""
    out = {}
    for t in json.load(io.open(path, encoding="utf-8")):
        rid = (t.get("data") or {}).get("record_id")
        mine = collections.defaultdict(list)
        for a in t.get("annotations") or []:
            if not a.get("was_cancelled"):
                mine[_who(a)].append(a)
        first = {u: min((a.get("created_at") or "", a.get("id") or 0) for a in v) for u, v in mine.items()}
        anns = [max(v, key=lambda a: (a.get("updated_at") or a.get("created_at") or "", a.get("id") or 0)) for v in mine.values()]
        anns.sort(key=lambda a: first[_who(a)])
        parsed = []
        for a in anns:
            lv, texts = None, []
            for x in a.get("result") or []:
                fn, v = x.get("from_name"), x.get("value") or {}
                if fn == "level" and v.get("choices"):
                    lv = v["choices"][0]
                elif fn in ("skills_required", "skills_preferred"):
                    texts += [str(e) for e in v.get("text") or []]
            nm = {normalize_ontology_name(s) for e in texts for s in SPLIT.split(e) if s.strip()}
            parsed.append({"lv": lv, "c": sorted({t40.category(s) for s in nm}), "n": len(nm),
                           "n200": sum(1 for s in nm if s in cat_of)})
        if rid and parsed:
            out[rid] = parsed
    return out


def main() -> int:
    cat_of = json.load(io.open(epaths.CATEGORIES, encoding="utf-8"))["categories"]
    base = {d["record_id"]: d for d in elib.rows(epaths.ANALYSIS_DATASET)}
    pool_rank = {d["record_id"]: d.get("pool_rank") for d in elib.rows(epaths.POOL_DOCS)}
    runs = {k: load_run(p, key) for k, (p, key, _) in epaths.RUNS.items()}
    human = human_labels(epaths.T5_EXPORT, cat_of)

    ds, pay = {}, {}
    with io.open(epaths.CORPUS, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            rid = r.get("record_id")
            if rid in base:
                ds[rid] = reading(r.get("annotation"), cat_of)
                text = "\n".join(s.get("text") or "" for s in ((r.get("cleaning_result") or {}).get("segments") or []))
                pay[rid] = (int(any(rx.search(text) for rx in PAY_NUM)), int(bool(PAY_WORD.search(text))))

    panel, mismatch = [], 0
    for rid, d in base.items():
        row = {k: d[k] for k in KEEP}
        row["in_pool"], row["pool_rank"] = int(rid in pool_rank), pool_rank.get(rid)
        row["pay_number"], row["pay_word"] = pay.get(rid, (0, 0))
        row["r"] = {"ds_jul": ds.get(rid)}
        mismatch += int((ds.get(rid) or {}).get("lv") != d["level"])
        for k, run in runs.items():
            if rid in run:
                row["r"][k] = reading(run[rid], cat_of)
        if rid in human:
            row["human"] = human[rid]
        panel.append(row)
    assert mismatch == 0, f"语料里的 DeepSeek 等级与分析样本不一致：{mismatch} 条"
    os.makedirs(epaths.DATA, exist_ok=True)
    with io.open(epaths.PANEL, "w", encoding="utf-8", newline="\n") as f:
        for row in panel:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # —— 与 CS 论文的人工标签口径核对（能导入 t17 就核对；导入失败只提示）——
    t17_check = "未核对"
    try:
        import importlib.util
        sys.path.insert(0, os.path.join(epaths.PAPER, "scripts"))
        spec = importlib.util.spec_from_file_location("t17", os.path.join(epaths.PAPER, "scripts", "t17_eval_t5.py"))
        t17 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t17)
        ref = t17.parse_export(epaths.T5_EXPORT)
        bad = sum(1 for rid, anns in ref.items() if [a.get("level") for a in anns] != [h["lv"] for h in human.get(rid, [])])
        t17_check = f"与 t17.parse_export 逐条比对等级：{len(ref)} 条任务，不一致 {bad} 条"
    except Exception as e:  # noqa: BLE001  t17 依赖 CS 论文的本机数据，导入不了不影响面板
        t17_check = f"未核对（导入 t17 失败：{type(e).__name__}）"

    # —— 覆盖情况（只有条数）——
    pool = [r for r in panel if r["in_pool"]]
    tri = [r for r in pool if all(elib.lv4(r["r"].get(k)) is not None for k in ("ds_jul", "glm53_pool", "b4_pool"))]
    t5 = [r for r in panel if r["in_t5"]]
    t5v = [r for r in t5 if r.get("human") and elib.lv4(r["human"][0]) is not None]
    frame = [r for r in panel if r["in_t5_frame"]]
    cov = {
        "panel_rows": len(panel), "pool_with_wage": len(pool), "pool_three_rulers": len(tri),
        "t5_with_wage": len(t5), "t5_with_wage_valid_human_level": len(t5v),
        "t5_with_wage_double_labelled": sum(1 for r in t5 if len(r.get("human") or []) >= 2),
        "t5_frame_with_wage": len(frame),
        "t5_rulers_valid_n": {k: sum(1 for r in t5v if elib.lv4(r["r"].get(k)) is not None)
                              for k in ["ds_jul"] + [k for k, v in epaths.RUNS.items() if v[2] == "t5"]},
        "pay_number_share_pool": round(sum(r["pay_number"] for r in tri) / max(1, len(tri)), 4),
        "pay_number_share_all": round(sum(r["pay_number"] for r in panel) / len(panel), 4),
        "exp_stated_share_pool": round(sum(1 for r in tri if r["exp_years_min"] is not None) / max(1, len(tri)), 4),
        "category_share_pool": {m: {c: round(sum(1 for r in tri if c in r["r"][m]["c"]) / max(1, len(tri)), 4) for c in elib.DK}
                                for m in ("ds_jul", "glm53_pool", "b4_pool")},
        "t17_check": t17_check,
    }
    elib.write_json(os.path.join(epaths.OUT, "panel_coverage.json"), cov)
    L = ["# E20 · 多把尺子面板的覆盖情况（只有条数，不含工资结果）\n",
         "> 由 `scripts/e20_build_panel.py` 生成。\n", "| 项 | 条数 |", "|---|---:|",
         f"| 带工资的分析样本 | {len(panel):,} |", f"| 其中在验证池 | {len(pool):,} |",
         f"| 验证池里三把尺子（DeepSeek 7 月存档、GLM-5.3、蒸馏 4B）都读出等级 | {len(tri):,} |",
         f"| T5 盲标里带工资 | {len(t5)} |", f"| 其中人工等级有效（第一位标注员没选「证据不足」） | {len(t5v)} |",
         f"| 其中有两位标注员 | {cov['t5_with_wage_double_labelled']} |", f"| T5 抽样框里带工资 | {len(frame)} |", "",
         f"- JD 正文写了薪酬数字的占比：全样本 {100 * cov['pay_number_share_all']:.1f}%，验证池 {100 * cov['pay_number_share_pool']:.1f}%",
         f"- 验证池里原文写明经验年限的占比：{100 * cov['exp_stated_share_pool']:.1f}%", f"- 人工标签口径：{t17_check}", "",
         "## 验证池上各类技能的出现率（%）\n", "| 类别 | DeepSeek | GLM-5.3 | 蒸馏 4B |", "|---|---:|---:|---:|"]
    for c in elib.DK:
        L.append(f"| {elib.DK_CN[c]} | " + " | ".join(f"{100 * cov['category_share_pool'][m][c]:.1f}" for m in ("ds_jul", "glm53_pool", "b4_pool")) + " |")
    L += ["", "## T5 上各把尺子读出等级的条数（人工等级有效的招聘里）\n", "| 尺子 | 条数 |", "|---|---:|"]
    L += [f"| {epaths.RULER_NAMES[k]} | {v} |" for k, v in cov["t5_rulers_valid_n"].items()]
    elib.write_text(os.path.join(epaths.OUT, "panel_coverage.md"), "\n".join(L))
    print(json.dumps({k: v for k, v in cov.items() if k != "category_share_pool"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
# T20b · 人工与模型在「技能分类」上的一致率
#
# 背景：2026-08-03 的 schema 迁移后，训练集被 LLM 重标，人工选的旧 10 类
# skill_category 没能传进训练集。本脚本回答：那部分丢了对论文有多大影响。
#
# 关键事实：丢的只是「传进训练集」这条路径。标注数据本身完好——
# 人工的 24,526 次选择在服务器归档里，模型原判在语料里。两边都在，一致率照样能算。
#
# 只读服务器归档与语料快照，产出只写到 paper/ 下。

from __future__ import annotations

import collections
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

DB = paths.external("label_studio_db")
CORPUS = paths.external("corpus")
OUT = paths.ARTIFACTS


def main() -> int:
    task_rec = {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        d = r.get("data") or {}
        if d.get("record_id"):
            task_rec[r["id"]] = d["record_id"]

    need = set(task_rec.values())
    model_cat = {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r.get("record_id")
        if rid not in need:
            continue
        m = {}
        for s in ((r.get("annotation") or {}).get("skills") or []):
            nm = (s.get("name") or "").strip()
            if nm and s.get("category"):
                m[nm] = s["category"]
        model_cat[rid] = m

    agree = disagree = unmatched = 0
    conf = collections.Counter()
    by_cat = collections.defaultdict(lambda: [0, 0])
    anns_with_change = 0
    n = 0

    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        n += 1
        r = json.loads(line)
        rid = task_rec.get(r.get("task_id"))
        mc = model_cat.get(rid) or {}
        if not mc:
            continue

        groups = collections.defaultdict(dict)
        for x in (r.get("result") or []):
            gk = (x.get("meta") or {}).get("group_key")
            if not gk:
                continue
            fn = x.get("from_name")
            v = x.get("value") or {}
            if fn == "skill_name":
                t = v.get("text")
                if isinstance(t, list) and t:
                    groups[gk]["name"] = str(t[0]).strip()
            elif fn == "skill_category":
                c = v.get("choices")
                if isinstance(c, list) and c:
                    groups[gk]["cat"] = str(c[0])

        changed = False
        for g in groups.values():
            nm, hc = g.get("name"), g.get("cat")
            if not nm or not hc:
                continue
            mcat = mc.get(nm)
            if mcat is None:
                unmatched += 1
                continue
            by_cat[mcat][1] += 1
            if mcat == hc:
                agree += 1
                by_cat[mcat][0] += 1
            else:
                disagree += 1
                conf[(mcat, hc)] += 1
                changed = True
        if changed:
            anns_with_change += 1

    tot = agree + disagree
    out = {
        "generated_at": "2026-10-02",
        "annotations_scanned": n,
        "skill_category_pairs_compared": tot,
        "unmatched_skill_names": unmatched,
        "agree": agree,
        "disagree": disagree,
        "agreement": round(agree / tot, 4) if tot else None,
        "annotations_with_any_category_change": anns_with_change,
        "by_model_category": {k: {"agree": v[0], "total": v[1],
                                  "agreement": round(v[0] / v[1], 4) if v[1] else None}
                              for k, v in sorted(by_cat.items(), key=lambda x: -x[1][1])},
        "top_confusions": [{"model": a, "human": b, "count": c}
                           for (a, b), c in conf.most_common(15)],
    }
    os.makedirs(OUT, exist_ok=True)
    with io.open(os.path.join(OUT, "category_agreement.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# T20b · 人工与模型在「技能分类」上的一致率\n")
    w("> **本文回答一个具体问题**：2026-08-03 schema 迁移后，")
    w("> 人工选的旧 10 类 `skill_category` 没能传进训练集。**那部分丢了对论文有多大影响？**\n")
    w("> 答案：**影响很小**。丢的只是「传进训练集」这条路径——")
    w("> 标注数据本身完好，人工的选择在服务器归档里，模型原判在语料里，")
    w("> **两边都在，一致率照样能算**。本文就把它算出来。\n")
    w("## 总体\n")
    w("| 指标 | 值 |")
    w("|---|---:|")
    w(f"| 比对的技能-分类对 | **{tot:,}** |")
    w(f"| 人工保留模型分类 | **{agree:,}** |")
    w(f"| 人工改掉 | {disagree:,} |")
    w(f"| **一致率** | **{100*agree/tot:.2f}%** |")
    w(f"| 有分类改动的标注数 | {anns_with_change} / {n} |")
    w(f"| 技能名对不上、未纳入比对 | {unmatched:,} |")
    w("")
    w("## 与 field 那套对照\n")
    w("| 分类体系 | 类数 | 人工一致率 | 测的是什么 |")
    w("|---|---:|---:|---|")
    w("| `field` 岗位领域 | 31 | **96.69%** | 人工认可**机器重标**的比例 |")
    w(f"| `skill_category` 技能分类 | 10 | **{100*agree/tot:.2f}%** | 人工认可**模型原判**的比例 |")
    w("")
    w("## 按模型给出的分类看\n")
    w("| 模型给的分类 | 比对数 | 人工保留 | 一致率 |")
    w("|---|---:|---:|---:|")
    for k, v in out["by_model_category"].items():
        if v["total"] >= 20:
            w(f"| `{k}` | {v['total']:,} | {v['agree']:,} | **{100*v['agreement']:.2f}%** |")
    w("")
    w("## 人工最常改的方向\n")
    w("| 模型给的 | 人工改成 | 次数 |")
    w("|---|---|---:|")
    for c in out["top_confusions"]:
        w(f"| `{c['model']}` | `{c['human']}` | {c['count']} |")
    w("")
    w("## 结论：丢的那部分对论文影响有多大\n")
    w("**可以照常做的分析（数据都在）：**\n")
    w("- 人工 vs 模型的技能分类一致率（本文）")
    w("- 按分类看模型哪几类判得准、哪几类判不准")
    w("- 人工改动的方向性")
    w("- 第 4 章需要的全部审计结论：level 偏差、field 认可率、技能增删、置信度校准\n")
    w("**真正受影响的只有一件事：**\n")
    w("> **微调模型学到的是 LLM 重标的分类，不是人工选的分类。**\n")
    w("所以论文**不能**写「我们的模型在人工标注的技能分类上训练」。")
    w("准确的说法是：它在**人工复核过的技能列表**上训练")
    w("（技能增删、置信度、level、field 都来自人工），**但分类标签是机器重标的**。")
    w("这个区别要在第 3 章的数据谱系里说清楚。\n")
    w("> 这不影响任何主线结论——第 4/5/6/7 章跑的是 1.3.0 回放数据，跟训练链无关。")

    with io.open(os.path.join(OUT, "category_agreement.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("比对技能-分类对:", tot)
    print("一致 %d / 不一致 %d  →  一致率 %.2f%%" % (agree, disagree, 100 * agree / tot))
    print("技能名对不上:", unmatched)
    print("有分类改动的标注: %d / %d" % (anns_with_change, n))
    print()
    print("已写出:", os.path.join(OUT, "category_agreement.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

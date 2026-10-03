# -*- coding: utf-8 -*-
"""T14b · 人工到底是在删技能还是在补技能？

T14 发现技能置信度对"人工是否保留"没有区分度——但那是因为保留率在所有桶
都是 99.5%+，人工几乎从不删。真正的错误模式可能是**漏抽**，而漏抽的技能
按定义没有置信度，置信度帮不上忙。本脚本量化这一点。
"""
from __future__ import annotations
import collections, io, json, os, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")

DB = paths.external("label_studio_db")
CORPUS = paths.external("corpus")
OUT = paths.ARTIFACTS

task_rec = {}
for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
    if line.strip():
        r = json.loads(line)
        d = r.get("data") or {}
        if d.get("record_id"):
            task_rec[r["id"]] = d["record_id"]

need = set(task_rec.values())
corpus = {}
for line in io.open(CORPUS, encoding="utf-8"):
    if not line.strip():
        continue
    r = json.loads(line)
    rid = r.get("record_id")
    if rid in need:
        corpus[rid] = {(s.get("name") or "").strip()
                       for s in ((r.get("annotation") or {}).get("skills") or [])
                       if (s.get("name") or "").strip()}

added = removed = kept = 0
anns_add = anns_del = anns_both = anns_none = 0
add_names = collections.Counter()
del_names = collections.Counter()
per_ann = []
n = 0
for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
    if not line.strip():
        continue
    n += 1
    r = json.loads(line)
    rid = task_rec.get(r.get("task_id"))
    if rid not in corpus:
        continue
    before = corpus[rid]
    after = set()
    for x in (r.get("result") or []):
        if x.get("from_name") == "skill_name":
            v = (x.get("value") or {}).get("text")
            if isinstance(v, list) and v:
                after.add(str(v[0]).strip())
            m = (x.get("meta") or {}).get("item")
            if isinstance(m, dict) and m.get("name"):
                after.add(m["name"].strip())
    if not after:
        continue
    a, d = after - before, before - after
    added += len(a); removed += len(d); kept += len(before & after)
    for x in a: add_names[x] += 1
    for x in d: del_names[x] += 1
    if a and d: anns_both += 1
    elif a: anns_add += 1
    elif d: anns_del += 1
    else: anns_none += 1
    per_ann.append((len(a), len(d), len(before)))

tot_before = sum(x[2] for x in per_ann)
out = {
    "annotations_compared": len(per_ann),
    "skill_mentions_in_prediction": tot_before,
    "kept": kept, "added_by_human": added, "removed_by_human": removed,
    "omission_rate": round(added / max(1, tot_before), 4),
    "deletion_rate": round(removed / max(1, tot_before), 4),
    "add_to_delete_ratio": round(added / removed, 2) if removed else None,
    "annotations_with_additions_only": anns_add,
    "annotations_with_deletions_only": anns_del,
    "annotations_with_both": anns_both,
    "annotations_unchanged": anns_none,
    "top_added": [{"name": k, "count": v} for k, v in sorted(add_names.items(), key=lambda kv: (-kv[1], kv[0]))[:15]],
    "top_removed": [{"name": k, "count": v} for k, v in sorted(del_names.items(), key=lambda kv: (-kv[1], kv[0]))[:15]],
}
os.makedirs(OUT, exist_ok=True)
with io.open(os.path.join(OUT, "skill_omission.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

L = []
w = L.append
w("# T14b · 人工对技能的改动方向：删 vs 补\n")
w("> T14 发现技能置信度对「人工是否保留」没有区分度。本文解释原因。\n")
w("## 总体\n")
w("| 指标 | 值 |"); w("|---|---:|")
w(f"| 比对的标注数 | {out['annotations_compared']} |")
w(f"| 模型抽出的技能 mention 总数 | {tot_before} |")
w(f"| 人工保留 | {kept} |")
w(f"| **人工新增（模型漏抽）** | **{added}** |")
w(f"| 人工删除（模型误抽） | {removed} |")
w(f"| **漏抽率** | **{100*out['omission_rate']:.2f}%** |")
w(f"| 误抽率 | {100*out['deletion_rate']:.2f}% |")
w(f"| **新增 : 删除** | **{out['add_to_delete_ratio']} : 1** |")
w("")
w("## 按标注分布\n")
w("| 情形 | 标注数 |"); w("|---|---:|")
w(f"| 只有新增 | {anns_add} |")
w(f"| 只有删除 | {anns_del} |")
w(f"| 既有新增也有删除 | {anns_both} |")
w(f"| 技能集合未变 | {anns_none} |")
w("")
w("## 结论\n")
w(f"人工对技能的改动**以补为主，不是以删为主**：新增 {added} 项 vs 删除 {removed} 项，")
w(f"比值 **{out['add_to_delete_ratio']} : 1**。\n")
w("这解释了 T14 表 3 为什么没有区分度——**保留率在所有置信度桶都是 99.5%+，")
w("因为人工几乎不删东西**，这个结果变量几乎没有方差，无从校准。\n")
w("> **对论文的意义**：模型在技能抽取上的主要错误是**漏抽**而不是误抽。")
w("> 而漏抽的技能**按定义没有置信度**——它们根本没被抽出来。")
w("> 因此**任何基于置信度的选择性预测，都无法覆盖这个主要错误模式**。")
w("> 这是一个干净的、可以写进论文的局限性论证。\n")
w("## 人工最常补上的技能（前 15）\n")
w("| 技能 | 次数 |"); w("|---|---:|")
for x in out["top_added"]: w(f"| {x['name']} | {x['count']} |")
w("")
w("## 人工最常删掉的技能（前 15）\n")
w("| 技能 | 次数 |"); w("|---|---:|")
for x in out["top_removed"]: w(f"| {x['name']} | {x['count']} |")
with io.open(os.path.join(OUT, "skill_omission.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(L))

print("比对标注:", len(per_ann))
print("模型抽出 %d 项 | 人工保留 %d | 新增 %d | 删除 %d" % (tot_before, kept, added, removed))
print("漏抽率 %.2f%% | 误抽率 %.2f%% | 新增:删除 = %s : 1"
      % (100*out['omission_rate'], 100*out['deletion_rate'], out['add_to_delete_ratio']))
print("已写出:", os.path.join(OUT, "skill_omission.md"))

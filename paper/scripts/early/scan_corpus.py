# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
"""One streaming pass over classified_records.jsonl to establish real data scale."""
import json, sys, collections, io

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
PATH = paths.external("corpus")

n = 0
ext_status = collections.Counter()
review_status = collections.Counter()
dataset_type = collections.Counter()
model = collections.Counter()
schema = collections.Counter()
has_ann = 0
has_reviewed_ann = 0
skill_mentions = 0
skill_names = collections.Counter()          # raw surface forms
skill_names_norm = collections.Counter()     # lowercased+stripped
skill_cat = collections.Counter()
skills_per_jd = []
fields = collections.Counter()
validation_ok = 0
evidence_ok = 0
in_tok = out_tok = 0
quality_diff = collections.Counter()
conf_buckets = collections.Counter()

with io.open(PATH, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        n += 1
        r = json.loads(line)
        ext_status[r.get("extraction_status")] += 1
        dataset_type[r.get("dataset_type")] += 1
        model[r.get("model_name")] += 1
        schema[r.get("schema_version")] += 1
        rev = r.get("review") or {}
        review_status[rev.get("review_status")] += 1
        if rev.get("reviewed_annotation") is not None:
            has_reviewed_ann += 1
        v = r.get("validation") or {}
        if v.get("schema_valid"):
            validation_ok += 1
        if v.get("evidence_valid"):
            evidence_ok += 1
        q = r.get("quality") or {}
        quality_diff[q.get("difficulty")] += 1
        in_tok += r.get("input_tokens") or 0
        out_tok += r.get("output_tokens") or 0
        a = r.get("annotation")
        if not a:
            continue
        has_ann += 1
        fields[a.get("field")] += 1
        sk = a.get("skills") or []
        skills_per_jd.append(len(sk))
        skill_mentions += len(sk)
        for s in sk:
            nm = (s.get("name") or "").strip()
            if nm:
                skill_names[nm] += 1
                skill_names_norm[nm.lower()] += 1
            skill_cat[s.get("category")] += 1
            c = s.get("confidence")
            if isinstance(c, (int, float)):
                conf_buckets[round(c, 1)] += 1

print("总行数:", n)
print()
print("extraction_status:", dict(ext_status))
print("model_name:", dict(model))
print("schema_version:", dict(schema))
print("dataset_type:", dict(dataset_type))
print("review_status:", dict(review_status))
print("reviewed_annotation 非空:", has_reviewed_ann)
print()
print("有 annotation 的记录:", has_ann)
print("schema_valid:", validation_ok, " evidence_valid:", evidence_ok)
print("quality.difficulty:", dict(quality_diff))
print()
print("技能 mention 总数:", skill_mentions)
if skills_per_jd:
    sp = sorted(skills_per_jd)
    print("每条 JD 技能数: 均值 %.2f  中位 %d  min %d  max %d  p90 %d"
          % (skill_mentions / len(sp), sp[len(sp)//2], sp[0], sp[-1], sp[int(len(sp)*0.9)]))
print("去重后不同技能名（原样）:", len(skill_names))
print("去重后不同技能名（小写）:", len(skill_names_norm))
print()
print("技能 category 分布:", dict(skill_cat.most_common()))
print()
print("confidence 分布:", dict(sorted(conf_buckets.items())))
print()
print("field 分布 (31 类):")
for k, c in fields.most_common():
    print("   %-34s %6d" % (k, c))
print()
print("Top 40 技能名:")
for k, c in skill_names.most_common(40):
    print("   %-30s %6d" % (k, c))
print()
print("技能名长尾: 只出现 1 次的 =", sum(1 for v in skill_names.values() if v == 1))
print("累计 LLM token: input %d  output %d" % (in_tok, out_tok))

# dump the deduped skill vocabulary for later use
out = os.path.join(paths.DATA, "early", "skill_vocab_full.tsv")
os.makedirs(os.path.dirname(out), exist_ok=True)
with io.open(out, "w", encoding="utf-8") as g:
    for k, c in skill_names.most_common():
        g.write("%s\t%d\n" % (k, c))
print("技能词表已写出:", out)

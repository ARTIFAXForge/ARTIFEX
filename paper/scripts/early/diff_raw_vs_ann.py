# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
"""Compare annotation against the model's own tool-call args, record by record.

If annotation == raw args (modulo the known machine field-relabel), nobody edited it.
If skills / level / confidences / evidence differ, something else touched it --
which is exactly what the annotators said they were changing.
"""
import json, sys, collections, io

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
PATH = paths.external("corpus")

n = 0
no_raw = 0
key_diff = collections.Counter()      # which top-level annotation keys differ
identical = 0
only_field = 0                        # differs only in field/field_confidence/field_evidence
skills_changed = 0
skills_delta = collections.Counter()  # raw_count -> ann_count delta
level_changed = 0
conf_changed = 0
ev_changed = 0
title_changed = 0
resp_changed = 0
defn_changed = 0
field_changed = 0
field_conf_changed = 0
examples = []

FIELD_KEYS = {"field", "field_confidence", "field_evidence_segment_ids"}
CMP_KEYS = ["normalized_title", "normalized_title_confidence",
            "normalized_title_evidence_segment_ids", "field", "field_confidence",
            "field_evidence_segment_ids", "level", "level_confidence",
            "level_evidence_segment_ids", "definition", "responsibilities",
            "skills", "application_scenarios", "overall_confidence"]


def norm(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


with io.open(PATH, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        n += 1
        r = json.loads(line)
        ann = r.get("annotation") or {}
        rmo = r.get("raw_model_output") or {}
        args = None
        for pt in reversed(rmo.get("parts") or []):
            if pt.get("part_kind") == "tool-call":
                args = pt.get("args")
                break
        if args is None:
            no_raw += 1
            continue
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                no_raw += 1
                continue

        diffs = set()
        for k in CMP_KEYS:
            if norm(ann.get(k)) != norm(args.get(k)):
                diffs.add(k)

        if not diffs:
            identical += 1
        elif diffs <= FIELD_KEYS:
            only_field += 1

        for k in diffs:
            key_diff[k] += 1

        if "skills" in diffs:
            skills_changed += 1
            a = len(ann.get("skills") or [])
            b = len(args.get("skills") or [])
            skills_delta[a - b] += 1
            if len(examples) < 5 and a != b:
                examples.append((r.get("record_id"), b, a,
                                 [s.get("name") for s in (args.get("skills") or [])],
                                 [s.get("name") for s in (ann.get("skills") or [])]))
        if "level" in diffs:
            level_changed += 1
        if "field" in diffs:
            field_changed += 1
        if "field_confidence" in diffs:
            field_conf_changed += 1
        if {"normalized_title"} & diffs:
            title_changed += 1
        if {"responsibilities"} & diffs:
            resp_changed += 1
        if {"definition"} & diffs:
            defn_changed += 1
        if {"overall_confidence", "level_confidence",
            "normalized_title_confidence"} & diffs:
            conf_changed += 1
        if {"normalized_title_evidence_segment_ids", "level_evidence_segment_ids",
            "field_evidence_segment_ids"} & diffs:
            ev_changed += 1

print("总记录:", n, " 无法取到 raw tool-call:", no_raw)
print()
print("annotation 与模型原始输出**完全一致**的:", identical,
      "(%.2f%%)" % (100.0 * identical / max(1, n)))
print("仅 field 三兄弟不同（= 机器重标可解释）:", only_field,
      "(%.2f%%)" % (100.0 * only_field / max(1, n)))
print("既不一致、也不只是 field 的:", n - no_raw - identical - only_field,
      "(%.2f%%)" % (100.0 * (n - no_raw - identical - only_field) / max(1, n)))
print()
print("各字段发生差异的记录数：")
for k, c in key_diff.most_common():
    print("   %-38s %6d  (%.2f%%)" % (k, c, 100.0 * c / max(1, n)))
print()
print("--- 队员自述改过的四项，逐项核对 ---")
print("  技能列表被改 (说\"多的技能删了\"):", skills_changed)
print("  level 被改   (说\"还有level\"):   ", level_changed)
print("  field 被改   (说\"领域对不对\"):  ", field_changed)
print("  置信度被改   (说\"就是置信度\"):  ", conf_changed, " / field_confidence:", field_conf_changed)
print("  证据 id 被改 (说\"重标证据\"):    ", ev_changed)
print()
if skills_delta:
    print("技能条数变化分布 (annotation - raw)：")
    for d, c in sorted(skills_delta.items()):
        print("   %+3d : %6d" % (d, c))
print()
for e in examples:
    print("例:", e[0], "raw %d -> ann %d" % (e[1], e[2]))
    print("    raw:", e[3])
    print("    ann:", e[4])

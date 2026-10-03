# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
import json, sys, collections, io
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
PATH = paths.external("corpus")
raw_f = collections.Counter(); ann_f = collections.Counter()
pairs = collections.Counter(); catalog = None
same = 0; n = 0
with io.open(PATH, encoding="utf-8") as f:
    for line in f:
        if not line.strip(): continue
        n += 1
        r = json.loads(line)
        if catalog is None:
            catalog = {c["code"] for c in (r.get("field_catalog") or [])}
        ann = r.get("annotation") or {}
        args = None
        for pt in reversed((r.get("raw_model_output") or {}).get("parts") or []):
            if pt.get("part_kind") == "tool-call": args = pt.get("args"); break
        if isinstance(args, str):
            try: args = json.loads(args)
            except Exception: args = None
        if not args: continue
        a, b = ann.get("field"), args.get("field")
        raw_f[b] += 1; ann_f[a] += 1; pairs[(b, a)] += 1
        if a == b: same += 1

print("记录:", n, " | field_catalog 大小:", len(catalog))
print("抽取模型产出的不同 field 码:", len(raw_f))
print("重标后的不同 field 码:      ", len(ann_f))
print("重标前后相同:", same, "(%.2f%%)" % (100.0*same/n))
print()
oob = {k: v for k, v in raw_f.items() if k not in catalog}
print("抽取模型用了 **不在 31 类目录里** 的码:", len(oob), "种，覆盖", sum(oob.values()), "条")
for k, v in sorted(oob.items(), key=lambda x: -x[1])[:15]:
    print("   %-32s %6d" % (k, v))
print()
inb = {k: v for k, v in raw_f.items() if k in catalog}
print("抽取模型用了目录内的码:", len(inb), "种，覆盖", sum(inb.values()), "条")
print()
print("重标前后最大的 15 组迁移 (raw -> annotation):")
for (b, a), c in pairs.most_common(15):
    flag = "" if b == a else "  <<<"
    print("   %-30s -> %-30s %6d%s" % (b, a, c, flag))

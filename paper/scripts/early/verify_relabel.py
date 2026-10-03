# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
"""Did annotators review the POST-relabel field? And how often did they agree?

This is the decisive question for the paper: if the Label Studio prediction shown
to annotators carried the qwen3.7-plus relabelled field, then the human edit rate
on `field` IS the relabel's human-agreement rate.
"""
import json, sys, collections, io

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
D = paths.external("label_studio_db")
CORPUS = paths.external("corpus")

# task_id -> record_id
tk = {}
for l in io.open(D + r"\task.jsonl", encoding="utf-8"):
    r = json.loads(l)
    rid = (r.get("data") or {}).get("record_id")
    if rid:
        tk[r["id"]] = rid

# record_id -> (post-relabel field, raw model field)
post, raw = {}, {}
for l in io.open(CORPUS, encoding="utf-8"):
    if not l.strip():
        continue
    r = json.loads(l)
    rid = r.get("record_id")
    post[rid] = (r.get("annotation") or {}).get("field")
    args = None
    for pt in reversed((r.get("raw_model_output") or {}).get("parts") or []):
        if pt.get("part_kind") == "tool-call":
            args = pt.get("args"); break
    if isinstance(args, str):
        try: args = json.loads(args)
        except Exception: args = None
    raw[rid] = (args or {}).get("field")

m_post = m_raw = m_neither = 0
agree = disagree = 0
human_field = {}
conf = collections.Counter()
by_proj = collections.Counter()
PROJ = {json.loads(l)["id"]: json.loads(l).get("title")
        for l in io.open(D + r"\project.jsonl", encoding="utf-8")}

for l in io.open(D + r"\task_completion.jsonl", encoding="utf-8"):
    if not l.strip():
        continue
    r = json.loads(l)
    rid = tk.get(r["task_id"])
    if not rid:
        continue
    pf = hf = None
    for x in (r.get("prediction") or {}).get("result") or []:
        if x.get("from_name") == "field":
            c = (x.get("value") or {}).get("choices") or []
            if c: pf = c[0]
    for x in r.get("result") or []:
        if x.get("from_name") == "field":
            c = (x.get("value") or {}).get("choices") or []
            if c: hf = c[0]
    if pf is None:
        continue
    if pf == post.get(rid): m_post += 1
    elif pf == raw.get(rid): m_raw += 1
    else: m_neither += 1
    if hf is not None:
        human_field[rid] = hf
        if hf == pf:
            agree += 1
        else:
            disagree += 1
            conf[(pf, hf)] += 1
            by_proj[PROJ.get(r.get("project_id"))] += 1

print("=== 标注员看到的 field 是哪一版 ===")
print("  等于 classified_records 里的重标后 field :", m_post)
print("  等于抽取模型的原始 field                 :", m_raw)
print("  两者都不等                               :", m_neither)
print()
tot = agree + disagree
print("=== 人工对重标 field 的认可度（n=%d）===" % tot)
print("  保留不改（认可）:", agree, "(%.2f%%)" % (100.0 * agree / tot))
print("  改掉（不认可）  :", disagree, "(%.2f%%)" % (100.0 * disagree / tot))
print()
print("被改掉的去向（前 15）：")
for (a, b), c in conf.most_common(15):
    print("   %-30s -> %-30s %4d" % (a, b, c))
print()
print("按项目分布：", dict(by_proj))

out = os.path.join(paths.DATA, "early", "human_field_labels.jsonl")
os.makedirs(os.path.dirname(out), exist_ok=True)
with io.open(out, "w", encoding="utf-8") as g:
    for rid, hf in human_field.items():
        g.write(json.dumps({"record_id": rid, "human_field": hf,
                            "relabel_field": post.get(rid),
                            "raw_model_field": raw.get(rid)}, ensure_ascii=False) + "\n")
print()
print("人工领域标签已导出:", out, "(%d 条)" % len(human_field))

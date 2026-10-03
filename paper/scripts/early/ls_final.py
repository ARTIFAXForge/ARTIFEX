# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
"""Authoritative measure.

Repeated region fields (skills, evidence) are compared as MULTISETS so that
re-ordering is not counted as an edit. `review_status == approved` acts as the
control: if the method is sound, approved records should show ~no content diff.
"""
import json, sys, collections, io, statistics

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
D = paths.external("label_studio_db")
PROJ = {json.loads(l)["id"]: json.loads(l).get("title")
        for l in io.open(D + r"\project.jsonl", encoding="utf-8")}
META = {"review_status", "review_notes", "issue_types"}
SCALAR = {"normalized_title", "normalized_title_confidence", "field",
          "field_confidence", "level", "level_confidence", "overall_confidence"}


def norm(x):
    v = x.get("value") or {}
    out = {}
    for k, u in v.items():
        if k in ("start", "end"):   # UI-added span offsets, not human edits
            continue
        if isinstance(u, list):
            u = [int(y) if isinstance(y, float) and y == int(y)
                 else (y.strip() if isinstance(y, str) else y) for y in u]
        elif isinstance(u, float) and u == int(u):
            u = int(u)
        elif isinstance(u, str):
            u = u.strip()
        out[k] = u
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def grp(items):
    d = collections.defaultdict(list)
    for x in items:
        fn = x.get("from_name")
        if fn not in META:
            d[fn].append(norm(x))
    return d


stat = {}
for tag in ("origin", "multiset"):
    stat[tag] = dict(touched=0, untouched=0,
                     by_user=collections.Counter(), by_user_n=collections.Counter(),
                     by_proj=collections.Counter(), by_proj_n=collections.Counter(),
                     by_rs=collections.Counter())

scalar_mod = collections.Counter()
scalar_pairs = collections.defaultdict(collections.Counter)
skill_added = 0; skill_removed = 0; skill_renamed = 0
ann_with_skill_edit = 0
ev_edit = 0
rows_for_export = []

for l in io.open(D + r"\task_completion.jsonl", encoding="utf-8"):
    if not l.strip():
        continue
    r = json.loads(l)
    pid, uid = r.get("project_id"), r.get("completed_by_id")
    res = r.get("result") or []
    pred = ((r.get("prediction") or {}).get("result")) or []
    rs = None
    for x in res:
        if x.get("from_name") == "review_status":
            cs = (x.get("value") or {}).get("choices") or []
            rs = cs[0] if cs else None
    tagged = {x.get("origin") for x in res} != {None}

    # --- origin-based ---
    n_o = sum(1 for x in res
              if x.get("from_name") not in META
              and x.get("origin") in ("prediction-changed", "manual"))

    # --- multiset-based ---
    a, p = grp(res), grp(pred)
    n_m = 0
    for fn in set(a) | set(p):
        av, pv = collections.Counter(a.get(fn, [])), collections.Counter(p.get(fn, []))
        diff = sum(((av - pv) + (pv - av)).values())
        n_m += diff
        if fn in SCALAR and diff:
            scalar_mod[fn] += 1
            pa = next(iter(a.get(fn, [])), None)
            pp = next(iter(p.get(fn, [])), None)
            if fn in ("field", "level"):
                try:
                    scalar_pairs[fn][(json.loads(pp or "{}").get("choices", [None])[0],
                                      json.loads(pa or "{}").get("choices", [None])[0])] += 1
                except Exception:
                    pass
    sa, sp = len(a.get("skill_name", [])), len(p.get("skill_name", []))
    setA, setP = set(a.get("skill_name", [])), set(p.get("skill_name", []))
    if setA != setP:
        ann_with_skill_edit += 1
        skill_added += len(setA - setP)
        skill_removed += len(setP - setA)
    if collections.Counter(a.get("evidence", [])) != collections.Counter(p.get("evidence", [])):
        ev_edit += 1

    for tag, n in (("origin", n_o), ("multiset", n_m)):
        s = stat[tag]
        if n:
            s["touched"] += 1; s["by_user"][uid] += 1; s["by_proj"][pid] += 1
            s["by_rs"][(rs, True)] += 1
        else:
            s["untouched"] += 1; s["by_user_n"][uid] += 1; s["by_proj_n"][pid] += 1
            s["by_rs"][(rs, False)] += 1

    rows_for_export.append(dict(task_id=r.get("task_id"), project=PROJ.get(pid),
                                user=uid, review_status=rs, lead_time=r.get("lead_time"),
                                changes_origin=n_o, changes_multiset=n_m, origin_tagged=tagged,
                                created_at=str(r.get("created_at"))[:19]))

for tag in ("origin", "multiset"):
    s = stat[tag]
    tot = s["touched"] + s["untouched"]
    print("=== 口径：%s ===" % tag)
    print("  有内容改动 %d/%d (%.1f%%)" % (s["touched"], tot, 100.0 * s["touched"] / tot))
    print("  review_status 交叉：")
    for (rs, ch), c in sorted(s["by_rs"].items(), key=lambda x: (str(x[0][0]), x[0][1])):
        print("     %-10s 改动=%-5s %5d" % (rs, ch, c))
    print("  按标注人：", "  ".join(
        "u%s %.0f%%" % (u, 100.0 * s["by_user"][u] / (s["by_user"][u] + s["by_user_n"][u]))
        for u in sorted(set(s["by_user"]) | set(s["by_user_n"]))))
    print()

print("=== 标量字段被改的标注数（多重集口径）===")
for k, c in scalar_mod.most_common():
    print("   %-28s %5d  (%.1f%%)" % (k, c, 100.0 * c / 2065))
print()
for fn in ("field", "level"):
    if scalar_pairs[fn]:
        print("--- %s 的改动去向（前 12）---" % fn)
        for (b, a_), c in scalar_pairs[fn].most_common(12):
            print("   %-28s -> %-28s %4d" % (b, a_, c))
        print()
print("技能集合被改的标注数:", ann_with_skill_edit,
      "| 新增技能项", skill_added, "| 删除技能项", skill_removed)
print("证据被改的标注数:", ev_edit)
print()
out = os.path.join(paths.DATA, "early", "annotation_summary.jsonl")
os.makedirs(os.path.dirname(out), exist_ok=True)
with io.open(out, "w", encoding="utf-8") as g:
    for x in rows_for_export:
        g.write(json.dumps(x, ensure_ascii=False) + "\n")
print("逐条汇总已导出:", out)

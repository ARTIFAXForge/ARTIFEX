# -*- coding: utf-8 -*-
# 论文筹备阶段（2026-09）的早期探索脚本，保留作溯源；正式结果以 paper/scripts/ 下的脚本为准。
"""Analyse the Label Studio annotation archive: who, how much, how long, what changed."""
import json, sys, collections, io, statistics

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 上一级的 paths.py
import paths  # noqa: E402
sys.stdout.reconfigure(encoding="utf-8")
D = paths.external("label_studio_db")

PROJ = {}
for l in io.open(D + r"\project.jsonl", encoding="utf-8"):
    r = json.loads(l)
    PROJ[r["id"]] = r.get("title")

rows = []
for l in io.open(D + r"\task_completion.jsonl", encoding="utf-8"):
    if l.strip():
        rows.append(json.loads(l))

print("task_completion 行数:", len(rows))
print()

# --- 覆盖与重叠 ---
by_task = collections.Counter(r["task_id"] for r in rows)
print("=== 覆盖 ===")
print("不同 task 数:", len(by_task))
print("重复标注的 task 数 (>1 次):", sum(1 for v in by_task.values() if v > 1))
print("每 task 标注次数分布:", dict(collections.Counter(by_task.values())))
print()

# --- 按项目 ---
print("=== 按项目 ===")
pc = collections.Counter(r["project_id"] for r in rows)
for pid, c in sorted(pc.items()):
    print("   %-24s (id=%s)  %5d 条" % (PROJ.get(pid), pid, c))
print()

# --- 按标注人 ---
print("=== 按标注人 ===")
ac = collections.Counter(r.get("completed_by_id") for r in rows)
for uid, c in ac.most_common():
    print("   user %-4s  %5d 条" % (uid, c))
print()
print("标注人 x 项目 交叉：")
cross = collections.Counter((r.get("completed_by_id"), r["project_id"]) for r in rows)
users = sorted({u for u, _ in cross})
print("   %-26s %s" % ("project", "  ".join("u%-5s" % u for u in users)))
for pid in sorted(pc):
    print("   %-26s %s" % (PROJ.get(pid),
          "  ".join("%-6d" % cross.get((u, pid), 0) for u in users)))
print()

# --- 时间 ---
print("=== 时间投入 ===")
lt = [r.get("lead_time") for r in rows if isinstance(r.get("lead_time"), (int, float))]
lt_s = sorted(lt)
print("有 lead_time 的:", len(lt))
print("单条耗时(秒): 中位 %.1f  均值 %.1f  p10 %.1f  p90 %.1f  max %.1f"
      % (statistics.median(lt_s), sum(lt_s)/len(lt_s),
         lt_s[int(len(lt_s)*0.1)], lt_s[int(len(lt_s)*0.9)], lt_s[-1]))
tot = sum(lt_s)
print("累计标注工时: %.1f 小时 (%.1f 人天，按 8h 计)" % (tot/3600, tot/3600/8))
buckets = collections.Counter()
for x in lt_s:
    if x < 10: buckets["<10s"] += 1
    elif x < 30: buckets["10-30s"] += 1
    elif x < 60: buckets["30-60s"] += 1
    elif x < 180: buckets["1-3min"] += 1
    elif x < 600: buckets["3-10min"] += 1
    else: buckets[">10min"] += 1
print("耗时分布:", dict(buckets))
print()
dates = collections.Counter(str(r.get("created_at"))[:10] for r in rows)
print("标注日期分布:")
for d, c in sorted(dates.items()):
    print("   %s  %5d" % (d, c))
print()

# --- 标志位 ---
print("=== 标志位 ===")
print("was_cancelled:", dict(collections.Counter(r.get("was_cancelled") for r in rows)))
print("ground_truth :", dict(collections.Counter(r.get("ground_truth") for r in rows)))
print("bulk_created :", dict(collections.Counter(r.get("bulk_created") for r in rows)))
print("有 draft_created_at:", sum(1 for r in rows if r.get("draft_created_at")))

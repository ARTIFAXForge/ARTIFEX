# -*- coding: utf-8 -*-
"""T7 第一步 · 从服务器归档重建 Label Studio 导出格式 + 对应的数据集切片。

产出两个文件，供仓库自带的 validate_reviewed_annotations.py / merge_dataset_reviews.py 使用：
  paper/data/label_studio_export.json    Label Studio 导出格式（只含有标注的任务）
  paper/data/assigned_records.jsonl      这些任务对应的 DatasetRecord

只读：服务器归档、语料快照。产出只写到 paper/ 下（这两个文件体积大，已在 .gitignore 里）。
"""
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
OUT = paths.DATA


def main() -> int:
    os.makedirs(OUT, exist_ok=True)

    # 1. 收集有标注的 task_id -> [annotation, ...]
    anns = collections.defaultdict(list)
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        anns[r["task_id"]].append({
            "id": r.get("id"),
            "result": r.get("result") or [],
            "was_cancelled": r.get("was_cancelled", False),
            "ground_truth": r.get("ground_truth", False),
            "created_at": r.get("created_at"),
            "updated_at": r.get("updated_at"),
            "lead_time": r.get("lead_time"),
            "completed_by": r.get("completed_by_id"),
        })
    print("有标注的 task:", len(anns), "| 标注条数:", sum(len(v) for v in anns.values()))

    # 2. 建任务列表（只要有标注的）
    tasks = []
    rec_ids = set()
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["id"] not in anns:
            continue
        data = r.get("data") or {}
        rid = data.get("record_id")
        if not rid:
            continue
        rec_ids.add(rid)
        # 多次标注时取最新的一条（merge_reviews 不允许同一 record_id 重复）
        picked = sorted(anns[r["id"]], key=lambda a: str(a.get("created_at")))[-1]
        tasks.append({"id": r["id"], "data": data, "annotations": [picked]})
    print("重建任务:", len(tasks), "| 不同 record_id:", len(rec_ids))

    with io.open(os.path.join(OUT, "label_studio_export.json"), "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False)

    # 3. 抽出对应的 DatasetRecord
    n = 0
    with io.open(os.path.join(OUT, "assigned_records.jsonl"), "w", encoding="utf-8") as g:
        for line in io.open(CORPUS, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("record_id") in rec_ids:
                g.write(json.dumps(r, ensure_ascii=False) + "\n")
                n += 1
    print("写出 DatasetRecord:", n)
    missing = len(rec_ids) - n
    if missing:
        print("⚠️ 有", missing, "个 record_id 在语料里找不到")

    print()
    print("已写出:")
    print("  ", os.path.join(OUT, "label_studio_export.json"))
    print("  ", os.path.join(OUT, "assigned_records.jsonl"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

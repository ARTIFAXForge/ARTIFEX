# -*- coding: utf-8 -*-
"""T5 · 列出还要回去重看的「证据不足」条目（按标注员分组）

《标注细则》v1.1（2026-10-08）改了等级第 4 步：没写年限、也没有资历词时按职责综合判断，
「证据不足」只留给 JD 几乎没内容、实在判断不了的情况。之前按旧规则选了「证据不足」的条目要重看一遍：
  - 能判断的：改成具体等级，点 Update；
  - 仍然判断不了的：保留「证据不足」，在备注里加「已复核」，点 Update。

本脚本读 T5 的 Label Studio JSON 导出，列出还没处理的条目：等级是「证据不足」、备注里没有「复核」二字，
并且（给了 --since 时）最后修改早于规则改动的时间（北京时间）。
只在屏幕上打印任务 ID，不写文件：导出含账号信息，结果也不进仓库。

用法（在 paper/ 下）：
  python scripts/t5_list_insufficient.py --export data/annotation_results/<T5 导出>.json [--since "2026-10-08 20:00"]
  python scripts/t5_list_insufficient.py --self-test
"""
from __future__ import annotations

import argparse
import collections
import datetime
import io
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
INSUFFICIENT = "insufficient_evidence"
BEIJING = datetime.timezone(datetime.timedelta(hours=8))


def parse_time(s):
    if not s:
        return None
    t = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def pending(tasks, since=None):
    """{标注员 ID: [(任务 ID, 最后修改时间), ...]}"""
    out = collections.defaultdict(list)
    for t in tasks:
        for a in t.get("annotations") or []:
            if a.get("was_cancelled"):
                continue
            level, notes = None, ""
            for x in a.get("result") or []:
                v = x.get("value") or {}
                if x.get("from_name") == "level" and v.get("choices"):
                    level = v["choices"][0]
                elif x.get("from_name") == "notes":
                    notes += " ".join(v.get("text") or [])
            if level != INSUFFICIENT or "复核" in notes:
                continue
            ts = parse_time(a.get("updated_at") or a.get("created_at"))
            if since and ts and ts >= since:
                continue
            who = a.get("completed_by")
            out[who.get("id") if isinstance(who, dict) else who].append((t.get("id"), ts))
    return out


def report(res):
    total = sum(len(v) for v in res.values())
    if not total:
        print("没有要重看的「证据不足」条目。")
        return
    print(f"还有 {total} 条「证据不足」没重看（{len(res)} 位标注员）。请各自打开这些任务：")
    print("能判断的改成具体等级；仍然判断不了的保留，并在备注里加「已复核」。改完点 Update。\n")
    for who in sorted(res, key=str):
        items = sorted(res[who], key=lambda x: x[0] or 0)
        print(f"标注员 {who}（{len(items)} 条）：任务 ID " + "、".join(str(i) for i, _ in items))


def self_test() -> int:
    early, late = "2026-10-08T03:00:00Z", "2026-10-08T13:00:00Z"   # 北京时间 11:00、21:00

    def ann(who, level, notes=None, ts=early, cancelled=False):
        r = [{"from_name": "level", "type": "choices", "value": {"choices": [level]}}]
        if notes:
            r.append({"from_name": "notes", "type": "textarea", "value": {"text": [notes]}})
        return {"completed_by": who, "result": r, "updated_at": ts, "was_cancelled": cancelled}

    tasks = [
        {"id": 11, "annotations": [ann(1, INSUFFICIENT)]},                              # 要重看
        {"id": 12, "annotations": [ann(2, INSUFFICIENT, notes="已复核：JD 只有两行")]},   # 已复核
        {"id": 13, "annotations": [ann(1, "junior")]},                                  # 已改成等级
        {"id": 14, "annotations": [ann(2, INSUFFICIENT, ts=late)]},                     # 新规则下标的
        {"id": 15, "annotations": [ann(1, INSUFFICIENT, cancelled=True)]},              # 已取消
        {"id": 16, "annotations": [ann({"id": 3, "email": "x@example.com"}, INSUFFICIENT)]},
    ]
    since = datetime.datetime(2026, 10, 8, 20, 0, tzinfo=BEIJING)
    got = {k: [i for i, _ in v] for k, v in pending(tasks, since).items()}
    assert got == {1: [11], 3: [16]}, got
    got_all = {k: [i for i, _ in v] for k, v in pending(tasks).items()}
    assert got_all == {1: [11], 2: [14], 3: [16]}, got_all
    report(pending(tasks, since))
    print("\n自检通过：已复核、已改等级、已取消、规则改动后标的都不列；标注员字段是对象时只取 ID。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--export", help="T5 项目的 Label Studio JSON 导出")
    p.add_argument("--since", help="规则改动的时间（北京时间），如 \"2026-10-08 20:00\"；之后修改过的不再列")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not a.export:
        raise SystemExit("需要 --export <T5 的 Label Studio JSON 导出>")
    since = datetime.datetime.fromisoformat(a.since).replace(tzinfo=BEIJING) if a.since else None
    report(pending(json.load(io.open(a.export, encoding="utf-8")), since))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

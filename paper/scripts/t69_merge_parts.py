# -*- coding: utf-8 -*-
"""T69 amendment 2（分段并行）：把 ge69_glm47_r1 的各段 runs/ge69_glm47_r1.p<k>.jsonl 合成分析读的 runs/ge69_glm47_r1.jsonl。

合并规则（在合并之前登记）：
- 只收样本前 5,000 条里的编号，其余的行照报不收。
- 同一编号在几段里都有（段的范围重了）时，收 finished_utc 最早的那一行，即第一次读完的结果（成功或失败都算）；
  时间相同取段号小的，同一段里取文件里靠前的。
- 合成文件按样本顺序，每个编号一行，行的内容与段文件里的原样相同。
- 不改任何一行；不判断成功失败；缺的编号就缺着（分析把它当缺失）。
报告每段的行数、收进的行数、重复和范围外的行数，合成后的条数、缺的条数、失败条数、模型回报的名字，
以及样本顺序里最长的完整前缀（amendment 1 的停止规则用）。
用法（在 paper/ 下）：
  python scripts/t69_merge_parts.py              只报告，不写
  python scripts/t69_merge_parts.py --write      写 runs/ge69_glm47_r1.jsonl（已存在就不写）
  python scripts/t69_merge_parts.py --self-test
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import re
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
RUNS_DIR = os.path.join(W, "data", "goemotions", "t69", "runs")
LABEL = "ge69_glm47_r1"
N_USE = 5_000


def merge(ids: list, parts: dict):
    """ids：样本顺序的编号；parts：{段号: [行文本, …]}。→ (合成的行文本列表, 报告)。"""
    pos = {i: k for k, i in enumerate(ids)}
    best, report = {}, {"parts": {}}
    for p in sorted(parts):
        st = {"rows": 0, "in_sample": 0, "outside_sample": 0, "duplicate_ids": 0}
        for j, line in enumerate(parts[p]):
            if not line.strip():
                continue
            st["rows"] += 1
            r = json.loads(line)
            if r["id"] not in pos:
                st["outside_sample"] += 1
                continue
            st["in_sample"] += 1
            key = (r.get("finished_utc") or "~", p, j)
            if r["id"] in best:
                st["duplicate_ids"] += 1
                if key >= best[r["id"]][0]:
                    continue
            best[r["id"]] = (key, line.rstrip("\n"), r)
        report["parts"][p] = st
    out, failed, models = [], 0, {}
    for i in ids:
        if i in best:
            _, line, r = best[i]
            out.append(line)
            if r.get("labels") is None:
                failed += 1
            else:
                models[r.get("model")] = models.get(r.get("model"), 0) + 1
    prefix = 0
    while prefix < len(ids) and ids[prefix] in best:
        prefix += 1
    report.update({"merged": len(out), "missing": len(ids) - len(out), "failed": failed, "served_models": models,
                   "complete_prefix": prefix,
                   "taken_from": {p: sum(1 for i in ids if i in best and best[i][0][1] == p) for p in sorted(parts)}})
    return out, report


def read_parts() -> dict:
    parts = {}
    for path in sorted(glob.glob(os.path.join(RUNS_DIR, LABEL + ".p*.jsonl"))):
        m = re.match(re.escape(LABEL) + r"\.(p[1-9])\.jsonl$", os.path.basename(path))
        if m:
            parts[m.group(1)] = io.open(path, encoding="utf-8").read().split("\n")
    return parts


def self_test() -> int:
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("通过 " if cond else "失败 ") + msg)
        ok = ok and bool(cond)

    ids = [f"c{k}" for k in range(10)]

    def row(i, t, lab=True, model="glm-4.7-flash"):
        return json.dumps({"id": i, "labels": [lab] * 28 if lab is not None else None, "model": model,
                           "finished_utc": f"2026-11-24T00:00:{t:02d}+00:00"}, ensure_ascii=False)
    parts = {"p1": [row("c0", 5), row("c1", 6), row("c2", 7), ""],
             "p2": [row("c3", 1), row("c4", 2, None), row("zz", 3), row("c2", 4)],
             "p3": [row("c5", 1), row("c7", 2), row("c5", 9)]}
    out, rep = merge(ids, parts)
    got = [json.loads(x)["id"] for x in out]
    check(got == ["c0", "c1", "c2", "c3", "c4", "c5", "c7"], "按样本顺序、每个编号一行，缺的就缺着")
    check(json.loads(out[2])["finished_utc"].endswith(":04+00:00"), "重复的编号收最早读完的那一行（跨段）")
    check(json.loads(out[5])["finished_utc"].endswith(":01+00:00") and rep["parts"]["p3"]["duplicate_ids"] == 1,
          "同一段里重复：收最早的一行")
    check(rep["parts"]["p2"]["outside_sample"] == 1 and rep["missing"] == 3 and rep["failed"] == 1
          and rep["complete_prefix"] == 6, "范围外的行不收；缺 3 条、失败 1 条、完整前缀 6 条")
    check(out[0] == parts["p1"][0] and rep["taken_from"] == {"p1": 2, "p2": 3, "p3": 2}, "行的内容原样不改；各段收进的条数")
    print("自检", "全部通过" if ok else "有失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    import t69_glm_runner as runner
    ids = [rid for rid, _ in runner.load_sample(N_USE)]
    parts = read_parts()
    if not parts:
        print("没有段文件：", os.path.join(RUNS_DIR, LABEL + ".p*.jsonl"))
        return 2
    out, rep = merge(ids, parts)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    if a.write:
        path = os.path.join(RUNS_DIR, LABEL + ".jsonl")
        if os.path.exists(path):
            print("已存在，不写：", path)
            return 1
        with io.open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(x + "\n" for x in out))
        print("写好：", path, len(out), "行")
    return 0


if __name__ == "__main__":
    sys.exit(main())

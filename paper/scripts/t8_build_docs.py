# -*- coding: utf-8 -*-
"""T8 · 准备同文多次抽取的 JD 清单

设计（见 data/t8/README.md）：T8 直接用 **T5 的 300 条 JD**。这样同一批 JD 上会同时有
  两个模型的抽取（跨模型）、同一模型的重跑（同模型）、可选的补定义 prompt（干预）、以及 T5 的盲标人工答案，
可以把「两个模型谁对谁错」「分歧是漏抽还是幻觉」直接对到人工答案上，T29 的人工分类可以大部分省掉。

另按行业分层抽 100 条作「同模型重跑」和「补定义 prompt」的子集（两者用同一个子集，便于做 2×2 比较）。
清洗输入直接用语料里的 cleaning_result（已核实 300/300 通过当前代码的清洗契约校验）。

只读：语料快照、T5 抽样索引。输出：data/t8/T8_docs.jsonl、data/t8/T8_manifest.json
"""
from __future__ import annotations

import collections
import hashlib
import importlib.util
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
CORPUS = paths.external("corpus")
T5_INDEX = os.path.join(W, "data", "annotation_samples", "T5_test_set_300_index.jsonl")
OUT = os.path.join(W, "data", "t8")
SEED, SUBSET_N = 20261006, 100

_spec = importlib.util.spec_from_file_location("s6", os.path.join(W, "scripts", "s6_prepare_annotation_samples.py"))
s6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s6)                     # 只为复用修正过的 proportional_alloc


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    ids = [json.loads(l)["record_id"] for l in io.open(T5_INDEX, encoding="utf-8") if l.strip()]
    want = set(ids)
    recs = {}
    with io.open(CORPUS, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r["record_id"] in want:
                    recs[r["record_id"]] = r
    assert len(recs) == len(ids) == 300, (len(recs), len(ids))

    strata = collections.defaultdict(list)
    for rid in ids:
        strata[recs[rid].get("industry") or "未知"].append(rid)
    alloc = s6.proportional_alloc({k: len(v) for k, v in strata.items()}, SUBSET_N)
    rng = random.Random(SEED)
    subset = set()
    for k in sorted(strata):
        subset.update(rng.sample(sorted(strata[k]), alloc[k]))

    path = os.path.join(OUT, "T8_docs.jsonl")
    with io.open(path, "w", encoding="utf-8") as f:
        for rid in ids:
            r = recs[rid]
            cr = r["cleaning_result"]
            f.write(json.dumps({
                "record_id": rid, "industry": r.get("industry"), "title": r.get("title"),
                "jd_chars": sum(len(s.get("text", "")) for s in cr.get("segments") or []),
                "within_subset": rid in subset, "cleaning_result": cr,
            }, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    manifest = {"docs": len(ids), "within_subset": len(subset), "seed": SEED, "source": "T5_test_set_300_index.jsonl",
                "subset_by_industry": {k: alloc[k] for k in sorted(alloc)}, "docs_sha256": digest}
    json.dump(manifest, io.open(os.path.join(OUT, "T8_manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(manifest, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

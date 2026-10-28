# -*- coding: utf-8 -*-
"""T33 · 真实安慰剂与桥接验证用的文档池：4B 没见过的岗位，按随机顺序排好

第 7 章要在真实数据上验证「换了抽取模型时怎么比」（见 artifacts/bridge_equating.md 第五节）：
  旧尺子 = 语料里现成的 DeepSeek 抽取结果（2026-07，模型可能已下线）；新尺子 = 本机 4B（t31_run_4b.py）。
4B 必须没在这些岗位上训练过，否则它和 DeepSeek 的一致会被训练抬高。

规则：
  - 只要语料里由 deepseek-v4-flash 抽取、抽取成功（有技能）的记录
  - 去掉出现在 4B 训练集或开发集里的（按 s6 的岗位内容哈希核对，T5 当初的「零泄漏」就是这样查的）
  - 去掉 T5/T8 那 300 条（它们另有用处）
  - 用固定种子打乱：按这个顺序跑 4B，跑到任何地方停下，已跑的部分都是池子的一个简单随机样本，不会浪费；
    多台机器分跑时，每台取连续的一段即可（每段也是随机样本），但每台都要先跑同样的 30 条对表

只读：语料快照、4B 的 train/dev/test。输出（不进库）：data/t33/pool_docs.jsonl、data/t33/pool_manifest.json
"""
from __future__ import annotations

import collections
import datetime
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
T8_DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
OUT = os.path.join(W, "data", "t33")
MODEL = "deepseek-v4-flash"
SEED = 20261029

_spec = importlib.util.spec_from_file_location("s6", os.path.join(W, "scripts", "s6_prepare_annotation_samples.py"))
s6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s6)                     # 复用 s6 的岗位内容哈希与 4B 切分目录（T5 的泄漏检查用的就是它们）


def split_hashes() -> dict:
    arch = next(d for d in os.listdir(s6.WX) if d.startswith("归") and os.path.isdir(os.path.join(s6.WX, d)))
    out = collections.defaultdict(set)
    for sp in ("train", "dev", "test"):
        for line in io.open(os.path.join(s6.WX, arch, sp + ".jsonl"), encoding="utf-8"):
            if line.strip():
                out[s6.hash_from_msgs(json.loads(line))].add(sp)
    return out


def main() -> int:
    split_of = split_hashes()
    held_out = {json.loads(l)["record_id"] for l in io.open(T8_DOCS, encoding="utf-8") if l.strip()}
    steps = collections.Counter()
    pool, matched = [], collections.Counter()
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        steps["语料全部"] += 1
        sp = split_of.get(s6.hash_from_corpus(r), set())
        for s in sp:
            matched[s] += 1
        if r.get("model_name") != MODEL:
            continue
        steps[f"由 {MODEL} 抽取"] += 1
        a = r.get("annotation") or {}
        cr = r.get("cleaning_result") or {}
        if not any((s.get("name") or "").strip() for s in a.get("skills") or []) or not cr.get("segments"):
            continue
        steps["抽取成功（有技能、有清洗分段）"] += 1
        if sp & {"train", "dev"}:
            continue
        steps["不在 4B 的训练集、开发集里"] += 1
        if r["record_id"] in held_out:
            continue
        steps["再去掉 T5/T8 的 300 条"] += 1
        text = "\n".join(s.get("text", "") for s in cr["segments"] if s.get("kind") != "title")
        pool.append({"record_id": r["record_id"], "industry": r.get("industry"), "title": r.get("title"),
                     "jd_chars": len(text), "in_4b_test_split": "test" in sp, "cleaning_result": cr})
    pool.sort(key=lambda d: d["record_id"])
    random.Random(SEED).shuffle(pool)
    for k, d in enumerate(pool):
        d["pool_rank"] = k

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "pool_docs.jsonl")
    with io.open(path, "w", encoding="utf-8") as f:
        for d in pool:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    manifest = {"built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "seed": SEED, "model_of_archived_extraction": MODEL, "steps": dict(steps),
                "corpus_records_matched_to_4b_splits": dict(matched),
                "pool_size": len(pool), "pool_in_4b_test_split": sum(d["in_4b_test_split"] for d in pool),
                "industries": dict(collections.Counter(d["industry"] for d in pool).most_common()),
                "pool_docs_sha256": sha,
                "order": "按 record_id 排序后用 random.Random(SEED).shuffle 打乱；pool_rank 即运行顺序"}
    json.dump(manifest, io.open(os.path.join(OUT, "pool_manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    assert not any(split_of.get(s6.hash_from_corpus({"cleaning_result": d["cleaning_result"]}), set()) & {"train", "dev"}
                   for d in pool[:500]), "池子里混进了训练过的岗位"
    print(json.dumps({k: v for k, v in manifest.items() if k != "industries"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

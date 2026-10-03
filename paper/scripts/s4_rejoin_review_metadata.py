# -*- coding: utf-8 -*-
"""S4 · 把人工复核元数据回接到重标后的训练集

背景：2026-08-03 schema 迁移后，`reclassify_training_labels.py` 输出只保留了
`messages`，`metadata`（record_id / review_status / reviewer / task_id …）整个丢了。
结果是重标后的 12,142 条训练数据**分不出哪些经过人工复核**。

做法：user 消息的 payload 里，`job_posting` 字段在重标前后**逐字节不变**
（变的只有 schema_version 与 available_fields）。以它的规范化 JSON 哈希为键回接。

产出：
  data/reclassified/train_all_reclassified_with_metadata.jsonl   带回接元数据的训练集
  artifacts/rejoin_report.md                                      回接报告

只读服务器归档与微信分发的文件。产出只写到 paper/ 下。
"""
from __future__ import annotations
import collections, hashlib, io, json, os, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.stdout.reconfigure(encoding="utf-8")

ORIG = os.path.join(paths.external("server_files"), "home", "ubuntu", "artifex-label-studio-training-20260802", "training", "train_all.jsonl")
REC = os.path.join(paths.DATA, "reclassified", "train_all_reclassified.jsonl")
OUTF = os.path.join(paths.DATA, "reclassified", "train_all_reclassified_with_metadata.jsonl")
ART = paths.ARTIFACTS


def key_of(msg_obj):
    u = next(m["content"] for m in msg_obj["messages"] if m["role"] == "user")
    jp = json.loads(u.split("\n", 1)[1])["job_posting"]
    return hashlib.sha256(json.dumps(jp, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def main() -> int:
    idx = {}
    collide = 0
    orig_status = collections.Counter()
    orig_keys = []
    for line in io.open(ORIG, encoding="utf-8"):
        if not line.strip():
            continue
        o = json.loads(line)
        k = key_of(o)
        meta = o.get("metadata") or {}
        orig_status[meta.get("review_status")] += 1
        orig_keys.append((k, meta))
        if k in idx and idx[k].get("record_id") != meta.get("record_id"):
            collide += 1
        idx[k] = meta

    matched = unmatched = 0
    rec_status = collections.Counter()
    seen = set()
    with io.open(OUTF, "w", encoding="utf-8") as g:
        for line in io.open(REC, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            k = key_of(r)
            meta = idx.get(k)
            if meta is None:
                unmatched += 1
                r["metadata"] = {"rejoin": "unmatched"}
            else:
                matched += 1
                seen.add(k)
                r["metadata"] = dict(meta, rejoin="matched_by_job_posting_sha256")
                rec_status[meta.get("review_status")] += 1
            g.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 重标时丢掉的那些原始记录
    dropped = [(k, m) for k, m in orig_keys if k not in seen]
    dropped_status = collections.Counter(m.get("review_status") for _, m in dropped)

    out = {"generated_at": "2026-10-02",
           "original_lines": len(orig_keys), "reclassified_lines": matched + unmatched,
           "matched": matched, "unmatched": unmatched, "key_collisions": collide,
           "original_review_status": dict(orig_status),
           "recovered_review_status": dict(rec_status),
           "dropped_in_reclassification": len(dropped),
           "dropped_review_status": dict(dropped_status),
           "dropped_record_ids": [m.get("record_id") for _, m in dropped]}
    os.makedirs(ART, exist_ok=True)
    json.dump(out, io.open(os.path.join(ART, "rejoin_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    reviewed = rec_status.get("modified", 0) + rec_status.get("approved", 0)
    orig_rev = orig_status.get("modified", 0) + orig_status.get("approved", 0)
    L = []; w = L.append
    w("# S4 · 人工复核元数据回接报告\n")
    w("> 2026-08-03 的重标工具只输出 `messages`，`metadata` 整个丢了，")
    w("> 重标后的训练集分不出哪些经过人工复核。本文把它接回来。\n")
    w("**回接键**：user 消息里的 `job_posting` 字段在重标前后逐字节不变，取其规范化 JSON 的 SHA-256。\n")
    w("## 结果\n")
    w("| | 条数 |")
    w("|---|---:|")
    w(f"| 原始训练集（带 metadata） | {len(orig_keys):,} |")
    w(f"| 重标后训练集（无 metadata） | {matched + unmatched:,} |")
    w(f"| **回接成功** | **{matched:,}** |")
    w(f"| 回接失败 | **{unmatched}** |")
    w(f"| 键冲突（同一 job_posting 对应不同 record） | {collide} |")
    w("")
    w("## 复核状态\n")
    w("| review_status | 原始 | 回接后 |")
    w("|---|---:|---:|")
    for s in sorted(set(orig_status) | set(rec_status), key=str):
        w(f"| `{s}` | {orig_status.get(s, 0):,} | {rec_status.get(s, 0):,} |")
    w(f"| **人工复核小计** | **{orig_rev:,}** | **{reviewed:,}** |")
    w("")
    w(f"## 重标时少掉的 {len(dropped)} 条\n")
    w(f"复核状态分布：`{json.dumps(dict(dropped_status), ensure_ascii=False)}`\n")
    if orig_rev - reviewed:
        w(f"其中 **{orig_rev - reviewed} 条是人工复核过的**——这些在重标阶段丢失，"
          "无法从重标后的训练集里找回（原始训练集里还在）。\n")
    w("## 产出\n")
    w("`data/reclassified/train_all_reclassified_with_metadata.jsonl` —— 重标后的 "
      f"{matched + unmatched:,} 条，每条都带回了 metadata（`rejoin` 字段注明回接方式）。")
    w("后续做「人工复核 vs 未复核」的对比实验时，直接用这个文件。")
    io.open(os.path.join(ART, "rejoin_report.md"), "w", encoding="utf-8").write("\n".join(L))

    print("原始 %d | 重标后 %d | 回接成功 %d | 失败 %d | 冲突 %d"
          % (len(orig_keys), matched + unmatched, matched, unmatched, collide))
    print("复核: 原始 %d → 回接后 %d   %s" % (orig_rev, reviewed, dict(rec_status)))
    print("重标时少掉 %d 条: %s" % (len(dropped), dict(dropped_status)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

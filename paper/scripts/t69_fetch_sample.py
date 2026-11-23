# -*- coding: utf-8 -*-
"""T69 amendment 2（分段并行）：在没有 T66 池文件的云端会话里，从 GoEmotions 官方 CSV 重建 T66 样本的 10,000 条评论。

只取编号和正文，给 t69_glm_runner.py --pool 用。
- 编号：已入库的 T66 启动脚本 data/goemotions/t66/kaggle/study.py 里的 IDS 常量（样本顺序）。
- 正文：三个官方 CSV，各自核对 sha256；同一编号取第一次出现的正文，与 scripts/t66_kaggle_job.py 的 fetch_sample 同法。
- 核对：规范序列化后的样本 sha256 必须是 6b23a7ef…（与 runner 读入时核对的是同一个值）。
输出 data/goemotions/t69/t69_sample.jsonl（每行 record_id、text）。这是语料，不进库。文件已存在时只核对、不覆盖。
用法（在 paper/ 下）：python scripts/t69_fetch_sample.py [--out <路径>]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import urllib.request

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
LAUNCHER = os.path.join(W, "data", "goemotions", "t66", "kaggle", "study.py")
OUT = os.path.join(W, "data", "goemotions", "t69", "t69_sample.jsonl")
# 以下三项与 scripts/t66_kaggle_job.py 相同
GE_URL = "https://storage.googleapis.com/gresearch/goemotions/data/full_dataset/goemotions_{}.csv"
CSV_SHA = {1: "cac049036bad5d68d1081f72b65f2cc51e4df82af05e3e22cfa747051cac1af3",
           2: "f699ecc5aa425c1720c1d02475f1e41815244b680bd75b282eb770d2c76cd84d",
           3: "467f1e7191af00f2e76cc7f425885c2dc304bea8aff284b10e8c460d22f2e1af"}
SAMPLE_SHA = "6b23a7ef727d016317e33f84b74b6ce5dc462eb09cdd4e310cff48e9cf29d0fc"
N_SAMPLE = 10_000


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canon_sha(pairs) -> str:
    return _sha(json.dumps([[i, t] for i, t in pairs], ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def sample_ids() -> list:
    m = re.search(r"^IDS = '([^']*)'$", io.open(LAUNCHER, encoding="utf-8").read(), re.M)
    if not m:
        raise SystemExit("IDS not found in " + LAUNCHER)
    ids = m.group(1).split(",")
    if len(ids) != N_SAMPLE or len(set(ids)) != N_SAMPLE:
        raise SystemExit("bad id list")
    return ids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    if os.path.exists(a.out):
        rows = [json.loads(x) for x in io.open(a.out, encoding="utf-8") if x.strip()]
        ok = len(rows) == N_SAMPLE and canon_sha((r["record_id"], r["text"]) for r in rows) == SAMPLE_SHA
        print(("已存在，核对通过：" if ok else "已存在，但核对不通过：") + a.out)
        return 0 if ok else 1
    ids = sample_ids()
    texts = {}
    for k in (1, 2, 3):
        data = urllib.request.urlopen(GE_URL.format(k), timeout=300).read()
        if _sha(data) != CSV_SHA[k]:
            raise SystemExit(f"goemotions_{k}.csv sha256 mismatch")
        for r in csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")):
            texts.setdefault(r["id"], r["text"])
        print(f"goemotions_{k}.csv ok", flush=True)
    missing = [i for i in ids if i not in texts]
    if missing:
        raise SystemExit(f"{len(missing)} ids not in the CSVs")
    if canon_sha((i, texts[i]) for i in ids) != SAMPLE_SHA:
        raise SystemExit("sample sha256 mismatch")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    tmp = a.out + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for i in ids:
            f.write(json.dumps({"record_id": i, "text": texts[i]}, ensure_ascii=False) + "\n")
    os.replace(tmp, a.out)
    print(f"样本核对通过（{N_SAMPLE} 条，sha256 {SAMPLE_SHA[:8]}…）：{a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

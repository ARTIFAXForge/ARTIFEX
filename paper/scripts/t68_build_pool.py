# -*- coding: utf-8 -*-
"""T68 · 从 Measuring Hate Speech（Kennedy et al.，CC-BY-4.0）的官方 parquet 建评论池和样本（只读数据，不碰模型）。

建池规则（写进 artifacts/t68_mhs_plan.md 第二节）：
- 来源：huggingface.co/datasets/ucberkeley-dlab/measuring-hate-speech 的 measuring-hate-speech.parquet，sha256 见 PARQUET_SHA；
- 一行 = 一位标注员对一条评论的标注；合格评论 = 至少 2 位标注员；
- 按 sha256(「T68|」+ 评论编号) 从小到大排，取前 12,000 条为池，池里前 10,000 条为样本；
- 每条评论记下各位标注员选了 28 个目标人群里的哪些（LABELS ↔ COLS），格式同 T66 的池：
  {"record_id", "text", "platform", "ratings": [{"rater_id", "labels": [...]}]}。
用法（在 paper/ 下）：python scripts/t68_build_pool.py <parquet 路径>
写出 data/mhs/t68/t68_pool.jsonl，打印池和样本的 sha256。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys

PARQUET_SHA = "6819525ce61bc24344df9fc3f7bf48270b31038273cc27c67fc225b51433b0e1"
LABELS = ("asian", "black", "latinx", "middle_eastern", "native_american", "pacific_islander", "white",
          "atheist", "christian", "hindu", "jewish", "mormon", "muslim",
          "immigrant", "migrant_worker", "specific_country", "undocumented",
          "men", "non_binary", "transgender", "transgender_men", "transgender_women", "women",
          "bisexual", "gay", "heterosexual", "lesbian", "cognitive_disability")
COLS = ("target_race_asian", "target_race_black", "target_race_latinx", "target_race_middle_eastern",
        "target_race_native_american", "target_race_pacific_islander", "target_race_white",
        "target_religion_atheist", "target_religion_christian", "target_religion_hindu", "target_religion_jewish",
        "target_religion_mormon", "target_religion_muslim",
        "target_origin_immigrant", "target_origin_migrant_worker", "target_origin_specific_country",
        "target_origin_undocumented",
        "target_gender_men", "target_gender_non_binary", "target_gender_transgender_unspecified",
        "target_gender_transgender_men", "target_gender_transgender_women", "target_gender_women",
        "target_sexuality_bisexual", "target_sexuality_gay", "target_sexuality_straight", "target_sexuality_lesbian",
        "target_disability_cognitive")
assert len(LABELS) == len(COLS) == 28
POOL_N, SAMPLE_N = 12_000, 10_000
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "data", "mhs", "t68", "t68_pool.jsonl")


def build(parquet_path: str) -> list:
    import pandas as pd
    raw = open(parquet_path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != PARQUET_SHA:
        raise SystemExit("parquet sha256 mismatch")
    df = pd.read_parquet(io.BytesIO(raw))
    recs = []
    for cid, g in df.groupby("comment_id", sort=False):
        if len(g) < 2:
            continue
        texts = g["text"].unique()
        if len(texts) != 1:
            raise SystemExit(f"comment {cid}: {len(texts)} different texts")
        ratings = [{"rater_id": str(int(r["annotator_id"])),
                    "labels": [lab for lab, c in zip(LABELS, COLS) if bool(r[c])]} for _, r in g.iterrows()]
        recs.append({"record_id": str(int(cid)), "text": str(texts[0]), "platform": int(g["platform"].iloc[0]),
                     "ratings": ratings})
    recs.sort(key=lambda r: hashlib.sha256(("T68|" + r["record_id"]).encode("utf-8")).hexdigest())
    return recs[:POOL_N]


def sample_sha(pool: list, n: int = SAMPLE_N) -> str:
    canon = json.dumps([[r["record_id"], r["text"]] for r in pool[:n]], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def main() -> int:
    pool = build(sys.argv[1])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        for r in pool:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("pool", len(pool), "comments; file sha256", hashlib.sha256(open(OUT, "rb").read()).hexdigest())
    print("sample", SAMPLE_N, "canonical sha256", sample_sha(pool))
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""T36 · 植入变化：往第二个时间窗的岗位里插入已知技能，真实变化由我们设定

第 7 章要回答「各办法能不能测出真实的变化、测得准不准」。真实数据里不知道真值，所以人为造一个：
  - 取 T33 文档池按 pool_rank 的前 1,000 条（4B 和 GLM 跑文档池时都最先跑到它们），固定种子分成窗 1、窗 2 各 500 条
  - 只往窗 2 里插入 12 个技能，每个技能插入的岗位比例（5% 或 10%；合计平均每条约 0.9 句）就是它在真实尺度上的变化；其余技能真实变化为零
  - 12 个技能里 6 个是 4B 训练时见过的、6 个没见过的（按 4B 训练数据的技能词表核对），都尽量选不挑行业的
  - 不往原文已经提到、或 DeepSeek 已抽出该技能的岗位里插；每条岗位最多插 2 句；句式从几种写法里随机挑
  - 插入方式：在正文最后追加一段（清洗结果里每行一段，类型只有标题和正文；任职要求通常在末尾）
之后用新尺子（4B、GLM）重抽这 500 条改过的岗位（data/t36/planted_w2_docs.jsonl），与窗 1 的原始读数比较。
同一批植入在两窗之外再用来测「新尺子对明确写出的技能检出率是多少」（两窗都植入时可检验「对两窗误差一样」，这一步另做）。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t36_planted_change.py --build       生成改过的窗 2 岗位与清单（data/t36/，不进库）
  python scripts/t36_planted_change.py --self-test   检验插入不破坏格式、比例与清单一致
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import importlib.util
import io
import json
import os
import random
import sys
import unicodedata

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
POOL = os.path.join(W, "data", "t33", "pool_docs.jsonl")
OUT = os.path.join(W, "data", "t36")
CORPUS = paths.external("corpus")
SEED, N_EXPERIMENT, MAX_PER_DOC = 20261031, 1000, 2
# (技能的写法, 植入比例)。见过/没见过按 4B 训练数据的技能词表核对（t17 的 train_vocab + skill_keys）
SEEN = [("Python", 0.05), ("Excel", 0.10), ("数据分析", 0.05), ("项目管理", 0.10), ("SQL", 0.05), ("PPT", 0.10)]
UNSEEN = [("飞书多维表格", 0.05), ("钉钉宜搭", 0.10), ("抖音电商", 0.05), ("数据合规", 0.10), ("出海营销", 0.05), ("碳排放核算", 0.10)]
TEMPLATES = ("熟悉{s}者优先。", "具备{s}相关经验。", "能够熟练运用{s}开展工作。", "有{s}相关项目经验者优先考虑。")

_spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
t17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t17)                    # 复用技能名规范化与 4B 训练词表


def norm(s: str) -> str:
    return "".join(unicodedata.normalize("NFKC", s or "").lower().split())


def plant(doc: dict, sentences: list) -> dict:
    """在正文最后追加句子：每句一段，segment_id 由句子和岗位号决定；normalized_text 同步追加。"""
    d = json.loads(json.dumps(doc, ensure_ascii=False))
    cr = d["cleaning_result"]
    order = max((s.get("source_order", 0) for s in cr["segments"]), default=0)
    for k, text in enumerate(sentences, 1):
        sid = "seg_probe_" + hashlib.sha256(f"{d['record_id']}|{text}".encode("utf-8")).hexdigest()[:12]
        cr["segments"].append({"segment_id": sid, "kind": "body", "text": text, "source_text": text, "source_order": order + k})
    cr["normalized_text"] = (cr.get("normalized_text") or "") + "".join("\n" + t for t in sentences)
    cr["content_hash"] = hashlib.sha256(cr["normalized_text"].encode("utf-8")).hexdigest()
    return d


def build() -> int:
    vocab = t17.train_vocab()
    for name, _ in SEEN + UNSEEN:
        keys = t17.skill_keys([name])
        seen = any(k in vocab for k in keys)
        if seen != ((name, dict(SEEN).get(name)) in SEEN):
            raise SystemExit(f"{name} 的「见过/没见过」与 4B 训练词表不符：{keys}")
    docs = [json.loads(l) for l in io.open(POOL, encoding="utf-8") if l.strip()][:N_EXPERIMENT]
    ids = [d["record_id"] for d in docs]
    a_skills = {}
    want = set(ids)
    for line in io.open(CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r["record_id"] in want:
                a_skills[r["record_id"]] = t17.skill_keys([s["name"] for s in (r.get("annotation") or {}).get("skills") or []
                                                           if (s.get("name") or "").strip()])
    rng = random.Random(SEED)
    order = ids[:]
    rng.shuffle(order)
    w1, w2 = sorted(order[: len(order) // 2]), sorted(order[len(order) // 2:])
    by_id = {d["record_id"]: d for d in docs}
    planted = collections.defaultdict(list)
    plan = []
    for name, rate in sorted(SEEN + UNSEEN, key=lambda x: rng.random()):
        key = sorted(t17.skill_keys([name]))[0]
        text_of = lambda i: norm("\n".join(s["text"] for s in by_id[i]["cleaning_result"]["segments"]))   # noqa: E731
        eligible = [i for i in w2 if norm(key) not in text_of(i) and key not in a_skills.get(i, set())
                    and len(planted[i]) < MAX_PER_DOC]
        n = round(rate * len(w2))
        if len(eligible) < n:
            raise SystemExit(f"{name}：可插的岗位只有 {len(eligible)} 条，不够 {n} 条")
        chosen = sorted(rng.sample(eligible, n))
        for i in chosen:
            planted[i].append({"skill": name, "key": key, "sentence": rng.choice(TEMPLATES).format(s=name)})
        plan.append({"skill": name, "key": key, "seen_by_4b": (name, rate) in SEEN, "rate": rate, "n_planted": n,
                     "eligible": len(eligible), "true_change_share": round(n / len(w2), 4)})
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "planted_w2_docs.jsonl")
    with io.open(path, "w", encoding="utf-8") as f:
        for i in w2:
            d = plant(by_id[i], [p["sentence"] for p in planted.get(i, [])])
            d["planted"] = planted.get(i, [])
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    manifest = {"built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "seed": SEED,
                "experiment_docs": f"T33 文档池 pool_rank 前 {N_EXPERIMENT} 条", "window1": w1, "window2": w2,
                "skills": plan, "docs_modified": sum(1 for i in w2 if planted.get(i)),
                "insertions": sum(len(v) for v in planted.values()), "templates": TEMPLATES,
                "planted_w2_docs_sha256": hashlib.sha256(open(path, "rb").read()).hexdigest()}
    json.dump(manifest, io.open(os.path.join(OUT, "planted_manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in manifest.items() if k not in ("window1", "window2")}, ensure_ascii=False, indent=1))
    return 0


def self_test() -> int:
    doc = {"record_id": "job_x", "cleaning_result": {"normalized_text": "岗位职责\n做账", "content_hash": "h", "segments": [
        {"segment_id": "seg_title", "kind": "title", "text": "会计", "source_text": "会计", "source_order": 0},
        {"segment_id": "seg_a", "kind": "body", "text": "做账", "source_text": "做账", "source_order": 1}]}}
    d = plant(doc, ["熟悉Python者优先。", "具备抖音电商相关经验。"])
    segs = d["cleaning_result"]["segments"]
    assert [s["source_order"] for s in segs] == [0, 1, 2, 3] and segs[-1]["kind"] == "body"
    assert all(s["segment_id"].startswith("seg_") for s in segs) and len({s["segment_id"] for s in segs}) == 4
    assert d["cleaning_result"]["normalized_text"].endswith("\n熟悉Python者优先。\n具备抖音电商相关经验。")
    assert doc["cleaning_result"]["segments"][-1]["segment_id"] == "seg_a", "不能改动原文档"
    vocab = t17.train_vocab()
    assert all(any(k in vocab for k in t17.skill_keys([n])) for n, _ in SEEN), "见过的技能应在 4B 训练词表里"
    assert not any(any(k in vocab for k in t17.skill_keys([n])) for n, _ in UNSEEN), "没见过的技能不应在 4B 训练词表里"
    assert all(len(t17.skill_keys([t.format(s=n)])) >= 1 for n, _ in SEEN + UNSEEN for t in TEMPLATES)
    print("自检通过：插入只追加正文段、编号唯一、不改原文档；见过/没见过的技能与 4B 训练词表一致。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.build:
        return build()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

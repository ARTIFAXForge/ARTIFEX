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
  python scripts/t36_planted_change.py --analyze     按 artifacts/t36_analysis_plan.md 分析（默认 B = 4B：窗 1 取 pool_r1，窗 2 取 planted_r1）
  python scripts/t36_planted_change.py --analyze --b-w1 data/t33/glm_pool/glm53flash_pool.jsonl \
         --b-w2 data/t33/glm_pool/glm53flash_planted.jsonl --tag t36_results_glm      B′ = GLM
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


def analyze(b_w1_path: str, b_w2_path: str, tag: str, r: int = 200, seed: int = 20261101) -> int:
    """按 t36 分析计划：窗 1 用 B 的原文读数，窗 2 用 B 在改过的岗位上的读数；naive 用 A 在窗 1 的存档读数。"""
    import numpy as np
    spec = importlib.util.spec_from_file_location("t34", os.path.join(W, "scripts", "t34_pool_placebo.py"))
    t34 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t34)               # 复用：读数解析（4B/GLM 两种格式）、规范化、读数矩阵、t32 的估计与检验
    t32 = t34.t32
    man = json.load(io.open(os.path.join(OUT, "planted_manifest.json"), encoding="utf-8"))
    w1, w2 = man["window1"], man["window2"]
    planted_keys = {p["key"]: p for p in man["skills"]}
    frozen = json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"]
    family = frozen + [k for k in planted_keys if k not in frozen]
    a_sets = t34.archived_a(w1)
    b1, b2 = t34.b_readings(b_w1_path), t34.b_readings(b_w2_path)
    miss = [i for i in w1 if i not in b1] + [i for i in w2 if i not in b2]
    if miss:
        raise SystemExit(f"还有 {len(miss)} 条岗位没有 B 的读数（窗 1 要 pool 跑到前 1,000 条，窗 2 要 planted 跑完）")
    A1 = t34.matrix([a_sets.get(i, set()) for i in w1], family)
    B1 = t34.matrix([b1[i] for i in w1], family)
    B2 = t34.matrix([b2[i] for i in w2], family)
    docs2 = {json.loads(l)["record_id"]: json.loads(l) for l in io.open(os.path.join(OUT, "planted_w2_docs.jsonl"), encoding="utf-8")}
    # 分批效应：窗 2 里没植入任何句子的岗位，在两次运行（窗 1 那次的全池运行、植入那次）里内容相同、分批不同，读数应当一样
    b_pool = t34.b_readings(b_w1_path)
    untouched = [i for i in w2 if not docs2[i]["planted"] and i in b_pool]
    same = sum(b_pool[i] == b2[i] for i in untouched)
    jac = [len(b_pool[i] & b2[i]) / len(b_pool[i] | b2[i]) if b_pool[i] | b2[i] else 1.0 for i in untouched]
    batching = {"untouched_docs": len(untouched), "identical_skill_sets": same,
                "mean_jaccard": round(sum(jac) / len(jac), 4) if jac else None}
    # B 在植入句上的检出率：植入了该技能的岗位里，B 抽出它的比例
    detect = {}
    for k in planted_keys:
        hit = [k in b2[i] for i in w2 if any(p["key"] == k for p in docs2[i]["planted"])]
        detect[k] = {"n": len(hit), "rate": round(sum(hit) / len(hit), 4) if hit else None}
    t32.K = len(family)
    rng = np.random.default_rng(seed)
    col = {s: j for j, s in enumerate(family)}
    is_planted = np.array([s in planted_keys for s in family])
    cells = {f: {m: {"hits": collections.Counter(), "false": []} for m in t34.METHODS} for f in t34.FRACS}
    est = {f: {k: [] for k in planted_keys} for f in t34.FRACS}
    for _ in range(r):
        for f in t34.FRACS:
            z, n = t32.method_z(rng, A1, B1, B2, A1 * 0, B2 * 0, f, m_gold=2)
            for m in t34.METHODS:
                rej = {int(s[1:]) for s in t32.bh(t32.pvalues(z[m]))}
                cells[f][m]["false"].append(sum(1 for j in rej if not is_planted[j]))
                for k in planted_keys:
                    j = col[k]
                    if j in rej and z[m][j] > 0:
                        cells[f][m]["hits"][k] += 1
            idx = rng.choice(len(w1), n, replace=False)          # 回归估计的点估计（另抽一次桥接样本，只用来看估得准不准）
            theta, _ = t32.regression_estimate(A1, A1[idx], B1[idx])
            for k in planted_keys:
                est[f][k].append(float(B2[:, col[k]].mean() - theta[col[k]]))
    remeasure = {k: float(B2[:, col[k]].mean() - B1[:, col[k]].mean()) for k in planted_keys}
    out = {"tag": tag, "b_w1": os.path.relpath(b_w1_path, W), "b_w2": os.path.relpath(b_w2_path, W), "R": r,
           "family_size": len(family), "batching_check": batching, "detect_rate_on_planted": detect,
           "remeasure_change": remeasure, "by_frac": {}}
    for f in t34.FRACS:
        row = {}
        for m in t34.METHODS:
            h = cells[f][m]["hits"]
            for group, flag in (("seen", True), ("unseen", False)):
                ks = [k for k, p in planted_keys.items() if p["seen_by_4b"] == flag]
                row.setdefault(m, {})[f"power_{group}"] = round(sum(h[k] for k in ks) / (r * len(ks)), 4)
            row[m]["false_changes_mean"] = round(float(np.mean(cells[f][m]["false"])), 3)
        row["bridge_reg_estimate"] = {}
        for k, p in planted_keys.items():
            expected = p["true_change_share"] * (detect[k]["rate"] or 0)
            row["bridge_reg_estimate"][k] = {"expected": round(expected, 4), "bridge_reg_mean": round(float(np.mean(est[f][k])), 4),
                                             "remeasure": round(remeasure[k], 4)}
        out["by_frac"][str(f)] = row
    seen = [detect[k] for k, p in planted_keys.items() if p["seen_by_4b"] and detect[k]["n"]]
    unseen = [detect[k] for k, p in planted_keys.items() if not p["seen_by_4b"] and detect[k]["n"]]
    hs, ns = sum(d["rate"] * d["n"] for d in seen), sum(d["n"] for d in seen)
    hu, nu = sum(d["rate"] * d["n"] for d in unseen), sum(d["n"] for d in unseen)
    zval = t32.two_proportion_z(int(round(hu)), nu, int(round(hs)), ns)       # 正值 = 见过的检出率更高
    out["H6_seen_vs_unseen_detection"] = {"seen": round(hs / ns, 4), "unseen": round(hu / nu, 4), "z": round(zval, 3),
                                          "one_sided_p": round(t32.two_sided_p_value(zval) / 2 if zval > 0 else 1 - t32.two_sided_p_value(zval) / 2, 5)}
    json.dump(out, io.open(os.path.join(paths.ARTIFACTS, f"{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    L = [f"# T36 · 植入变化：各办法能不能测出真实的变化（{tag}）\n",
         f"> 由 `scripts/t36_planted_change.py --analyze` 按 `artifacts/t36_analysis_plan.md` 生成。窗 1、窗 2 各 500 条；"
         f"检验家族 {len(family)} 个技能；桥接样本重抽 {r} 次。\n",
         f"**分批效应检查**：窗 2 里没植入句子的 {batching['untouched_docs']} 条，两次运行（分批不同）读数完全相同的 "
         f"{batching['identical_skill_sets']} 条，平均 Jaccard {batching['mean_jaccard']}。不同则说明窗 1、窗 2 的读数之间多了一层分批带来的差异，"
         "解读误报时要考虑。\n",
         "## B 在植入句上的检出率\n", "| 技能 | 4B 见过 | 植入条数 | 检出率 |", "|---|---|---:|---:|"]
    for k, p in planted_keys.items():
        L.append(f"| {p['skill']} | {'是' if p['seen_by_4b'] else '否'} | {detect[k]['n']} | {detect[k]['rate']} |")
    h6 = out["H6_seen_vs_unseen_detection"]
    L += [f"\n见过的 {h6['seen']:.1%}，没见过的 {h6['unseen']:.1%}（单侧 p = {h6['one_sided_p']}）。\n",
          "## 检出率（植入技能被报为上升的比例）与误报（非植入技能平均每次报出的变化数）\n",
          "| 重抽比例 | 办法 | 检出率：见过 | 检出率：没见过 | 误报 |", "|---|---|---:|---:|---:|"]
    for f, row in out["by_frac"].items():
        for m in t34.METHODS:
            L.append(f"| {float(f):.0%} | {m} | {row[m]['power_seen']:.2f} | {row[m]['power_unseen']:.2f} | {row[m]['false_changes_mean']:.2f} |")
    L += ["\n## 估得准不准（B 尺度上的变化）\n", "| 重抽比例 | 技能 | 期望 | 全量重测 | 回归估计（均值） |", "|---|---|---:|---:|---:|"]
    for f, row in out["by_frac"].items():
        for k, v in row["bridge_reg_estimate"].items():
            L.append(f"| {float(f):.0%} | {planted_keys[k]['skill']} | {v['expected']:.3f} | {v['remeasure']:.3f} | {v['bridge_reg_mean']:.3f} |")
    io.open(os.path.join(paths.ARTIFACTS, f"{tag}.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print(f"已写出 artifacts/{tag}.{{md,json}}；H6：{h6}")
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
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--b-w1", default=os.path.join(W, "data", "model_runs", "4b_ckpt2100", "pool_r1.jsonl"))
    ap.add_argument("--b-w2", default=os.path.join(W, "data", "model_runs", "4b_ckpt2100", "planted_r1.jsonl"))
    ap.add_argument("--tag", default="t36_results")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.build:
        return build()
    if a.analyze:
        return analyze(a.b_w1, a.b_w2, a.tag)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

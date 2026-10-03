# -*- coding: utf-8 -*-
"""T8 · 分析同文多次抽取的结果

输入：data/t8/runs/<label>.jsonl 与 <label>.meta.json（由 t8_run_extraction.py 产生）。
自动识别以下比较（有哪几次运行就算哪几组）：

  cross       A1  vs B1     跨模型（300 条）
  cross_sub   A1  vs B1     同上，但只看 100 条子集——与 within 是同一批 JD，可以直接相减
  within      A1  vs A2     同模型重跑（子集）；若有 B2，B1 vs B2 也算
  op_cross    A1op vs B1op  补定义 prompt 下的跨模型（子集）
  op_effect   A1  vs A1op   同一模型、换 prompt（子集）

指标：
  - 技能集合 Jaccard：规范名精确匹配（与回放同一套规范化）；加 --semantic 再报 bge-m3 两个阈值（0.97 零误合并 / 0.85 文献阈值）
  - 等级、领域、岗位名的一致率；**等级分歧按 JD 写明的年限分档**（检验「定义不足 → 分歧」，复用 s9 的规则）
  - 按行业分层；均值的 bootstrap 区间；同一批 JD 上两组比较的**配对差**
  - 从 Jaccard 反推两次抽取的漏抽率与不对称度（与 a3c_bridge 同一公式），对照第 6 章的临界阈值
配置一致性：成对的两次运行，除了「本该不同」的一项（跨模型只许模型不同；换 prompt 只许 prompt 不同），
其余配置必须完全相同，否则报错退出——配置不一致的比较没有意义。

用法：python t8_analyze.py [--semantic]       写 artifacts/t8_results.{md,json}
     python t8_analyze.py --self-test          用合成数据检验本脚本，不写 artifacts
"""
from __future__ import annotations

import argparse
import collections
import glob
import importlib.util
import io
import json
import os
import random
import shutil
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402

DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = os.path.join(W, "data", "t8", "runs")
OUT = os.path.join(W, "artifacts")
B_REPS, SEED = 2000, 20261007
PARITY_KEYS = ("schema_version", "extractor_version", "docs_sha256")

_spec = importlib.util.spec_from_file_location("s9", os.path.join(W, "scripts", "s9_level_definition.py"))
s9 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s9)                   # 复用 bucket()：按 JD 写明的年限分档


# ———————————————————————————— 读入 ————————————————————————————

def load_docs():
    docs = {}
    for line in io.open(DOCS, encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            segs = d["cleaning_result"]["segments"]
            d["jd_text"] = "\n".join(s["text"] for s in segs if s.get("kind") != "title")
            docs[d["record_id"]] = d
    return docs


def load_runs(run_dir):
    runs = {}
    for meta_path in glob.glob(os.path.join(run_dir, "*.meta.json")):
        label = os.path.basename(meta_path)[: -len(".meta.json")]
        meta = json.load(io.open(meta_path, encoding="utf-8"))
        rows = {}
        p = os.path.join(run_dir, label + ".jsonl")
        if os.path.exists(p):
            for line in io.open(p, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "succeeded":
                        rows[r["record_id"]] = r["annotation"]
        runs[label] = {"meta": meta, "rows": rows}
    return runs


def skills(ann):
    out = set()
    for s in ann.get("skills") or []:
        n = (s.get("name") or "").strip()
        if n:
            out.add(normalize_ontology_name(n))
    return out


def title_of(ann):
    t = ann.get("normalized_title")
    if isinstance(t, dict):
        t = t.get("text")
    return (t or "").strip().lower()


# ———————————————————————————— 语义匹配（可选） ————————————————————————————

_EMB = {}


def _embedder():
    if "fn" not in _EMB:
        import torch
        from transformers import AutoModel, AutoTokenizer
        snap = paths.bge_m3_snapshot()
        tok = AutoTokenizer.from_pretrained(snap)
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        mod = AutoModel.from_pretrained(snap).to(dev).eval()
        if dev == "cuda":
            mod = mod.half()

        @torch.no_grad()
        def fn(texts):
            out = []
            for i in range(0, len(texts), 64):
                b = tok(texts[i:i + 64], padding=True, truncation=True, max_length=64, return_tensors="pt").to(dev)
                v = mod(**b).last_hidden_state[:, 0]
                out.append(torch.nn.functional.normalize(v.float(), dim=-1).cpu())
            return torch.cat(out) if out else torch.empty(0, 1024)
        _EMB["fn"] = fn
    return _EMB["fn"]


def semantic_matches(a_only, b_only, thr):
    """A 独有 × B 独有之间，按相似度从高到低一对一贪心配对（与 s1 同口径）。"""
    if not a_only or not b_only:
        return 0
    fn = _embedder()
    ea, eb = fn(list(a_only)), fn(list(b_only))
    sim = (ea @ eb.T).tolist()
    cand = sorted(((sim[i][j], i, j) for i in range(len(a_only)) for j in range(len(b_only))), reverse=True)
    used_a, used_b, m = set(), set(), 0
    for s, i, j in cand:
        if s < thr:
            break
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            m += 1
    return m


# ———————————————————————————— 比较 ————————————————————————————

def per_doc(a, b, ids, docs, semantic):
    rows = []
    for rid in ids:
        sa, sb = skills(a[rid]), skills(b[rid])
        inter, union = len(sa & sb), len(sa | sb)
        r = {"record_id": rid, "industry": docs[rid].get("industry"),
             "years_bucket": s9.bucket(docs[rid].get("title") or "", docs[rid]["jd_text"]),
             "n_a": len(sa), "n_b": len(sb), "shared": inter,
             "jaccard": inter / union if union else 1.0,
             "level_eq": a[rid].get("level") == b[rid].get("level"),
             "field_eq": a[rid].get("field") == b[rid].get("field"),
             "title_eq": title_of(a[rid]) == title_of(b[rid])}
        if semantic:
            for thr in (0.97, 0.85):
                m = semantic_matches(sa - sb, sb - sa, thr)
                r[f"jaccard_sem_{thr}"] = (inter + m) / (union - m) if union - m else 1.0
        rows.append(r)
    return rows


def boot_mean(vals, rng):
    if not vals:
        return None
    ms = sorted(sum(vals[rng.randrange(len(vals))] for _ in vals) / len(vals) for _ in range(B_REPS))
    return [round(ms[int(.025 * (B_REPS - 1))], 4), round(ms[int(.975 * (B_REPS - 1))], 4)]


def summarize(rows, rng):
    if not rows:
        return {"n": 0}
    j = [r["jaccard"] for r in rows]
    s = {"n": len(rows), "jaccard_mean": round(sum(j) / len(j), 4), "jaccard_ci": boot_mean(j, rng),
         "jaccard_median": round(sorted(j)[len(j) // 2], 4),
         "exact_set_agreement": sum(1 for x in j if x == 1.0),
         "level_agreement": round(sum(r["level_eq"] for r in rows) / len(rows), 4),
         "field_agreement": round(sum(r["field_eq"] for r in rows) / len(rows), 4),
         "title_agreement": round(sum(r["title_eq"] for r in rows) / len(rows), 4)}
    for key in ("jaccard_sem_0.97", "jaccard_sem_0.85"):
        if key in rows[0]:
            v = [r[key] for r in rows]
            s[key + "_mean"] = round(sum(v) / len(v), 4)
    # 反推漏抽率（a3c_bridge 同一公式；独立漏抽假设）
    n1, n2, sh = sum(r["n_a"] for r in rows), sum(r["n_b"] for r in rows), sum(r["shared"] for r in rows)
    if sh:
        t = n1 * n2 / sh
        e1, e2 = 1 - n1 / t, 1 - n2 / t
        s["implied_eps"] = [round(e1, 4), round(e2, 4)]
        s["implied_asymmetry"] = round(abs(e2 - e1), 4)
    # 等级分歧按年限分档
    by = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        by[r["years_bucket"]][0] += not r["level_eq"]
        by[r["years_bucket"]][1] += 1
    s["level_disagreement_by_years"] = {k: {"disagree": v[0], "n": v[1], "rate": round(v[0] / v[1], 4)}
                                        for k, v in by.items()}
    # 行业分层（≥10 条才报）
    ind = collections.defaultdict(list)
    for r in rows:
        ind[r["industry"]].append(r["jaccard"])
    s["jaccard_by_industry"] = {k: {"n": len(v), "mean": round(sum(v) / len(v), 4)}
                                for k, v in sorted(ind.items(), key=lambda kv: -len(kv[1])) if len(v) >= 10}
    return s


def paired_diff(rows_x, rows_y, rng, key="jaccard"):
    """同一批 JD 上两组比较的平均差（y − x）与 bootstrap 区间。"""
    x = {r["record_id"]: r[key] for r in rows_x}
    y = {r["record_id"]: r[key] for r in rows_y}
    ids = sorted(set(x) & set(y))
    if not ids:
        return None
    d = [y[i] - x[i] for i in ids]
    return {"n": len(ids), "mean_diff": round(sum(d) / len(d), 4), "ci": boot_mean(d, rng)}


def parity(ma, mb, allowed):
    keys = PARITY_KEYS + tuple(k for k in ("model_name", "prompt_version", "prompt_sha256") if k not in allowed)
    bad = [k for k in keys if ma.get(k) != mb.get(k)]
    ta, tb = (ma.get("model_settings") or {}).get("temperature"), (mb.get("model_settings") or {}).get("temperature")
    if ta != tb:
        bad.append("temperature")
    return bad


def analyze(run_dir, semantic=False):
    rng = random.Random(SEED)
    docs = load_docs()
    runs = load_runs(run_dir)
    sub_ids = {rid for rid, d in docs.items() if d["within_subset"]}
    plan = [("cross", "A1", "B1", ("model_name",), None),
            ("cross_sub", "A1", "B1", ("model_name",), sub_ids),
            ("within", "A1", "A2", (), sub_ids),
            ("within_B", "B1", "B2", (), sub_ids),
            ("op_cross", "A1op", "B1op", ("model_name",), sub_ids),
            ("op_effect", "A1", "A1op", ("prompt_version", "prompt_sha256"), sub_ids)]
    out = {"runs": {k: {"model": v["meta"].get("model_name"), "prompt_version": v["meta"].get("prompt_version"),
                        "succeeded": len(v["rows"])} for k, v in runs.items()},
           "comparisons": {}, "paired": {}}
    rows_of = {}
    for name, a, b, allowed, restrict in plan:
        if a not in runs or b not in runs:
            continue
        bad = parity(runs[a]["meta"], runs[b]["meta"], allowed)
        if bad:
            raise SystemExit(f"{name}（{a} vs {b}）配置不一致：{bad}。这组比较没有意义，先修正再分析。")
        ids = sorted(set(runs[a]["rows"]) & set(runs[b]["rows"]) & (restrict if restrict is not None else set(docs)))
        rows = per_doc(runs[a]["rows"], runs[b]["rows"], ids, docs, semantic)
        rows_of[name] = rows
        out["comparisons"][name] = {"pair": [a, b], **summarize(rows, rng)}
    if "within" in rows_of and "cross_sub" in rows_of:
        out["paired"]["cross_minus_within"] = paired_diff(rows_of["within"], rows_of["cross_sub"], rng)
    if "op_cross" in rows_of and "cross_sub" in rows_of:
        out["paired"]["op_cross_minus_default_cross"] = paired_diff(rows_of["cross_sub"], rows_of["op_cross"], rng)
        out["paired"]["op_level_agreement_change"] = paired_diff(
            [{"record_id": r["record_id"], "x": float(r["level_eq"])} for r in rows_of["cross_sub"]],
            [{"record_id": r["record_id"], "x": float(r["level_eq"])} for r in rows_of["op_cross"]], rng, key="x")
    thr = json.load(io.open(os.path.join(OUT, "fdr_threshold.json"), encoding="utf-8"))
    out["fdr_critical_asymmetry"] = {f"每窗 {k[1:]} 条": v["critical_asymmetry"] for k, v in thr["results"].items()}
    return out


def write_md(o, path):
    L = []
    w = L.append
    w("# T8 · 同文多次抽取的结果\n")
    w("> 由 `scripts/t8_analyze.py` 生成。运行配置见 `data/t8/runs/*.meta.json`。\n")
    w("## 运行\n")
    w("| 标签 | 模型 | prompt 版本 | 成功条数 |"); w("|---|---|---|---:|")
    for k, v in sorted(o["runs"].items()):
        w(f"| {k} | {v['model']} | {v['prompt_version']} | {v['succeeded']} |")
    names = {"cross": "跨模型（全部）", "cross_sub": "跨模型（子集）", "within": "同模型重跑 A", "within_B": "同模型重跑 B",
             "op_cross": "补定义 prompt 下的跨模型", "op_effect": "同模型换 prompt"}
    w("\n## 主表\n")
    w("| 比较 | 条数 | 技能 Jaccard 均值 [95% CI] | 中位 | 集合完全一致 | 等级一致 | 领域一致 | 岗位名一致 | 反推不对称度 |")
    w("|---|---:|---|---:|---:|---:|---:|---:|---:|")
    for k, c in o["comparisons"].items():
        if not c.get("n"):
            continue
        ci = c["jaccard_ci"]
        w(f"| {names.get(k, k)} | {c['n']} | **{c['jaccard_mean']:.3f}** [{ci[0]:.3f}, {ci[1]:.3f}] | {c['jaccard_median']:.3f} | "
          f"{c['exact_set_agreement']} | {100*c['level_agreement']:.1f}% | {100*c['field_agreement']:.1f}% | "
          f"{100*c['title_agreement']:.1f}% | {c.get('implied_asymmetry', '—')} |")
    p = o["paired"]
    if p:
        w("\n## 同一批 JD 上的配对比较\n")
        if p.get("cross_minus_within"):
            d = p["cross_minus_within"]
            w(f"- **跨模型 − 同模型**（Jaccard）：{d['mean_diff']:+.3f}，95% CI {d['ci']}（{d['n']} 条）。"
              "区间不含 0 → 跨模型分歧显著大于解码随机性；含 0 → 不稳定性主要来自随机性。")
        if p.get("op_cross_minus_default_cross"):
            d = p["op_cross_minus_default_cross"]
            w(f"- **补定义后的跨模型 Jaccard 变化**：{d['mean_diff']:+.3f}，95% CI {d['ci']}（{d['n']} 条）。")
        if p.get("op_level_agreement_change"):
            d = p["op_level_agreement_change"]
            w(f"- **补定义后的跨模型等级一致率变化**：{d['mean_diff']:+.3f}，95% CI {d['ci']}。")
    if "cross" in o["comparisons"]:
        c = o["comparisons"]["cross"]
        w("\n## 等级分歧按 JD 写明的年限分档（跨模型）\n")
        w("| 年限档 | 分歧 / 条数 | 分歧率 |"); w("|---|---:|---:|")
        for b, v in sorted(c["level_disagreement_by_years"].items(), key=lambda kv: -kv[1]["n"]):
            w(f"| {b} | {v['disagree']} / {v['n']} | {100*v['rate']:.1f}% |")
        w("\n若「未写年限」档的分歧率明显更高，即支持「定义不足 → 跨模型分歧」（与 `level_definition.md` 相互印证）。")
        if c.get("jaccard_by_industry"):
            w("\n## 按行业（≥10 条）\n")
            w("| 行业 | 条数 | Jaccard 均值 |"); w("|---|---:|---:|")
            for k, v in c["jaccard_by_industry"].items():
                w(f"| {k} | {v['n']} | {v['mean']:.3f} |")
    w("\n## 接第 6 章\n")
    w(f"反推的漏抽率不对称度（独立漏抽假设），对照临界阈值 `{json.dumps(o.get('fdr_critical_asymmetry'), ensure_ascii=False)}`：")
    w("落在临界值以下说明这两个模型混用时门禁仍可控；超过则两窗**必须**用同一模型。")
    io.open(path, "w", encoding="utf-8").write("\n".join(L))


# ———————————————————————————— 自检 ————————————————————————————

def self_test():
    """用语料里老师模型的结果造合成运行：A2 = A1 轻微扰动，B1 = A1 较大扰动，B1op 扰动介于两者之间。
    只检验脚本逻辑（期望：同模型 > 补定义跨模型 > 跨模型），不产生任何论文数字。"""
    rng = random.Random(1)
    docs = load_docs()
    teacher = {}
    with io.open(paths.external("corpus"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r["record_id"] in docs:
                    a = r.get("annotation") or {}
                    teacher[r["record_id"]] = {"normalized_title": a.get("normalized_title"), "field": a.get("field"),
                                               "level": a.get("level"),
                                               "skills": [{"name": s.get("name")} for s in a.get("skills") or []]}
    levels = ["intern", "junior", "intermediate", "senior", "expert"]

    def perturb(ann, p_skill, p_level):
        sk = [s for s in ann["skills"] if rng.random() > p_skill]
        sk += [{"name": f"合成技能{rng.randrange(10**6)}"} for _ in range(sum(1 for _ in ann["skills"]) - len(sk))]
        lv = ann["level"] if rng.random() > p_level else rng.choice(levels)
        return {**ann, "skills": sk, "level": lv}

    tmp = tempfile.mkdtemp(prefix="t8_analyze_selftest_")
    meta = {"schema_version": "1.3.0", "extractor_version": "x", "docs_sha256": "x",
            "prompt_version": "1.3.3", "prompt_sha256": "p", "model_settings": {"temperature": 0.0}}
    plans = {"A1": ("model-a", None, 0, 0, False), "A2": ("model-a", "A1", 0.05, 0.02, True),
             "B1": ("model-b", "A1", 0.45, 0.20, False), "A1op": ("model-a", "A1", 0.0, 0.0, True),
             "B1op": ("model-b", "A1", 0.25, 0.08, True)}
    made = {}
    for label, (model, base, ps, pl, sub_only) in plans.items():
        m = dict(meta, model_name=model)
        if label.endswith("op"):
            m.update(prompt_version="1.3.3+op1", prompt_sha256="q")
        json.dump(m, io.open(os.path.join(tmp, label + ".meta.json"), "w", encoding="utf-8"))
        with io.open(os.path.join(tmp, label + ".jsonl"), "w", encoding="utf-8") as f:
            for rid, d in docs.items():
                if sub_only and not d["within_subset"]:
                    continue
                ann = teacher[rid] if base is None else perturb(made[base][rid], ps, pl)
                made.setdefault(label, {})[rid] = ann
                f.write(json.dumps({"record_id": rid, "status": "succeeded", "annotation": ann}, ensure_ascii=False) + "\n")
    o = analyze(tmp, semantic=False)
    c = o["comparisons"]
    assert c["within"]["jaccard_mean"] > c["op_cross"]["jaccard_mean"] > c["cross_sub"]["jaccard_mean"], c
    assert o["paired"]["cross_minus_within"]["mean_diff"] < 0
    assert c["cross"]["n"] == 300 and c["within"]["n"] == 100
    write_md(o, os.path.join(tmp, "t8_results.md"))
    # 配置不一致必须被拒绝
    bad = json.load(io.open(os.path.join(tmp, "A2.meta.json"), encoding="utf-8"))
    bad["model_settings"] = {"temperature": 0.7}
    json.dump(bad, io.open(os.path.join(tmp, "A2.meta.json"), "w", encoding="utf-8"))
    try:
        analyze(tmp)
        raise AssertionError("温度不一致的同模型重跑没有被拒绝")
    except SystemExit as e:
        assert "temperature" in str(e)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过（合成数据）：同模型 {c['within']['jaccard_mean']:.3f} > 补定义跨模型 {c['op_cross']['jaccard_mean']:.3f}"
          f" > 跨模型 {c['cross_sub']['jaccard_mean']:.3f}；配对差、分档、配置不一致拒绝均正常。临时文件已清理。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--semantic", action="store_true", help="另算 bge-m3 语义 Jaccard（需本机已有 bge-m3）")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    if not glob.glob(os.path.join(RUNS, "*.meta.json")):
        raise SystemExit("data/t8/runs/ 下还没有运行结果。先用 t8_run_extraction.py 跑。")
    o = analyze(RUNS, semantic=a.semantic)
    json.dump(o, io.open(os.path.join(OUT, "t8_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t8_results.md"))
    print("已写出 artifacts/t8_results.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

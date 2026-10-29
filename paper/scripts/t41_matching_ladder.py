# -*- coding: utf-8 -*-
"""T41 · 匹配阶梯：两个技能什么时候算「同一个」，从严到宽，看一致性和结论怎么变

回答两个问题：
  一、标注员复制的是原文短语，模型输出的是技能名，说法和格式不同，把一致性压低了多少；
  二、换一种匹配，结论会不会变：① 人与人、独立模型之间是否相当；② 蒸馏模型与老师是否明显高于独立模型；
      ③ 人与模型之间是否不高于人与人；④ 类别层上，换模型的差异是否集中在软技能（H8 在 T5 上的探索性版本，不是确认）。

各级（L1–L4 逐级放宽，后一级包含前一级的全部配对；每一级都是一对一配对，同一个技能不会重复计分）：
  L0 原样：只统一大小写、全角半角；人工按原文短语切分，模型按输出的技能名（T17 的旧口径 skills_raw）
  L1 规则：现行主口径（T17 的 skill_keys：拆分、去掉要求语气和包装词、补省略），人工答案和模型输出过同一套规则
  L2 宽松：再去掉「能力、意识、精神、素养、素质」后缀，「协作」记作「合作」（T35 的 loose）
  L3 包含：L2 之后，剩下的里一方包含另一方（较短的至少 2 个字）也算同一个，取最多的一对一配对
  L4 语义：L3 之后，剩下的按 bge-m3 余弦从高到低一对一贪心配对（与 S1、T8a 同口径），t = 0.97、0.85、0.70。
     S1 在 100 对人工判定的技能对上校准过：0.97 没有误合并、几乎不召回；0.70 会把不同的技能合在一起
     （例如「应收账款管理」和「应付账款管理」0.969），所以 L4 的宽端只能当上界，看结论是否随之改变，不看绝对值
  L5 类别：每个技能按 Deming & Kahn (2018) 的类别归类（T40 的规则），比较两边出现了哪些类别

用法（在 paper/ 下）：
  后端 Python：  python scripts/t41_matching_ladder.py --prepare --export data/annotation_results/T5_export_20261028-2256.json
  有 torch 的 Python（D:\\interview-assistant\\.venv）：python scripts/t41_matching_ladder.py --embed
  后端 Python：  python scripts/t41_matching_ladder.py --analyze
  任一 Python：  python scripts/t41_matching_ladder.py --self-test
中间文件写 data/t41/（不进 git）；结果写 artifacts/t41_matching_ladder.{md,json}。
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
TMP = os.path.join(W, "data", "t41")
SETS = os.path.join(TMP, "sets.json")
EMB = os.path.join(TMP, "embeddings.npy")
OUT = paths.ARTIFACTS
SEED, B_REPS = 20261029, 2000
THRESHOLDS = (0.97, 0.85, 0.70)
LEVELS = ["L0", "L1", "L2", "L3"] + [f"L4@{t}" for t in THRESHOLDS] + ["L5"]
MODELS = ("DeepSeek", "4B_r1", "GLM_r1")


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ─── 配对 ───────────────────────────────────────────────────────────

def max_matching_pairs(edges: dict) -> dict:
    """二部图最大匹配（Kuhn）：edges = {左: [右, ...]}，返回 {右: 左}。"""
    match_r = {}

    def augment(u, seen):
        for v in edges.get(u, ()):
            if v in seen:
                continue
            seen.add(v)
            if v not in match_r or augment(match_r[v], seen):
                match_r[v] = u
                return True
        return False
    for u in edges:
        augment(u, set())
    return match_r


def max_matching(edges: dict) -> int:
    return len(max_matching_pairs(edges))


def containment_pairs(a: list, b: list) -> dict:
    return {i: [j for j, y in enumerate(b) if min(len(x), len(y)) >= 2 and (x in y or y in x)] for i, x in enumerate(a)}


def greedy_semantic(a: list, b: list, sim, thr: float) -> int:
    """按相似度从高到低一对一贪心配对；sim(x, y) 返回余弦。"""
    cand = sorted(((sim(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True)
    used_a, used_b, m = set(), set(), 0
    for s, i, j in cand:
        if s < thr:
            break
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            m += 1
    return m


def matched(sa: set, sb: set, level: str, sim=None) -> int:
    """在给定一级上，两组技能里配上的个数。L0–L2、L5 是集合相等；L3、L4 在 L2 的基础上逐级放宽。"""
    exact = sa & sb
    if level in ("L0", "L1", "L2", "L5"):
        return len(exact)
    ra, rb = sorted(sa - sb), sorted(sb - sa)
    pairs = max_matching_pairs(containment_pairs(ra, rb))
    if level == "L3":
        return len(exact) + len(pairs)
    thr = float(level.split("@")[1])                   # 包含关系配上的先拿走，剩下的再做语义贪心
    used_a = set(pairs.values())
    left_a = [x for i, x in enumerate(ra) if i not in used_a]
    left_b = [y for j, y in enumerate(rb) if j not in pairs]
    return len(exact) + len(pairs) + greedy_semantic(left_a, left_b, sim, thr)


def jaccard_m(na: int, nb: int, m: int) -> float:
    return m / (na + nb - m) if na + nb - m else 1.0


# ─── 准备：各来源每条岗位在 L0、L1、L2、L5 上的技能集合 ───────────────

def prepare(export: str) -> int:
    t35 = _load("t35", "t35_instruments.py")
    t40 = _load("t40", "t40_skill_categories.py")
    t17 = t35.t17
    gold = t17.parse_export(export)
    preds = t17.load_predictions()
    inst = {}
    for name, rows in preds.items():
        s = t35.short_name(name)
        if s in MODELS:
            inst[s] = {rid: {"L0": r["_skills_raw"], "L1": r["_skills"]} for rid, r in rows.items()}
    src = {"人工首标": {rid: {"L0": a[0]["skills_raw"], "L1": a[0]["skills"]} for rid, a in gold.items()}}
    dbl = {rid: a[:2] for rid, a in gold.items() if len(a) >= 2}
    src["人1"] = {rid: {"L0": a[0]["skills_raw"], "L1": a[0]["skills"]} for rid, a in dbl.items()}
    src["人2"] = {rid: {"L0": a[1]["skills_raw"], "L1": a[1]["skills"]} for rid, a in dbl.items()}
    src.update(inst)
    strings = set()
    out = {}
    for name, docs in src.items():
        out[name] = {}
        for rid, d in docs.items():
            l2 = t35.loose(set(d["L1"]))
            out[name][rid] = {"L0": sorted(d["L0"]), "L1": sorted(d["L1"]), "L2": sorted(l2),
                              "L5": sorted({t40.category(k) for k in d["L1"]})}
            strings |= l2
    os.makedirs(TMP, exist_ok=True)
    meta = {"export": os.path.relpath(export, W), "doubles": sorted(dbl), "strings": sorted(strings)}
    json.dump({"meta": meta, "sets": out}, io.open(SETS, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"已写出 {os.path.relpath(SETS, W)}：{len(out)} 个来源，{len(strings)} 个待嵌入的技能名，双标 {len(dbl)} 条")
    return 0


# ─── 嵌入（要 torch，本地缓存的 bge-m3，与 t8_analyze 的 _embedder 同口径） ───

def embed() -> int:
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer
    strings = json.load(io.open(SETS, encoding="utf-8"))["meta"]["strings"]
    snap = paths.bge_m3_snapshot()
    tok = AutoTokenizer.from_pretrained(snap)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    mod = AutoModel.from_pretrained(snap).to(dev).eval()
    if dev == "cuda":
        mod = mod.half()
    out = []
    with torch.no_grad():
        for i in range(0, len(strings), 64):
            b = tok(strings[i:i + 64], padding=True, truncation=True, max_length=64, return_tensors="pt").to(dev)
            v = mod(**b).last_hidden_state[:, 0]
            out.append(torch.nn.functional.normalize(v.float(), dim=-1).cpu().numpy())
    np.save(EMB, np.concatenate(out).astype("float32"))
    print(f"已写出 {os.path.relpath(EMB, W)}：{len(strings)} × 1024（{dev}）")
    return 0


# ─── 分析 ───────────────────────────────────────────────────────────

def pair_table(S: dict, a: str, b: str, ids: list, sim) -> dict:
    """一对来源在各级上的逐条 Jaccard（均值与 95% CI）、micro-F1，以及逐条数值（供配对差用）。"""
    res = {}
    for lv in LEVELS:
        key = "L5" if lv == "L5" else "L0" if lv == "L0" else "L1" if lv == "L1" else "L2"
        js, m_sum, n_sum = [], 0, 0
        for i in ids:
            sa, sb = set(S[a][i][key]), set(S[b][i][key])
            m = matched(sa, sb, lv, sim)
            js.append(jaccard_m(len(sa), len(sb), m))
            m_sum += m
            n_sum += len(sa) + len(sb)
        res[lv] = {"jaccard": js, "micro_f1": round(2 * m_sum / n_sum, 4) if n_sum else None}
    return res


def analyze() -> int:
    import numpy as np
    t35 = _load("t35", "t35_instruments.py")           # 复用 bootstrap、McNemar；导入时接上后端，才能用仓库的 BH
    from artifex.evolution.pipeline import benjamini_hochberg_rejections
    boot_mean_ci = t35.boot_ci
    d = json.load(io.open(SETS, encoding="utf-8"))
    S, meta = d["sets"], d["meta"]
    emb = np.load(EMB)
    index = {s: k for k, s in enumerate(meta["strings"])}
    sim = lambda x, y: float(emb[index[x]] @ emb[index[y]])   # noqa: E731
    rng = random.Random(SEED)
    dbl = [i for i in meta["doubles"] if all(i in S[m] for m in MODELS)]
    every = sorted(set(S["人工首标"]).intersection(*(S[m] for m in MODELS)))

    pairs_dbl = [("人1", "人2")] + [(h, m) for m in MODELS for h in ("人1", "人2")] + \
                [("DeepSeek", "GLM_r1"), ("DeepSeek", "4B_r1"), ("4B_r1", "GLM_r1")]
    pairs_all = [("人工首标", m) for m in MODELS] + [("DeepSeek", "GLM_r1"), ("DeepSeek", "4B_r1"), ("4B_r1", "GLM_r1")]
    raw = {"doubles": {f"{a} vs {b}": pair_table(S, a, b, dbl, sim) for a, b in pairs_dbl},
           "all": {f"{a} vs {b}": pair_table(S, a, b, every, sim) for a, b in pairs_all}}

    def summary(t):
        return {lv: {"mean_jaccard": round(float(np.mean(v["jaccard"])), 4), "ci": boot_mean_ci(v["jaccard"], rng),
                     "micro_f1": v["micro_f1"]} for lv, v in t.items()}

    def paired_diff(x, y, lv):
        """同一批岗位上两对的逐条 Jaccard 之差（x − y）的均值与 bootstrap 95% CI。"""
        dv = [p - q for p, q in zip(x[lv]["jaccard"], y[lv]["jaccard"])]
        return {"diff": round(float(np.mean(dv)), 4), "ci": boot_mean_ci(dv, rng)}

    o = {"meta": {"export": meta["export"], "n_doubles": len(dbl), "n_all": len(every), "thresholds": list(THRESHOLDS)},
         "doubles": {k: summary(v) for k, v in raw["doubles"].items()},
         "all": {k: summary(v) for k, v in raw["all"].items()}}
    hm = [f"{h} vs {m}" for m in MODELS for h in ("人1", "人2")]
    checks = {}
    for lv in LEVELS:
        hh = raw["doubles"]["人1 vs 人2"]
        checks[lv] = {
            "human_minus_independent_models": paired_diff(hh, raw["doubles"]["DeepSeek vs GLM_r1"], lv),
            "distilled_minus_independent": paired_diff(raw["all"]["DeepSeek vs 4B_r1"], raw["all"]["DeepSeek vs GLM_r1"], lv),
            "human_model_mean": round(float(np.mean([np.mean(raw["doubles"][k][lv]["jaccard"]) for k in hm])), 4),
            "human_human": round(float(np.mean(hh[lv]["jaccard"])), 4)}
    o["checks"] = checks

    # 类别层上换模型的差异（DeepSeek 对 GLM，同一批岗位，配对 McNemar + BH）：T5 上的探索，不是 H8 的确认
    t40 = _load("t40", "t40_skill_categories.py")
    ids = sorted(set(S["DeepSeek"]) & set(S["GLM_r1"]))
    cats = sorted({c for i in ids for c in set(S["DeepSeek"][i]["L5"]) | set(S["GLM_r1"][i]["L5"])})
    rows, pv = [], {}
    for c in cats:
        a = [c in S["DeepSeek"][i]["L5"] for i in ids]
        b = [c in S["GLM_r1"][i]["L5"] for i in ids]
        only_a = sum(x and not y for x, y in zip(a, b))
        only_b = sum(y and not x for x, y in zip(a, b))
        pv[c] = t35.mcnemar_exact(only_a, only_b)
        grp = "S" if c in t40.S_GROUP else "T" if c in t40.T_GROUP else "other"
        rows.append({"category": c, "group": grp, "rate_deepseek": round(sum(a) / len(ids), 3),
                     "rate_glm": round(sum(b) / len(ids), 3), "p": float(f"{pv[c]:.3g}")})
    rej = benjamini_hochberg_rejections(pv, false_discovery_rate=0.05)
    for r in rows:
        r["significant"] = r["category"] in rej
    o["category_switch"] = {"n_docs": len(ids), "rows": sorted(rows, key=lambda r: r["p"])}
    json.dump(o, io.open(os.path.join(OUT, "t41_matching_ladder.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(OUT, "t41_matching_ladder.md"))
    print("已写出 artifacts/t41_matching_ladder.{md,json}")
    return 0


NAMES = {"L0": "L0 原样", "L1": "L1 规则（主口径）", "L2": "L2 宽松", "L3": "L3 包含",
         "L4@0.97": "L4 语义 ≥0.97", "L4@0.85": "L4 语义 ≥0.85", "L4@0.7": "L4 语义 ≥0.70", "L5": "L5 类别"}


def fmt_ci(x):
    return f"[{x[0]:.3f}, {x[1]:.3f}]" if x else "—"


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    m = o["meta"]
    w("# T41 · 匹配阶梯：两个技能什么时候算「同一个」\n")
    w(f"> 由 `scripts/t41_matching_ladder.py` 生成。T5 盲标（`{m['export']}`），双标 {m['n_doubles']} 条，"
      f"四个来源都有读数的 {m['n_all']} 条。各级定义见脚本开头；L1–L4 逐级放宽，每一级都是一对一配对。")
    w("> L4 的宽端只能当上界：S1 在 100 对人工判定的技能对上校准过，bge-m3 余弦 0.70 会把不同的技能合在一起。\n")
    w("## 一、结论随匹配口径变不变\n")
    w("| 口径 | 人对人 | 人对模型（平均） | 人对人 − 独立模型对 [95% CI] | 蒸馏对 − 独立模型对 [95% CI] |")
    w("|---|---:|---:|---|---|")
    for lv, c in o["checks"].items():
        a, b = c["human_minus_independent_models"], c["distilled_minus_independent"]
        w(f"| {NAMES.get(lv, lv)} | {c['human_human']:.3f} | {c['human_model_mean']:.3f} | "
          f"{a['diff']:+.3f} {fmt_ci(a['ci'])} | {b['diff']:+.3f} {fmt_ci(b['ci'])} |")
    w("\n「人对人 − 独立模型对」在双标的同一批岗位上逐条相减（独立模型对 = DeepSeek 对 GLM）；"
      "「蒸馏对 − 独立模型对」在全部岗位上逐条相减（蒸馏对 = DeepSeek 对 4B）。\n")
    for part, title in (("doubles", f"二、双标 {m['n_doubles']} 条上的平均 Jaccard"), ("all", f"三、全部 {m['n_all']} 条上的平均 Jaccard")):
        w(f"## {title}\n")
        keys = list(o[part])
        w("| 口径 | " + " | ".join(keys) + " |")
        w("|---|" + "---:|" * len(keys))
        for lv in LEVELS:
            w(f"| {NAMES.get(lv, lv)} | " + " | ".join(f"{o[part][k][lv]['mean_jaccard']:.3f}" for k in keys) + " |")
        w("")
    cs = o["category_switch"]
    w(f"## 四、类别层上的换模型差异（DeepSeek 对 GLM，同一批 {cs['n_docs']} 条，配对 McNemar + BH）\n")
    w("T5 上的探索，与 H8 的探索同一批数据，不能当确认。S = 人际与品格类，T = 电脑与软件类。\n")
    w("| 类别 | 组 | DeepSeek | GLM | p | 显著 |")
    w("|---|---|---:|---:|---:|---|")
    for r in cs["rows"]:
        w(f"| {r['category']} | {r['group']} | {r['rate_deepseek']:.3f} | {r['rate_glm']:.3f} | {r['p']:.3g} | {'是' if r['significant'] else ''} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    assert max_matching({0: [0, 1], 1: [0]}) == 2
    assert max_matching({0: [0], 1: [0]}) == 1
    a, b = ["英语", "沟通"], ["英语听说读写", "沟通协调", "沟通表达"]
    assert max_matching(containment_pairs(a, b)) == 2
    assert containment_pairs(["c"], ["c++"]) == {0: []}, "单字不算包含"
    vec = {"x": (1.0, 0.0), "y": (0.96, 0.28), "z": (0.0, 1.0)}
    sim = lambda p, q: vec[p][0] * vec[q][0] + vec[p][1] * vec[q][1]   # noqa: E731
    assert greedy_semantic(["x"], ["y", "z"], sim, 0.9) == 1 and greedy_semantic(["x"], ["z"], sim, 0.9) == 0
    sa, sb = {"python", "英语", "x"}, {"python", "英语听说读写", "y"}
    assert matched(sa, sb, "L1") == 1 and matched(sa, sb, "L3") == 2 and matched(sa, sb, "L4@0.9", sim) == 3
    assert matched(sa, sb, "L4@0.99", sim) == 2, "低于阈值不配"
    assert jaccard_m(0, 0, 0) == 1.0 and abs(jaccard_m(3, 3, 2) - 0.5) < 1e-9
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--export")
    ap.add_argument("--embed", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.prepare:
        if not a.export:
            raise SystemExit("--prepare 需要 --export <T5 的 Label Studio JSON 导出>")
        return prepare(a.export)
    if a.embed:
        return embed()
    if a.analyze:
        return analyze()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

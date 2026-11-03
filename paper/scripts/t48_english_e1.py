# -*- coding: utf-8 -*-
"""T48 · 英文 E1：SkillSpan 上，模型与专家标注、模型与模型的一致性（只描述）

按 artifacts/t43_generality_plan.md 第四节 E1 和改动 4 执行。人工参照 = 专家标注的技能片段 ∪ 知识片段；
两把尺子 GLM-4.7-Flash（ss_glm47_r1）、GLM-5.3-Flash（ss_glm53_r1）各自输出的技能名。三对：专家对 4.7、
专家对 5.3、4.7 对 5.3，都只用两个模型都成功的岗位。匹配阶梯照 T41（同一套一对一配对），英文各级的写法：
  L0 原样：t47 的 norm_en（转小写、去掉首尾标点、合并空白）
  L2 宽松：L0 之后再去掉包装词（前面的 strong/excellent…、ability to/knowledge of/experience with…，
     后面的 skills/ability/knowledge/experience…），& 记作 and；去完为空就保留原样。中文 L1（T17 的规则）没有英文对应
  L3 包含：L2 之后，剩下的里一方按整词包含另一方（较短的至少 2 个字符）也算同一个，取最多的一对一配对
  L4 语义：L3 之后，剩下的按 bge-m3 余弦从高到低一对一贪心配对，t = 0.97、0.85、0.70（宽端只当上界）
  L5 类别：t43 的 category_en()，比较两边出现了哪些类别
另报：专家的技能片段、知识片段分别被模型配上的比例（各自单独配对，只描述）。
公开数据没有双标，人与人的一致性引用 SkillSpan 原文。只分析一次，真跑要加 --final，两边都要读完全部岗位。

用法（在 paper/ 下）：
  后端 Python：  python scripts/t48_english_e1.py --strings      写出目前读到的全部 L2 字符串（不算一致性）
  有 torch 的 Python（D:\\interview-assistant\\.venv）：python scripts/t48_english_e1.py --embed
      只在 CPU 上算缓存里缺的字符串（默认 4 个线程，不和 4B 抢显卡），可以分几次补；都写 data/t48/（不进 git）
  后端 Python：  python scripts/t48_english_e1.py --final
  任一 Python：  python scripts/t48_english_e1.py --self-test
--pair qwen（--strings 和 --final 都加）：按 artifacts/t55_qwen_pair_plan.md 第四节，对 Qwen 那一对做同一口径的 E1
（两把尺子 = T55 导入的 state.json 里的旧、新模型，同 t47 --pair qwen）；嵌入缓存与 GLM 一对共用，只补缺的。
输出：artifacts/t48_e1_skillspan.{md,json}；Qwen 那一对是 t48_e1_skillspan_qwen.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import os
import random
import re
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
EN = os.path.join(W, "data", "english")
TMP = os.path.join(W, "data", "t48")
STRINGS = os.path.join(TMP, "strings.json")
CACHE_STR, CACHE_EMB = os.path.join(TMP, "emb_strings.json"), os.path.join(TMP, "emb.npy")
DOCS = os.path.join(EN, "skillspan_docs.jsonl")
RUNS = {"GLM-4.7": "ss_glm47_r1", "GLM-5.3": "ss_glm53_r1"}
PAIRS = [("专家", "GLM-4.7"), ("专家", "GLM-5.3"), ("GLM-4.7", "GLM-5.3")]
SEED = 20261106
THRESHOLDS = (0.97, 0.85, 0.70)
LEVELS = ["L0", "L2", "L3"] + [f"L4@{t}" for t in THRESHOLDS] + ["L5"]
NAMES = {"L0": "L0 原样", "L2": "L2 宽松", "L3": "L3 包含", "L4@0.97": "L4 语义 ≥0.97", "L4@0.85": "L4 语义 ≥0.85",
         "L4@0.7": "L4 语义 ≥0.70", "L5": "L5 类别"}
ADJ = ("strong", "excellent", "good", "solid", "proven", "effective", "demonstrated", "advanced", "basic")
LEAD = ("ability to", "able to", "knowledge of", "knowledge in", "experience with", "experience in", "experience of",
        "proficiency in", "proficiency with", "proficient in", "proficient with", "understanding of", "familiarity with",
        "familiar with", "expertise in", "skills in", "skill in")
TAIL = ("skills", "skill", "abilities", "ability", "knowledge", "experience", "expertise")


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t41 = _load("t41", "t41_matching_ladder.py")   # 一对一配对、语义贪心、Jaccard：与中文同一实现
_M = {}


def mod(name: str):
    """按需加载 t43（category_en）、t47（norm_en、读运行结果）；--embed 在有 torch 的 Python 里跑，用不到它们。"""
    if name not in _M:
        _M[name] = _load(name, {"t43": "t43_english.py", "t47": "t47_english_pairs.py"}[name])
    return _M[name]


def loose_en(s: str) -> str:
    """L2：在 norm_en 之后去掉包装词；去完为空就保留原样。"""
    x = re.sub(r"\s*&\s*", " and ", s).strip()
    while True:
        y = x
        for w in ADJ + LEAD:
            if y.startswith(w + " "):
                y = y[len(w) + 1:]
        for w in TAIL:
            if y.endswith(" " + w):
                y = y[:-len(w) - 1]
        y = y.strip()
        if y == x or not y:
            break
        x = y
    return x or s


def containment_pairs_en(a: list, b: list) -> dict:
    return {i: [j for j, y in enumerate(b) if min(len(x), len(y)) >= 2 and (f" {x} " in f" {y} " or f" {y} " in f" {x} ")]
            for i, x in enumerate(a)}


def matched_en(sa: set, sb: set, level: str, sim=None) -> int:
    """同 t41.matched，只把包含关系换成整词包含。"""
    exact = sa & sb
    if level in ("L0", "L2", "L5"):
        return len(exact)
    ra, rb = sorted(sa - sb), sorted(sb - sa)
    pairs = t41.max_matching_pairs(containment_pairs_en(ra, rb))
    if level == "L3":
        return len(exact) + len(pairs)
    used_a = set(pairs.values())
    left_a = [x for i, x in enumerate(ra) if i not in used_a]
    left_b = [y for j, y in enumerate(rb) if j not in pairs]
    return len(exact) + len(pairs) + t41.greedy_semantic(left_a, left_b, sim, float(level.split("@")[1]))


def runs_for(pair: str) -> dict:
    """两把尺子的名字 → label。GLM 一对就是 RUNS；Qwen 的两对（T55 的 qwen、T61 的 qwen35）取 t47 的 labels（旧在前）。"""
    if pair == "glm":
        return RUNS
    a, b, name_a, name_b = mod("t47").labels("ss", pair)
    return {name_a: a, name_b: b}


def pairs_for(runs: dict) -> list:
    a, b = list(runs)
    return [("专家", a), ("专家", b), (a, b)]


def keyed(names) -> dict:
    l0 = {k for k in (mod("t47").norm_en(n) for n in names) if k}
    return {"L0": l0, "L2": {loose_en(k) for k in l0}, "L5": {mod("t43").category_en(k) for k in l0}}


def load_sets(runs: dict = RUNS):
    """返回 {来源: {岗位: {L0, L2, L5, 另有专家的 skill、knowledge}}}、岗位总数、各运行读过的岗位数。"""
    docs = [json.loads(l) for l in io.open(DOCS, encoding="utf-8") if l.strip()]
    S = {"专家": {}}
    for d in docs:
        S["专家"][d["record_id"]] = {**keyed(d["spans_skill"] + d["spans_knowledge"]),
                                    "skill": keyed(d["spans_skill"])["L2"], "knowledge": keyed(d["spans_knowledge"])["L2"]}
    seen = {}
    for m, label in runs.items():
        ok, seen[m] = mod("t47").readings(label)
        S[m] = {i: keyed(v) for i, v in ok.items()}
    return S, len(docs), seen


def all_strings(S: dict) -> list:
    return sorted({x for src in S.values() for d in src.values() for x in d["L2"]})


def write_strings(pair: str = "glm") -> int:
    """后端 Python：把目前读到的全部 L2 字符串写给 --embed（只是名字列表，不算任何一致性）。"""
    os.makedirs(TMP, exist_ok=True)
    s = all_strings(load_sets(runs_for(pair))[0])
    json.dump(s, io.open(STRINGS, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"已写出 {os.path.relpath(STRINGS, W)}：{len(s)} 个字符串")
    return 0


# ─── 嵌入（要 torch；只用 CPU，不和 4B 抢显卡；与 t41 的 embed 同口径：CLS 向量、归一化、max_length 64） ───

def embed(threads: int) -> int:
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer
    have = json.load(io.open(CACHE_STR, encoding="utf-8")) if os.path.exists(CACHE_STR) else []
    old = np.load(CACHE_EMB) if have else np.zeros((0, 1024), "float32")
    known = set(have)
    todo = [s for s in json.load(io.open(STRINGS, encoding="utf-8")) if s not in known]
    if not todo:
        print(f"缓存里已有全部 {len(have)} 个字符串")
        return 0
    torch.set_num_threads(threads)
    snap = paths.bge_m3_snapshot()
    tok = AutoTokenizer.from_pretrained(snap)
    model = AutoModel.from_pretrained(snap).eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(todo), 64):
            b = tok(todo[i:i + 64], padding=True, truncation=True, max_length=64, return_tensors="pt")
            out.append(torch.nn.functional.normalize(model(**b).last_hidden_state[:, 0].float(), dim=-1).numpy())
            if i % 1280 == 0:
                print(f"  {i + len(out[-1])}/{len(todo)}", flush=True)
    np.save(CACHE_EMB, np.concatenate([old] + out).astype("float32"))
    json.dump(have + todo, io.open(CACHE_STR, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"已补 {len(todo)} 个字符串（CPU，{threads} 线程），缓存共 {len(have) + len(todo)} 个")
    return 0


# ─── 分析 ───────────────────────────────────────────────────────────

def pair_table(A: dict, B: dict, ids: list, sim, keys=("L0", "L2", "L5")) -> dict:
    res = {}
    for lv in LEVELS:
        key = lv if lv in keys else "L2"
        js, m_sum, n_sum = [], 0, 0
        for i in ids:
            sa, sb = A[i][key], B[i][key]
            m = matched_en(sa, sb, lv, sim)
            js.append(t41.jaccard_m(len(sa), len(sb), m))
            m_sum, n_sum = m_sum + m, n_sum + len(sa) + len(sb)
        res[lv] = {"jaccard": js, "micro_f1": round(2 * m_sum / n_sum, 4) if n_sum else None}
    return res


def span_recall(E: dict, M: dict, ids: list, kind: str, lv: str, sim) -> float:
    """专家某一类片段被模型配上的比例（这一类单独和模型配对）。"""
    m = sum(matched_en(E[i][kind], M[i]["L2"], lv, sim) for i in ids)
    n = sum(len(E[i][kind]) for i in ids)
    return round(m / n, 4) if n else None


def analyze(pair: str = "glm") -> int:
    import numpy as np
    runs = runs_for(pair)
    S, n_docs, seen = load_sets(runs)
    if any(seen[m] < n_docs for m in runs):
        raise SystemExit(f"读过的岗位：{seen}，要 {n_docs}：按计划两边都跑完后才分析一次")
    strings = json.load(io.open(CACHE_STR, encoding="utf-8")) if os.path.exists(CACHE_STR) else []
    miss = set(all_strings(S)) - set(strings)
    if miss:
        raise SystemExit(f"嵌入缓存缺 {len(miss)} 个字符串：先用有 torch 的 Python 跑 --embed")
    emb, index = np.load(CACHE_EMB), {s: k for k, s in enumerate(strings)}
    sim = lambda x, y: float(emb[index[x]] @ emb[index[y]])   # noqa: E731
    ids = [i for i in S["专家"] if all(i in S[m] for m in runs)]
    rng = random.Random(SEED)
    t35 = _load("t35", "t35_instruments.py")                 # boot_ci：与 T41 同一实现
    pairs = {}
    for a, b in pairs_for(runs):
        t = pair_table(S[a], S[b], ids, sim)
        pairs[f"{a} vs {b}"] = {lv: {"mean_jaccard": round(float(np.mean(v["jaccard"])), 4),
                                     "ci": t35.boot_ci(v["jaccard"], rng), "micro_f1": v["micro_f1"]} for lv, v in t.items()}
    recall = {m: {kind: {lv: span_recall(S["专家"], S[m], ids, kind, lv, sim) for lv in ("L2", "L3", "L4@0.85")}
                  for kind in ("skill", "knowledge")} for m in runs}
    size = {src: round(sum(len(S[src][i]["L0"]) for i in ids) / len(ids), 2) for src in S}
    o = {"n_docs": len(ids), "failed": {m: seen[m] - len(S[m]) for m in runs}, "mean_set_size": size,
         "pairs": pairs, "span_recall": recall, "meta": {"run_at": datetime.datetime.now().isoformat(timespec="seconds"),
                                                         "thresholds": list(THRESHOLDS), "seed": SEED}}
    tag = {"glm": "", "qwen": "_qwen", "qwen35": "_qwen35"}[pair]
    if pair in ("qwen", "qwen35"):
        o.update(pair=pair, runs=runs)
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"t48_e1_skillspan{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, f"t48_e1_skillspan{tag}.md"))
    print(f"已写出 artifacts/t48_e1_skillspan{tag}.{{md,json}}：{len(ids)} 份岗位")
    return 0


def write_md(o: dict, path: str) -> None:
    runs = o.get("runs", RUNS)
    pairs = pairs_for(runs)
    pair = o.get("pair")
    who = {"qwen": "Qwen 那一对（T55）的 E1", "qwen35": "Qwen3.5-9B 探索组（T61）的 E1"}.get(pair, "英文 E1")
    L = [f"# T48 · {who}：SkillSpan 上的一致性（只描述）\n",
         f"> 由 `scripts/t48_english_e1.py` 生成，{o['meta']['run_at']}。"
         + {"qwen": "按 `artifacts/t55_qwen_pair_plan.md` 第四节执行（口径同 T43 第四节 E1 与改动 4），",
            "qwen35": "按 `artifacts/t61_qwen35_exploratory_plan.md` 执行（探索性，口径同 T43 第四节 E1 与改动 4），"}.get(
             pair, "按 `artifacts/t43_generality_plan.md` 第四节 E1 与改动 4 执行，")
         + f"只分析这一次。两个模型都成功的岗位 {o['n_docs']} 份（失败：{o['failed']}）。每份岗位平均技能数：{o['mean_set_size']}。"
         "L4 的宽端只当上界。公开数据没有双标，人与人的一致性引用 SkillSpan 原文。\n",
         "## 逐条 Jaccard 均值 [95% CI]（micro-F1）\n", "| 级别 | " + " | ".join(f"{a} 对 {b}" for a, b in pairs) + " |",
         "|---|" + "---:|" * len(pairs)]
    for lv in LEVELS:
        cells = []
        for a, b in pairs:
            r = o["pairs"][f"{a} vs {b}"][lv]
            cells.append(f"{r['mean_jaccard']:.3f} [{r['ci'][0]:.3f}, {r['ci'][1]:.3f}]（{r['micro_f1']}）")
        L.append(f"| {NAMES[lv]} | " + " | ".join(cells) + " |")
    L += ["\n## 专家片段被模型配上的比例\n", "| 模型 | 片段 | L2 | L3 | L4 ≥0.85 |", "|---|---|---:|---:|---:|"]
    L += [f"| {m} | {'技能' if k == 'skill' else '知识'} | " + " | ".join(str(o["span_recall"][m][k][lv]) for lv in ("L2", "L3", "L4@0.85")) + " |"
          for m in runs for k in ("skill", "knowledge")]
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    assert loose_en("strong communication skills") == "communication"
    assert loose_en("ability to work under pressure") == "work under pressure"
    assert loose_en("experience with python") == "python" and loose_en("r&d") == "r and d"
    assert loose_en("skills") == "skills" and loose_en("knowledge management") == "knowledge management"
    assert containment_pairs_en(["docker"], ["docker containers", "dockerfile"]) == {0: [0]}
    sim = lambda x, y: 0.9 if {x, y} == {"teamwork", "collaboration"} else 0.0   # noqa: E731
    a, b = {"python", "docker", "teamwork", "sql"}, {"python", "docker containers", "collaboration", "excel"}
    ms = [matched_en(a, b, lv, sim) for lv in ("L2", "L3", "L4@0.97", "L4@0.85")]
    assert ms == [1, 2, 2, 3], ms
    E = {"d": {**keyed(["Python", "Docker"]), "skill": set(), "knowledge": {"python", "docker"}}}
    M = {"d": keyed(["python", "docker containers"])}
    t = pair_table(E, M, ["d"], sim)
    assert t["L0"]["jaccard"] == [1 / 3] and t["L3"]["jaccard"] == [1.0], t
    assert span_recall(E, M, ["d"], "knowledge", "L3", sim) == 1.0
    assert runs_for("glm") == RUNS and pairs_for(RUNS) == PAIRS          # GLM 一对的口径不因 --pair 改变
    assert runs_for("qwen35") == {"Qwen3-8B": "ss_qwen3_8b_r1", "Qwen3.5-9B": "ss_qwen35_9b_r1"}   # T61
    assert pairs_for({"Qwen2.5-7B-Instruct": "a", "Qwen3-8B": "b"})[2] == ("Qwen2.5-7B-Instruct", "Qwen3-8B")
    print("自检通过：宽松规则、整词包含、逐级放宽的配对个数、逐条 Jaccard 与片段召回都符合预期；--pair 不改 GLM 一对")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strings", action="store_true", help="后端 Python：写出要嵌入的字符串")
    ap.add_argument("--embed", action="store_true", help="有 torch 的 Python：在 CPU 上补算缺的嵌入")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--pair", choices=["glm", "qwen", "qwen35"], default="glm",
                    help="glm = T43 的 GLM 一对；qwen = T55；qwen35 = T61（Qwen3-8B → Qwen3.5-9B，探索性）")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.strings:
        return write_strings(a.pair)
    if a.embed:
        return embed(a.threads)
    if not a.final:
        raise SystemExit("需要 --strings、--embed，或加 --final 确认这是计划规定的那一次分析")
    return analyze(a.pair)


if __name__ == "__main__":
    raise SystemExit(main())

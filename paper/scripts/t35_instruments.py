# -*- coding: utf-8 -*-
"""T35 · 同一批 300 条岗位上，几把「尺子」（人、DeepSeek、4B、GLM）彼此有多一致

T5 的 300 条同时有：两位人工的盲标（67 条双标）、语料里的 DeepSeek、本机 4B（T5_r1/r2）、智谱 GLM（T8 的 r1/r2）。
这里回答四件事：

  一、一致性的参照系：模型和模型之间的一致，与人和人之间相比是高还是低（技能 Jaccard、领域与等级的 κ）
  二、桥接要重抽多少：真实模型对之间，同一技能在同一份岗位上的读数相关 ρ（artifacts/t33_analysis_plan.md 的 H3），
      代入 n/N ≥ (1 − ρ²)/(1 + ε − ρ²)
  三、「原文有据」能把误抽降多少：只保留在岗位原文里逐字出现的技能时，对照两位标注员的并集，精确率和召回各变多少
  四、漏抽的不对称度：各模型对人工答案的召回之差，对照第 6 章的临界阈值
  五、同一批岗位上逐技能比较两把尺子的抽取率（配对，McNemar 精确检验 + BH）：真实出现率在同一批岗位上必然相同，
      所以显著差异全部来自换了尺子——这就是换模型后直接比较会报出的假变化。平均召回接近不代表每个技能都接近，
      门禁看的是每个技能。同模型重跑作对照（应当几乎没有）

技能名用 T17 的同一套规范化（人工答案和模型输出过同一套规则）；读入复用 t17_eval_t5.py。
用法（在 paper/ 下，用后端的 Python）：
  python scripts/t35_instruments.py --export data/annotation_results/T5_export_20261028-2256.json
  python scripts/t35_instruments.py --self-test
输出：artifacts/t35_instruments.{md,json}
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import math
import os
import random
import re
import sys
import unicodedata

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
OUT = paths.ARTIFACTS
B_REPS, SEED = 2000, 20261029
MIN_EVENTS = 10                                       # 估 ρ 时，一个技能在两把尺子各至少出现这么多次
CRITICAL = {100: 0.24, 200: 0.18, 500: 0.12, 1000: 0.08}   # A3b：每窗岗位数 → 漏抽率差的临界值

_spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
t17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t17)                         # 复用读入、技能规范化、κ、P/R/F1


def short_name(name: str) -> str | None:
    if name.startswith("teacher_deepseek"):
        return "DeepSeek"
    m = re.match(r"4b_ckpt(\d+)_T5_(r\d+)$", name)
    if m:                                       # 2100 是论文用的那个；其他检查点（T45）带上步数，免得互相覆盖
        return f"4B_{m.group(2)}" if m.group(1) == "2100" else f"4B{m.group(1)}_{m.group(2)}"
    m = re.match(r"T8_glm53flash_(r\d+)$", name)
    if m:
        return f"GLM_{m.group(1)}"
    return None


def norm_text(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or "").lower())


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def boot_ci(vals, rng):
    vals = list(vals)
    if not vals:
        return None
    means = sorted(sum(vals[rng.randrange(len(vals))] for _ in vals) / len(vals) for _ in range(B_REPS))
    return [round(means[int(.025 * (B_REPS - 1))], 4), round(means[int(.975 * (B_REPS - 1))], 4)]


def pair_skills(x: dict, y: dict, ids, rng) -> dict:
    js = [jaccard(x[i], y[i]) for i in ids]
    f1 = t17.prf([x[i] for i in ids], [y[i] for i in ids])["f1"]
    return {"n": len(ids), "mean_jaccard": round(float(np.mean(js)), 4), "ci": boot_ci(js, rng), "micro_f1": f1}


def pair_label(x: dict, y: dict, ids, key) -> dict:
    pairs = [(x[i].get(key), y[i].get(key)) for i in ids if x[i].get(key) and y[i].get(key)]
    if not pairs:
        return {"n": 0}
    return {"n": len(pairs), "agreement": round(sum(a == b for a, b in pairs) / len(pairs), 4), "kappa": t17.kappa(pairs)}


def phi_per_skill(x: dict, y: dict, ids) -> list:
    """同一技能在同一份岗位上两把尺子读数（有/没有）的相关。只算两把尺子各至少出现 MIN_EVENTS 次的技能。"""
    keys = sorted({k for i in ids for k in x[i] | y[i]})
    out = []
    for k in keys:
        a = np.array([k in x[i] for i in ids], float)
        b = np.array([k in y[i] for i in ids], float)
        if a.sum() < MIN_EVENTS or b.sum() < MIN_EVENTS or a.std() == 0 or b.std() == 0:
            continue
        out.append((k, float(np.corrcoef(a, b)[0, 1]), int(a.sum()), int(b.sum())))
    return out


def bridge_share(rho: float, eps: float) -> float:
    return (1 - rho ** 2) / (1 + eps - rho ** 2)


def mcnemar_exact(b: int, c: int) -> float:
    """配对二值读数的 McNemar 精确检验（双侧）：b、c 是两种不一致的份数。"""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired_prevalence(x: dict, y: dict, ids, min_total=MIN_EVENTS, q=0.05) -> dict:
    """同一批岗位上逐技能比较两把尺子的抽取率；BH 控制 FDR。"""
    from artifex.evolution.pipeline import benjamini_hochberg_rejections
    keys = sorted({k for i in ids for k in x[i] | y[i]})
    rows, pv = [], {}
    for k in keys:
        a = sum(k in x[i] for i in ids)
        b_ = sum(k in y[i] for i in ids)
        if max(a, b_) < min_total:
            continue
        only_x = sum(k in x[i] and k not in y[i] for i in ids)
        only_y = sum(k in y[i] and k not in x[i] for i in ids)
        p = mcnemar_exact(only_x, only_y)
        pv[k] = p
        rows.append({"skill": k, "rate_a": round(a / len(ids), 3), "rate_b": round(b_ / len(ids), 3), "p": p})
    rej = benjamini_hochberg_rejections(pv, false_discovery_rate=q)
    rows.sort(key=lambda r: r["p"])
    return {"n_docs": len(ids), "skills_tested": len(rows), "significant": len(rej),
            "share_significant": round(len(rej) / len(rows), 3) if rows else None,
            "top": [{**r, "p": float(f"{r['p']:.3g}")} for r in rows[:10]]}


LOOSE_SUFFIXES = ("能力", "意识", "精神", "素养", "素质")


def loose(skills: set) -> set:
    """更宽松的归一（检验「差异是不是只是叫法不同」）：去掉一层「能力/意识/精神/素养/素质」后缀，「协作」统一为「合作」。
    规则是通用的，不针对任何具体技能挑选；去掉后缀后少于 2 个字的保留原样。"""
    out = set()
    for s in skills:
        for suf in LOOSE_SUFFIXES:
            if s.endswith(suf) and len(s) - len(suf) >= 2:
                s = s[: -len(suf)]
                break
        out.add(s.replace("协作", "合作"))
    return out


def verbatim(skills: set, text: str) -> set:
    t = norm_text(text)
    return {s for s in skills if norm_text(s) and norm_text(s) in t}


def analyze(gold: dict, preds: dict, meta: dict) -> dict:
    rng = random.Random(SEED)
    inst = {}
    for name, rows in preds.items():
        s = short_name(name)
        if s:
            inst[s] = {rid: {"skills": r["_skills"], "field": r.get("field"), "level": r.get("level")} for rid, r in rows.items()}
    primary = {rid: {"skills": a[0]["skills"], "field": a[0].get("field"), "level": a[0].get("level")} for rid, a in gold.items()}
    dbl = {rid: a[:2] for rid, a in gold.items() if len(a) >= 2}
    h1 = {rid: {"skills": a[0]["skills"], "field": a[0].get("field"), "level": a[0].get("level")} for rid, a in dbl.items()}
    h2 = {rid: {"skills": a[1]["skills"], "field": a[1].get("field"), "level": a[1].get("level")} for rid, a in dbl.items()}
    names = sorted(inst)
    o = {"instruments": {n: len(v) for n, v in inst.items()}, "n_gold": len(primary), "n_double": len(dbl)}

    # 一、一致性：67 条双标上（人与人、人与模型、模型与模型，同一批岗位）；300 条上（模型与模型、人工首标与模型）
    dbl_ids = sorted(i for i in dbl if all(i in inst[n] for n in names))
    sk = lambda d: {i: v["skills"] for i, v in d.items()}      # noqa: E731
    on_dbl = {"人1 vs 人2": pair_skills(sk(h1), sk(h2), dbl_ids, rng)}
    for n in names:
        on_dbl[f"人1 vs {n}"] = pair_skills(sk(h1), sk(inst[n]), dbl_ids, rng)
        on_dbl[f"人2 vs {n}"] = pair_skills(sk(h2), sk(inst[n]), dbl_ids, rng)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            on_dbl[f"{a} vs {b}"] = pair_skills(sk(inst[a]), sk(inst[b]), dbl_ids, rng)
    o["skills_on_doubles"] = on_dbl
    on_all, labels = {}, {}
    for i, a in enumerate(names):
        ids = sorted(set(inst[a]) & set(primary))
        on_all[f"人工首标 vs {a}"] = pair_skills(sk(primary), sk(inst[a]), ids, rng)
        labels[f"人工首标 vs {a}"] = {k: pair_label(primary, inst[a], ids, k) for k in ("field", "level")}
        for b in names[i + 1:]:
            ids = sorted(set(inst[a]) & set(inst[b]))
            on_all[f"{a} vs {b}"] = pair_skills(sk(inst[a]), sk(inst[b]), ids, rng)
            labels[f"{a} vs {b}"] = {k: pair_label(inst[a], inst[b], ids, k) for k in ("field", "level")}
    labels["人1 vs 人2（双标）"] = {k: pair_label(h1, h2, sorted(dbl), k) for k in ("field", "level")}
    o["skills_on_all"], o["labels"] = on_all, labels

    # 二、真实模型对的 ρ 与重抽比例
    rho = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ids = sorted(set(inst[a]) & set(inst[b]))
            ph = phi_per_skill(sk(inst[a]), sk(inst[b]), ids)
            if not ph:
                continue
            r = np.array([p[1] for p in ph])
            med = float(np.median(r))
            rho[f"{a} vs {b}"] = {
                "skills": len(ph), "rho_median": round(med, 3),
                "rho_q25": round(float(np.quantile(r, .25)), 3), "rho_q75": round(float(np.quantile(r, .75)), 3),
                "bridge_share_eps0.5_at_median": round(bridge_share(med, 0.5), 3),
                "bridge_share_eps1_at_median": round(bridge_share(med, 1.0), 3),
                "examples": [{"skill": k, "rho": round(v, 3), "n_a": na, "n_b": nb} for k, v, na, nb in sorted(ph, key=lambda p: -p[2])[:8]]}
    o["rho"] = rho

    # 三、「原文有据」：只保留逐字出现在原文里的技能，对照两位标注员的并集
    union = {i: h1[i]["skills"] | h2[i]["skills"] for i in dbl}
    vb = {}
    for n in names + ["人1", "人2"]:
        src = h1 if n == "人1" else h2 if n == "人2" else inst[n]
        ids = [i for i in sorted(dbl) if i in src and i in meta]
        if not ids:
            continue
        full = [src[i]["skills"] for i in ids]
        kept = [verbatim(src[i]["skills"], meta[i]["jd_text"]) for i in ids]
        ref = [union[i] for i in ids]
        p_full, p_kept = t17.prf(ref, full), t17.prf(ref, kept)
        vb[n] = {"n_docs": len(ids), "share_verbatim": round(sum(map(len, kept)) / max(sum(map(len, full)), 1), 4),
                 "precision_all": p_full["precision"], "precision_verbatim": p_kept["precision"],
                 "recall_all": p_full["recall"], "recall_verbatim": p_kept["recall"]}
    o["verbatim"] = vb

    # 四、漏抽的不对称度（对人工首标的召回之差）
    rec = {}
    for n in names:
        ids = sorted(set(inst[n]) & set(primary))
        rec[n] = t17.prf([primary[i]["skills"] for i in ids], [inst[n][i]["skills"] for i in ids])
    asym = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d = abs(rec[a]["recall"] - rec[b]["recall"])
            asym[f"{a} vs {b}"] = {"omission_gap": round(d, 4),
                                   "extra_rate_gap": round(abs(rec[a]["extra_rate"] - rec[b]["extra_rate"]), 4),
                                   "beyond_critical_at": [n for n, c in CRITICAL.items() if d > c]}
    o["recall_vs_primary"] = {n: {k: r[k] for k in ("precision", "recall", "f1", "omission_rate", "extra_rate")} for n, r in rec.items()}
    o["omission_asymmetry"] = asym

    # 五、同一批岗位上逐技能比较抽取率（换尺子 = 假变化）；同模型重跑作对照。另用更宽松的归一重算，看差异是不是只是叫法不同
    paired, paired_loose, paired_verbatim = {}, {}, {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ids = sorted(set(inst[a]) & set(inst[b]))
            paired[f"{a} vs {b}"] = paired_prevalence(sk(inst[a]), sk(inst[b]), ids)
            la = {r: loose(v) for r, v in sk(inst[a]).items()}
            lb = {r: loose(v) for r, v in sk(inst[b]).items()}
            paired_loose[f"{a} vs {b}"] = paired_prevalence(la, lb, ids)
            ids_m = [r for r in ids if r in meta]        # 只保留原文里逐字出现的技能（「原文有据」）
            va = {r: verbatim(inst[a][r]["skills"], meta[r]["jd_text"]) for r in ids_m}
            vb_ = {r: verbatim(inst[b][r]["skills"], meta[r]["jd_text"]) for r in ids_m}
            paired_verbatim[f"{a} vs {b}"] = paired_prevalence(va, vb_, ids_m)
    o["paired_prevalence"], o["paired_prevalence_loose"] = paired, paired_loose
    o["paired_prevalence_verbatim"] = paired_verbatim
    return o


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    w("# T35 · 同一批岗位上，人和几个模型彼此有多一致\n")
    w(f"> 由 `scripts/t35_instruments.py` 生成。人工答案 {o['n_gold']} 条（双标 {o['n_double']} 条）；"
      f"模型：{'、'.join(f'{k} {v} 条' for k, v in o['instruments'].items())}。技能名用 T17 的同一套规范化。\n")
    w("## 一、技能一致性的参照系\n")
    w("### 在 67 条双标上（同一批岗位，人与人、人与模型、模型与模型可以直接比）\n")
    w("| 比较 | 平均 Jaccard [95% CI] | micro-F1 |")
    w("|---|---|---:|")
    for k, v in o["skills_on_doubles"].items():
        w(f"| {k} | {v['mean_jaccard']:.3f} {v['ci']} | {v['micro_f1']:.3f} |")
    w("\n### 在全部 300 条上\n")
    w("| 比较 | 条数 | 平均 Jaccard [95% CI] | micro-F1 | 领域一致率（κ） | 等级一致率（κ） |")
    w("|---|---:|---|---:|---|---|")
    for k, v in o["skills_on_all"].items():
        lb = o["labels"].get(k, {})
        cell = lambda x: f"{x['agreement']:.3f}（{x['kappa']}）" if x.get("n") else "—"   # noqa: E731
        w(f"| {k} | {v['n']} | {v['mean_jaccard']:.3f} {v['ci']} | {v['micro_f1']:.3f} | "
          f"{cell(lb.get('field', {}))} | {cell(lb.get('level', {}))} |")
    hh = o["labels"].get("人1 vs 人2（双标）", {})
    if hh:
        w(f"\n人与人（67 条双标）：领域一致率 {hh['field'].get('agreement')}（κ {hh['field'].get('kappa')}），"
          f"等级一致率 {hh['level'].get('agreement')}（κ {hh['level'].get('kappa')}）。\n")
    w("## 二、桥接要重抽多少：真实模型对的 ρ\n")
    w(f"同一技能在同一份岗位上两个模型读数的相关；只算两个模型各至少出现 {MIN_EVENTS} 次的技能（所以偏向常见技能）。"
      "重抽比例按 n/N ≥ (1 − ρ²)/(1 + ε − ρ²) 用中位数 ρ 算。\n")
    w("| 模型对 | 技能数 | ρ 中位数 [四分位] | 重抽比例 ε=0.5 | ε=1 |")
    w("|---|---:|---|---:|---:|")
    for k, v in o["rho"].items():
        w(f"| {k} | {v['skills']} | {v['rho_median']} [{v['rho_q25']}, {v['rho_q75']}] | "
          f"{v['bridge_share_eps0.5_at_median']:.0%} | {v['bridge_share_eps1_at_median']:.0%} |")
    w("\n## 三、「原文有据」能把误抽降多少（67 条双标，对照两位标注员的并集）\n")
    w("| 来源 | 逐字出现在原文里的比例 | 精确率：全部 → 只留原文有据 | 召回：全部 → 只留原文有据 |")
    w("|---|---:|---|---|")
    for k, v in o["verbatim"].items():
        w(f"| {k} | {v['share_verbatim']:.0%} | {v['precision_all']:.3f} → {v['precision_verbatim']:.3f} | "
          f"{v['recall_all']:.3f} → {v['recall_verbatim']:.3f} |")
    w("\n人1、人2 对照的并集包含他们自己，所以两行只作参照（精确率必然为 1）。\n")
    w("## 四、漏抽的不对称度（对人工首标的召回之差）\n")
    w("| 模型对 | 漏抽率差 | 多抽率差 | 超过第 6 章临界值的每窗岗位数 |")
    w("|---|---:|---:|---|")
    for k, v in o["omission_asymmetry"].items():
        w(f"| {k} | {v['omission_gap']:.3f} | {v['extra_rate_gap']:.3f} | {v['beyond_critical_at'] or '都没超过'} |")
    w("\n各模型对人工首标：\n")
    w("| 模型 | 精确率 | 召回 | F1 |")
    w("|---|---:|---:|---:|")
    for k, v in o["recall_vs_primary"].items():
        w(f"| {k} | {v['precision']:.3f} | {v['recall']:.3f} | {v['f1']:.3f} |")
    w("\n注意：这里是**平均**召回之差。门禁是逐个技能检验的，平均接近不代表每个技能都接近，见第五节。\n")
    w("## 五、同一批岗位上，换一把尺子会让多少技能的抽取率「显著变化」\n")
    w(f"同一批岗位的真实出现率必然相同，所以下面的显著差异全部来自换了尺子：窗 1 用一个模型、窗 2 用另一个模型时，"
      f"这些技能就会被报成「变了」。逐技能做配对的 McNemar 精确检验，BH 控制 FDR 5%；只看在任一模型里至少出现 {MIN_EVENTS} 次的技能。"
      "同模型重跑（r1 vs r2）是对照：同一把尺子，应当几乎没有。\n")
    w("| 比较 | 岗位数 | 检验的技能数 | 显著不同 | 比例 |")
    w("|---|---:|---:|---:|---:|")
    for k, v in o["paired_prevalence"].items():
        share = f"{v['share_significant']:.0%}" if v["share_significant"] is not None else "—"
        w(f"| {k} | {v['n_docs']} | {v['skills_tested']} | {v['significant']} | {share} |")
    for k, v in o["paired_prevalence"].items():
        if v["significant"]:
            cells = "；".join(f"{r['skill']}（{r['rate_a']:.0%} vs {r['rate_b']:.0%}）" for r in v["top"][:6])
            w(f"\n- **{k}** 差得最显著的：{cells}")
    w("\n### 换一套更宽松的归一：差异是不是只是叫法不同\n")
    w(f"再去掉一层「{'/'.join(LOOSE_SUFFIXES)}」后缀、把「协作」统一为「合作」后重算（规则通用，不针对具体技能）。"
      "如果显著个数大幅下降，说明换模型的差异主要是叫法；归一后仍然显著的，是对「哪些技能值得列、拆多细」的实质判断不同。\n")
    w("最后一列是另一种做法：只统计原文里逐字出现的技能（「原文有据」），看换模型的影响会不会变小。\n")
    w("| 比较 | 原归一：显著 / 检验 | 宽松归一：显著 / 检验 | 只留原文有据：显著 / 检验 |")
    w("|---|---|---|---|")
    for k, v in o["paired_prevalence"].items():
        lv = o["paired_prevalence_loose"][k]
        vv = o["paired_prevalence_verbatim"][k]
        w(f"| {k} | {v['significant']} / {v['skills_tested']} | {lv['significant']} / {lv['skills_tested']} | "
          f"{vv['significant']} / {vv['skills_tested']} |")
    for k, v in o["paired_prevalence_loose"].items():
        if v["significant"] and "GLM" in k:
            cells = "；".join(f"{r['skill']}（{r['rate_a']:.0%} vs {r['rate_b']:.0%}）" for r in v["top"][:8])
            w(f"\n- **{k}**（宽松归一后）仍然显著的：{cells}")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def self_test() -> int:
    a = {"python", "sql", "沟通能力"}
    assert jaccard(a, a) == 1.0 and jaccard(a, set()) == 0.0
    assert verbatim({"python", "数据分析", "c++"}, "熟悉 Python 与 C++，会做数据 分析") == {"python", "c++", "数据分析"}
    x = {i: ({"k"} if i % 2 else set()) for i in range(40)}
    ph = phi_per_skill(x, x, list(range(40)))
    assert len(ph) == 1 and abs(ph[0][1] - 1) < 1e-9
    assert abs(bridge_share(0.0, 0.5) - 2 / 3) < 1e-9
    assert short_name("4b_ckpt2100_T5_r2") == "4B_r2" and short_name("T8_glm53flash_r1") == "GLM_r1"
    assert short_name("4b_ckpt600_T5_r1") == "4B600_r1", "别的检查点不能和 2100 抢同一个名字"
    assert mcnemar_exact(0, 0) == 1.0 and abs(mcnemar_exact(0, 10) - 2 / 1024) < 1e-12 and mcnemar_exact(5, 5) == 1.0
    same = paired_prevalence(x, x, list(range(40)))
    assert same["skills_tested"] == 1 and same["significant"] == 0
    y = {i: ({"k"} if i < 30 else set()) for i in range(40)}
    assert paired_prevalence({i: set() for i in range(40)}, y, list(range(40)))["significant"] == 1
    assert loose({"沟通能力", "团队协作", "逻辑思维能力", "c++", "英语", "敬业精神", "学习能力"}) == {"沟通", "团队合作", "逻辑思维", "c++", "英语", "敬业", "学习"}
    assert loose({"能力"}) == {"能力"}            # 去掉后缀后不足 2 个字的保留原样
    print("自检通过：Jaccard、原文逐字匹配、逐技能相关、重抽比例公式、运行名识别、McNemar 精确检验与逐技能配对比较都对。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--export")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.export:
        raise SystemExit("需要 --export <T5 的 Label Studio JSON 导出>")
    o = analyze(t17.parse_export(a.export), t17.load_predictions(), t17.docs_meta())
    json.dump(o, io.open(os.path.join(OUT, "t35_instruments.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t35_instruments.md"))
    print("已写出 artifacts/t35_instruments.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

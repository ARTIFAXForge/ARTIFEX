# -*- coding: utf-8 -*-
"""T44 · H9：在新尺子跑之前，能不能预测哪些技能会变（按 artifacts/t33_analysis_plan.md 的改动 8 执行）

预测量（只用旧尺子 A = 语料里的 DeepSeek 存档）：200 个技能各自的「原文照抄率」v_s
  = A 在文档池全部岗位上抽出技能 s 的各次里，模型输出的技能名（NFKC、小写、去掉空白后）出现在岗位原文里的比例。
  名字照抄自原文的技能（如 Python）有现成的词作锚；靠推断得出的技能（如责任心）没有，不同模型的判断尺度就可能不同。
结果量：同一批岗位上两把尺子读数的相关 ρ_s（与 H8a 相同：φ，两把尺子各至少出现 10 次的技能）。
H9：v_s 与 ρ_s 的 Spearman 相关为正（单侧置换检验 10,000 次，α = 0.05）。
次要（只报告）：v_s 与相对变化 |p_B − p_A| / p_A 的 Spearman 相关为负。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t44_anchoring.py --freeze            在 GLM 跑文档池之前，只用 A 算出 v_s（写 data/t33/skills_top200_anchoring.json）
  python scripts/t44_anchoring.py --b-run data/t33/glm_pool/glm53flash_pool.jsonl --tag t44_h9_glm --final
  python scripts/t44_anchoring.py --tag t44_h9_4b --final      （B = 4B，全池跑完之后，只描述）
  python scripts/t44_anchoring.py --self-test
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import sys
import unicodedata

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
ANCHOR = os.path.join(W, "data", "t33", "skills_top200_anchoring.json")
GLM_POOL = os.path.join(W, "data", "t33", "glm_pool", "glm53flash_pool.jsonl")
PERMS, SEED = 10000, 20261105


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t34 = _load("t34", "t34_pool_placebo.py")


def norm_text(s: str) -> str:
    """与 T35 相同：NFKC、小写、去掉全部空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or "").lower())


def doc_text(doc: dict) -> str:
    cr = doc["cleaning_result"]
    return cr.get("normalized_text") or "\n".join(s["text"] for s in cr["segments"])


def freeze() -> int:
    if os.path.exists(GLM_POOL):
        raise SystemExit("GLM 已经开始跑文档池了：预测量必须在新尺子有任何读数之前定下")
    skills = set(json.load(io.open(t34.SKILLS, encoding="utf-8"))["skills"])
    texts = {}
    for line in io.open(t34.POOL, encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            texts[d["record_id"]] = norm_text(doc_text(d))
    n, hit = {}, {}
    for line in io.open(t34.CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        rid = r.get("record_id")
        if rid not in texts:
            continue
        for e in (r.get("annotation") or {}).get("skills") or []:
            raw = (e.get("name") or "").strip() if isinstance(e, dict) else ""
            if not raw:
                continue
            k = t34.normalize_ontology_name(raw)
            if k in skills:
                n[k] = n.get(k, 0) + 1
                hit[k] = hit.get(k, 0) + (norm_text(raw) in texts[rid])
    rates = {k: {"verbatim_rate": round(hit[k] / n[k], 4), "n_extractions": n[k]} for k in sorted(n)}
    o = {"rule": "A（DeepSeek 存档）在文档池全部岗位上抽出该技能的各次里，输出的技能名（NFKC、小写、去空白）出现在岗位原文里的比例",
         "pool_docs": len(texts), "skills": rates, "frozen_at": datetime.datetime.now().isoformat(timespec="seconds")}
    text = json.dumps(o, ensure_ascii=False, indent=1)
    io.open(ANCHOR, "w", encoding="utf-8", newline="\n").write(text)
    v = [x["verbatim_rate"] for x in rates.values()]
    print(f"已写出 {os.path.relpath(ANCHOR, W)}：{len(rates)} 个技能，照抄率中位数 {np.median(v):.2f}"
          f"（四分位 {np.quantile(v, .25):.2f}–{np.quantile(v, .75):.2f}），sha256 {hashlib.sha256(text.encode('utf-8')).hexdigest()}")
    return 0


def spearman(x, y) -> float:
    rx = np.argsort(np.argsort(x)).astype(float)
    ry = np.argsort(np.argsort(y)).astype(float)
    return float(np.corrcoef(rx, ry)[0, 1])


def perm_p(x, y, sign: int, rng) -> float:
    """单侧置换检验：sign = +1 检验正相关，-1 检验负相关。"""
    obs = sign * spearman(x, y)
    y = list(y)
    ge = 0
    for _ in range(PERMS):
        rng.shuffle(y)
        ge += sign * spearman(x, y) >= obs
    return (ge + 1) / (PERMS + 1)


def h9(A: list, B: list, rates: dict, rng) -> dict:
    xs, rho, rel, names = [], [], [], []
    for s, info in rates.items():
        a = np.array([s in d for d in A], float)
        b = np.array([s in d for d in B], float)
        if a.sum() < 10 or b.sum() < 10 or a.std() == 0 or b.std() == 0:
            continue
        names.append(s)
        xs.append(info["verbatim_rate"])
        rho.append(float(np.corrcoef(a, b)[0, 1]))
        rel.append(abs(b.mean() - a.mean()) / a.mean())
    o = {"n_docs": len(A), "skills": len(xs)}
    if len(xs) >= 5:
        o["spearman_verbatim_rho"] = round(spearman(xs, rho), 3)
        o["p_one_sided"] = round(perm_p(xs, rho, +1, rng), 4)
        o["holds"] = bool(o["p_one_sided"] < 0.05 and o["spearman_verbatim_rho"] > 0)
        o["secondary_spearman_verbatim_relative_shift"] = round(spearman(xs, rel), 3)
        o["secondary_p_one_sided"] = round(perm_p(xs, rel, -1, rng), 4)
    o["rows"] = sorted(({"skill": n_, "verbatim_rate": x, "rho": round(r, 3), "relative_shift": round(q, 3)}
                        for n_, x, r, q in zip(names, xs, rho, rel)), key=lambda r: r["verbatim_rate"])
    return o


def run(b_run: str, tag: str) -> int:
    if os.path.abspath(b_run) == os.path.abspath(t34.B_RUN):
        n = sum(1 for _ in io.open(b_run, encoding="utf-8"))
        if n < len(t34.pool_ids()):
            raise SystemExit(f"pool_r1 只有 {n} 条，还没跑完全池：按改动 3，4B 这一对在全池跑完后才分析")
    rates = json.load(io.open(ANCHOR, encoding="utf-8"))["skills"]
    ids = t34.pool_ids()
    b = t34.b_readings(b_run)
    ids = [i for i in ids if i in b]
    a = t34.archived_a(ids)
    ids = [i for i in ids if i in a]
    o = h9([a[i] for i in ids], [b[i] for i in ids], rates, random.Random(SEED))
    o["meta"] = {"b_run": os.path.relpath(b_run, W).replace("\\", "/"), "run_at": datetime.datetime.now().isoformat(timespec="seconds")}
    json.dump(o, io.open(os.path.join(paths.ARTIFACTS, f"{tag}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    L = [f"# T44 · H9：原文照抄率能否预测换尺子后哪些技能会变\n",
         f"> 由 `scripts/t44_anchoring.py` 生成，{o['meta']['run_at']}。按 `artifacts/t33_analysis_plan.md` 改动 8 执行，只分析这一次。"
         f"B = `{o['meta']['b_run']}`，A、B 都有读数的岗位 {o['n_docs']} 条，参与的技能 {o['skills']} 个。\n"]
    if "holds" in o:
        L.append(f"- **H9**：照抄率与两把尺子读数相关 ρ 的 Spearman = {o['spearman_verbatim_rho']}，单侧置换 p = {o['p_one_sided']}，"
                 f"{'成立' if o['holds'] else '不成立'}。")
        L.append(f"- 次要：照抄率与相对变化的 Spearman = {o['secondary_spearman_verbatim_relative_shift']}，单侧 p = {o['secondary_p_one_sided']}。\n")
    L.append("| 技能 | 照抄率（只用 A） | ρ | 相对变化 |\n|---|---:|---:|---:|")
    L += [f"| {r['skill']} | {r['verbatim_rate']:.2f} | {r['rho']:.2f} | {r['relative_shift']:.2f} |" for r in o["rows"]]
    io.open(os.path.join(paths.ARTIFACTS, f"{tag}.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print(f"已写出 artifacts/{tag}.{{md,json}}：H9 {o.get('holds')}")
    return 0


def self_test() -> int:
    rng = random.Random(3)
    assert abs(spearman([1, 2, 3, 4], [10, 20, 30, 40]) - 1) < 1e-9
    assert norm_text("Ｐython 编程") == "python编程"
    # 照抄率高的技能两把尺子一致，低的不一致：H9 应当成立；照抄率与一致性无关时不应成立
    skills = [f"s{i}" for i in range(20)]

    def synth(linked: bool):
        rates = {s: {"verbatim_rate": i / 19, "n_extractions": 100} for i, s in enumerate(skills)}
        A, B = [], []
        for _ in range(1500):
            truth = {s for s in skills if rng.random() < 0.15}
            A.append({s for s in truth if rng.random() < 0.9})
            keep = {s: (0.5 + 0.45 * rates[s]["verbatim_rate"]) if linked else 0.7 for s in skills}
            B.append({s for s in truth if rng.random() < keep[s]} | {s for s in skills if rng.random() < 0.02})
        return A, B, rates
    A, B, rates = synth(True)
    o = h9(A, B, rates, random.Random(1))
    assert o["holds"], o["spearman_verbatim_rho"]
    A, B, rates = synth(False)
    o = h9(A, B, rates, random.Random(1))
    assert not o["holds"], o["spearman_verbatim_rho"]
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--b-run", default=t34.B_RUN)
    ap.add_argument("--tag", default="t44_h9_4b")
    ap.add_argument("--final", action="store_true", help="确认这是分析计划规定的那一次分析")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.freeze:
        return freeze()
    if not a.final:
        raise SystemExit("每对尺子只分析一次（分析计划改动 3、5、8）：确认是那一次，再加 --final")
    return run(a.b_run, a.tag)


if __name__ == "__main__":
    raise SystemExit(main())

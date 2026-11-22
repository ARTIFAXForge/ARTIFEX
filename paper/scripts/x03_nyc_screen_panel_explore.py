# -*- coding: utf-8 -*-
# 用法（在 paper/ 下，要后端能导入）：python scripts/x03_nyc_screen_panel_explore.py
# 2026-11-22 写的探索性分析：只打印、不写文件、不是检验；用到的运行都已经按计划分析过。它找出的方向要另写计划、
# 在新的运行上预注册检验，不能拿这里的数当确认性结果。
"""探索性（只打印）：NYC Jobs 上 (a) 便宜的扰动能不能预先指出升级会动哪些技能；(b) 三个模型多数投票能不能缓冲换掉其中一个。
技能名按 t47.norm_en 规范化；类别按 t43.category_en；只用所有运行都成功的岗位；每条岗位只认前两次尝试里的成功（运行文件里已经是这样）。"""
import importlib.util
import io
import itertools
import json
import os
import sys

import numpy as np
from scipy.stats import spearmanr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402  同目录的 paths.py
W = paths.PAPER


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


t47 = _load("t47", "t47_english_pairs.py")
cat = t47.t43.category_en
RUNS = {"glm47": "nyc_glm47_r1", "glm53": "nyc_glm53_r1", "q25": "nyc_qwen25_7b_r1", "q3": "nyc_qwen3_8b_r1",
        "q3b": "nyc_qwen3_8b_r2", "awq": "nyc_qwen3_8b_awq_r1", "q35": "nyc_qwen35_9b_r1", "q35b": "nyc_qwen35_9b_r2",
        "q25def": "nyc_qwen25_7b_def_r1", "q3def": "nyc_qwen3_8b_def_r1"}
R = {k: t47.readings(v)[0] for k, v in RUNS.items()}
ids = sorted(set.intersection(*(set(r) for r in R.values())))
print(f"postings read by all {len(R)} runs: {len(ids)}")


def prev(run, skills):
    return np.array([sum(s in R[run][i] for i in ids) / len(ids) for s in skills])


# (a) 技能层：|Δ出现率| 在不同换法之间相关吗？技能取所有运行合计出现 >= 30 次的
freq = {}
for k in R:
    for i in ids:
        for s in R[k][i]:
            freq[s] = freq.get(s, 0) + 1
skills = sorted(s for s, n in freq.items() if n >= 30)
print(f"skills with >= 30 mentions across runs: {len(skills)}")
P = {k: prev(k, skills) for k in R}
SW = {"upgrade q25->q3": ("q25", "q3"), "quant q3->awq": ("q3", "awq"), "rerun q3": ("q3", "q3b"),
      "definition q3": ("q3", "q3def"), "upgrade q3->q35": ("q3", "q35"), "rerun q35": ("q35", "q35b"),
      "upgrade glm47->glm53": ("glm47", "glm53"), "upgrade q25->q3 (def)": ("q25def", "q3def")}
D = {n: np.abs(P[b] - P[a]) for n, (a, b) in SW.items()}
names = list(D)
print("Spearman of per-skill |dq| between switches:")
for x, y in itertools.combinations(names, 2):
    print(f"  {x:24s} vs {y:24s}: {spearmanr(D[x], D[y]).correlation:.2f}")

# (b) 类别层的多数投票：三个不同的模型投票，换掉其中一个，类别出现率动多少；对比单个模型换掉
cats = sorted({cat(s) for k in R for i in ids for s in R[k][i]})


def catset(run, i):
    return {cat(s) for s in R[run][i]}


C = {k: {i: catset(k, i) for i in ids} for k in R}


def vote(members):
    return {i: {c for c in cats if sum(c in C[m][i] for m in members) * 2 > len(members)} for i in ids}


def cprev(lab):
    return np.array([sum(c in lab[i] for i in ids) / len(ids) for c in cats])


print(f"\ncategories: {cats}")
base_models = ["glm47", "glm53", "q25", "q3", "q35"]
single, panel = [], []
for old, new in [("q25", "q3"), ("q3", "q35"), ("glm47", "glm53"), ("q25", "q35")]:
    d_single = np.mean(np.abs(cprev(C[new]) - cprev(C[old])))
    others = [m for m in base_models if m not in (old, new)]
    for keep in itertools.combinations(others, 2):
        a = vote([old, *keep]); b = vote([new, *keep])
        d_panel = np.mean(np.abs(cprev(b) - cprev(a)))
        single.append(d_single); panel.append(d_panel)
        print(f"  switch {old}->{new}: single model mean|dq| {100*d_single:.2f} pp; panel with {keep}: {100*d_panel:.2f} pp")
print(f"median ratio panel/single: {np.median(np.array(panel)/np.array(single)):.2f}")

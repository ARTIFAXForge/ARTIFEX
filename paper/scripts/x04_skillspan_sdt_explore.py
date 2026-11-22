# -*- coding: utf-8 -*-
# 用法（在 paper/ 下，要后端能导入）：python scripts/x04_skillspan_sdt_explore.py
# 2026-11-22 写的探索性分析：只打印、不写文件、不是检验；用到的运行都已经按计划分析过。它找出的方向要另写计划、
# 在新的运行上预注册检验，不能拿这里的数当确认性结果。
"""探索性（只打印）：SkillSpan 上类别层的信号检测论分解。金标准 = 专家片段（技能 ∪ 知识）落在的类别（t43.category_en），
预测 = 模型列出的技能落在的类别（L5）。每个类别一个二分类：这份岗位有没有这一类。"""
import importlib.util, os, sys
import numpy as np
from scipy.stats import norm
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402  同目录的 paths.py
W = paths.PAPER
spec = importlib.util.spec_from_file_location("t48", os.path.join(W, "scripts", "t48_english_e1.py"))
t48 = importlib.util.module_from_spec(spec); spec.loader.exec_module(t48)
runs = {"glm47": "ss_glm47_r1", "glm53": "ss_glm53_r1", "q25": "ss_qwen25_7b_r1", "q3": "ss_qwen3_8b_r1", "q35": "ss_qwen35_9b_r1",
        "q25def": "ss_qwen25_7b_def_r1", "q3def": "ss_qwen3_8b_def_r1"}
S, n_docs, seen = t48.load_sets(runs)
ids = [i for i in S["专家"] if all(i in S[m] for m in runs)]
print(f"postings read by all runs: {len(ids)}")
cats = sorted({c for src in S for i in ids for c in S[src][i]["L5"]})
gold = {i: S["专家"][i]["L5"] for i in ids}
def sdt(m, c):
    pos = [i for i in ids if c in gold[i]]; neg = [i for i in ids if c not in gold[i]]
    h = (sum(c in S[m][i]["L5"] for i in pos) + .5) / (len(pos) + 1); f = (sum(c in S[m][i]["L5"] for i in neg) + .5) / (len(neg) + 1)
    return dict(p=len(pos)/len(ids), H=h, F=f, d=norm.ppf(h)-norm.ppf(f), c=-(norm.ppf(h)+norm.ppf(f))/2, q=sum(c in S[m][i]["L5"] for i in ids)/len(ids))
qf = lambda p, d, c: p*norm.cdf(d/2-c) + (1-p)*norm.cdf(-d/2-c)
keep = [c for c in cats if 20 <= sum(c in gold[i] for i in ids) <= len(ids) - 20]
print(f"categories with 20..n-20 gold positives: {keep}")
for a, b, name in [("glm47", "glm53", "GLM-4.7 -> GLM-5.3"), ("q25", "q3", "Qwen2.5 -> Qwen3"), ("q3", "q35", "Qwen3 -> Qwen3.5 (expl.)"),
                   ("q3", "q3def", "Qwen3: + definition"), ("q25def", "q3def", "Qwen2.5 -> Qwen3 under definition")]:
    dq, dqc, dqd, same = [], [], [], 0
    for c in keep:
        A, B = sdt(a, c), sdt(b, c)
        dq.append(B["q"]-A["q"]); dqc.append(qf(A["p"], A["d"], B["c"])-qf(A["p"], A["d"], A["c"])); dqd.append(qf(A["p"], B["d"], A["c"])-qf(A["p"], A["d"], A["c"]))
        same += (B["H"]-A["H"] > 0) == (B["F"]-A["F"] > 0)
    dq, dqc, dqd = map(np.array, (dq, dqc, dqd)); ss = float((dq**2).sum())
    print(f"- {name}: mean|dq| {100*np.abs(dq).mean():.1f} pp; criterion-only reproduces {1-((dq-dqc)**2).sum()/ss:.2f}, sensitivity-only {1-((dq-dqd)**2).sum()/ss:.2f}; H,F same direction {same}/{len(keep)}")

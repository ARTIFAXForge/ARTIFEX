# -*- coding: utf-8 -*-
"""简历-岗位匹配算法基准运行器

流程：
1. 加载 data/ 下的简历样本与岗位描述
2. 对 12 种算法分别计算 简历x岗位 分数矩阵
3. 依据黄金映射（每个岗位的期望命中简历）计算排序指标：
   - Top1 命中率、MRR、nDCG@3、黄金简历平均排名
4. 输出 results/results.json 与终端摘要
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from algorithms import (
    BM25Matcher,
    CharNgramMatcher,
    ClassificationMatcher,
    ContentCFMatcher,
    EnsembleMatcher,
    JaccardMatcher,
    LSAMatcher,
    LevenshteinMatcher,
    SkillCoverageMatcher,
    SkillWeightedMatcher,
    SynonymCoverageMatcher,
    TfidfCosineMatcher,
    resume_texts_cache,
    build_skill_dict,
)

BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "data"
RESULTS = BASE / "results"
RESULTS.mkdir(exist_ok=True)

# ---------- 加载数据 ----------
idx = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
resume_files = idx["resumes"]
jds = idx["jds"]
gold = idx["gold"]
labels = idx["labels"]

resume_order = ["baseline"] + [k for k in resume_files if k != "baseline"]


def load_resume(k: str) -> str:
    """baseline 在 data/ 根目录，生成样本在 data/resumes/ 子目录"""
    cands = [DATA / resume_files[k], DATA / "resumes" / resume_files[k]]
    for c in cands:
        if c.exists():
            return c.read_text(encoding="utf-8")
    raise FileNotFoundError(f"简历文件缺失: {resume_files[k]}")


resume_texts = [load_resume(k) for k in resume_order]
resume_texts_cache[:] = resume_texts
jd_texts = [jd["description"] for jd in jds]
skill_dict = build_skill_dict(jds)
resume_labels = [idx["resume_labels"][k] for k in resume_order]  # A10 监督分类标签

n_resume, n_jd = len(resume_texts), len(jds)


def nDCG_at_k(score_vec: np.ndarray, gold_set: set[int], k: int = 3) -> float:
    order = np.argsort(-score_vec)[:k]
    rel = [1.0 if int(i) in gold_set else 0.0 for i in order]
    dcg = sum(r / np.log2(i + 2) for i, r in enumerate(rel) if r > 0)
    ideal = sum(1.0 / np.log2(i + 2) for i in range(min(len(gold_set), k)))
    return dcg / ideal if ideal else 0.0


def evaluate(mat: np.ndarray) -> dict:
    """mat: 简历数 x JD数 分数矩阵"""
    top1, mrr, ndcg, avg_rank, margins, margins_norm = [], [], [], [], [], []
    for j in range(n_jd):
        gold_set = {resume_order.index(r) for r in gold[jds[j]["id"]]}
        order = np.argsort(-mat[:, j])  # 分数降序的简历索引
        best_rank = min(order.tolist().index(g) for g in gold_set) + 1  # 最佳黄金简历排名(1-based)
        top1.append(1.0 if best_rank == 1 else 0.0)
        mrr.append(1.0 / best_rank)
        ndcg.append(nDCG_at_k(mat[:, j], gold_set, k=3))
        avg_rank.append(best_rank)
        # 区分度 margin：黄金简历最高分 - 非黄金简历最高分
        gold_best = max(mat[g, j] for g in gold_set)
        non_gold_best = max(mat[i, j] for i in range(n_resume) if i not in gold_set)
        margins.append(gold_best - non_gold_best)
        # 归一化 margin（按 JD 内 min-max，使跨算法可比）
        col = mat[:, j]
        lo, hi = col.min(), col.max()
        col_n = (col - lo) / (hi - lo) if hi > lo else np.zeros_like(col)
        gb = max(col_n[g] for g in gold_set)
        ngb = max(col_n[i] for i in range(n_resume) if i not in gold_set)
        margins_norm.append(gb - ngb)
    n_normal = 6  # JD01-JD06 常规集
    return {
        "top1": float(np.mean(top1)),
        "mrr": float(np.mean(mrr)),
        "ndcg@3": float(np.mean(ndcg)),
        "avg_gold_rank": float(np.mean(avg_rank)),
        "margin": float(np.mean(margins)),
        "margin_norm": float(np.mean(margins_norm)),
        "top1_normal": float(np.mean(top1[:n_normal])),
        "top1_paraphrase": float(np.mean(top1[n_normal:])),
        "margin_normal": float(np.mean(margins[:n_normal])),
        "per_jd_top1": top1,
        "per_jd_best_gold_rank": avg_rank,
        "per_jd_margin": margins,
    }


# ---------- 构造全部算法 ----------
def build_matchers():
    return [
        JaccardMatcher(skill_dict, jds),
        TfidfCosineMatcher(skill_dict, jds),
        BM25Matcher(skill_dict, jds),
        CharNgramMatcher(skill_dict, jds),
        SkillWeightedMatcher(skill_dict, jds),
        SkillCoverageMatcher(skill_dict, jds),
        ContentCFMatcher(skill_dict, jds),
        LSAMatcher(skill_dict, jds),
        LevenshteinMatcher(skill_dict, jds),
        ClassificationMatcher(skill_dict, jds, labels, resume_labels),
        SynonymCoverageMatcher(skill_dict, jds),
    ]


matchers = build_matchers()
# A12 集成：使用 A1(0.10)/A2(0.30)/A3(0.20)/A5(0.25)/A8(0.15)
base_for_ensemble = [
    JaccardMatcher(skill_dict, jds),
    TfidfCosineMatcher(skill_dict, jds),
    BM25Matcher(skill_dict, jds),
    SkillWeightedMatcher(skill_dict, jds),
    LSAMatcher(skill_dict, jds),
]
ensemble = EnsembleMatcher(skill_dict, jds, base_for_ensemble)
matchers.append(ensemble)

# ---------- 运行 ----------
all_results = {}
print(f"{'算法':<46}{'Top1':>6}{'MRR':>7}{'nDCG@3':>8}{'黄金均排':>8}{'margin*':>8}{'常规Top1':>8}{'释义Top1':>8}{'耗时s':>8}")
for m in matchers:
    t0 = time.time()
    mat = m.scores_matrix(resume_texts, jd_texts)
    elapsed = time.time() - t0
    ev = evaluate(mat)
    all_results[m.short] = {
        "name": m.name,
        "source": m.source,
        "source_url": m.source_url,
        "description": m.description,
        "metrics": ev,
        "runtime_sec": round(elapsed, 3),
        "score_matrix": mat.tolist(),
        "resume_order": resume_order,
        "jd_ids": [jd["id"] for jd in jds],
    }
    print(
        f"{m.short+' '+m.name:<46}{ev['top1']:>6.2f}{ev['mrr']:>7.3f}{ev['ndcg@3']:>8.3f}"
        f"{ev['avg_gold_rank']:>8.2f}{ev['margin_norm']:>8.3f}{ev['top1_normal']:>8.2f}"
        f"{ev['top1_paraphrase']:>8.2f}{elapsed:>8.3f}"
    )

# ---------- 保存 ----------
out = {
    "resume_order": resume_order,
    "jd_ids": [jd["id"] for jd in jds],
    "gold": gold,
    "algorithms": all_results,
}
(RESULTS / "results.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("\n结果已保存至:", RESULTS / "results.json")

# -*- coding: utf-8 -*-
"""简历-岗位匹配算法基准运行器 v2

新增：
- 信度评估（credibility assessment）
- 面试问题生成（interview question generation）
- 极限难例测试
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
from interview_questions import generate_questions, CredibilityReport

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
resume_labels = [idx["resume_labels"][k] for k in resume_order]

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
    per_jd_margin_details = []
    for j in range(n_jd):
        gold_set = {resume_order.index(r) for r in gold[jds[j]["id"]]}
        order = np.argsort(-mat[:, j])
        best_rank = min(order.tolist().index(g) for g in gold_set) + 1
        top1.append(1.0 if best_rank == 1 else 0.0)
        mrr.append(1.0 / best_rank)
        ndcg.append(nDCG_at_k(mat[:, j], gold_set, k=3))
        avg_rank.append(best_rank)
        gold_best = max(mat[g, j] for g in gold_set)
        non_gold_best = max(mat[i, j] for i in range(n_resume) if i not in gold_set)
        margins.append(gold_best - non_gold_best)
        col = mat[:, j]
        lo, hi = col.min(), col.max()
        col_n = (col - lo) / (hi - lo) if hi > lo else np.zeros_like(col)
        gb = max(col_n[g] for g in gold_set)
        ngb = max(col_n[i] for i in range(n_resume) if i not in gold_set)
        margins_norm.append(gb - ngb)
        per_jd_margin_details.append({
            "jd_id": jds[j]["id"],
            "gold_best": float(gold_best),
            "non_gold_best": float(non_gold_best),
            "margin_raw": float(gold_best - non_gold_best),
            "margin_norm": float(gb - ngb),
        })
    n_normal = min(8, n_jd)  # JD01-JD08 常规集（含释义变体）
    return {
        "top1": float(np.mean(top1)),
        "mrr": float(np.mean(mrr)),
        "ndcg@3": float(np.mean(ndcg)),
        "avg_gold_rank": float(np.mean(avg_rank)),
        "margin": float(np.mean(margins)),
        "margin_norm": float(np.mean(margins_norm)),
        "top1_normal": float(np.mean(top1[:n_normal])) if n_normal > 0 else 0.0,
        "top1_extreme": float(np.mean(top1[n_normal:])) if n_jd > n_normal else 0.0,
        "top1_paraphrase": float(np.mean(top1[6:8])) if n_jd >= 8 else 0.0,
        "margin_normal": float(np.mean(margins[:n_normal])) if n_normal > 0 else 0.0,
        "per_jd_top1": top1,
        "per_jd_best_gold_rank": avg_rank,
        "per_jd_margin": margins,
        "per_jd_margin_details": per_jd_margin_details,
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
# A12 集成
base_for_ensemble = [
    JaccardMatcher(skill_dict, jds),
    TfidfCosineMatcher(skill_dict, jds),
    BM25Matcher(skill_dict, jds),
    SkillWeightedMatcher(skill_dict, jds),
    LSAMatcher(skill_dict, jds),
]
ensemble = EnsembleMatcher(skill_dict, jds, base_for_ensemble)
matchers.append(ensemble)

# ---------- 运行匹配算法 ----------
all_results = {}
header = f"{'算法':<46}{'Top1':>6}{'MRR':>7}{'nDCG@3':>8}{'黄金均排':>8}{'margin*':>8}{'常规Top1':>8}{'极限Top1':>8}{'耗时s':>8}"
print(header)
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
        f"{ev['top1_extreme']:>8.2f}{elapsed:>8.3f}"
    )

# ---------- 信度评估 ----------
print("\n--- 简历信度评估 ---")
credibility_results = {}
ground_truth = idx.get("credibility_ground_truth", {})
for i, rk in enumerate(resume_order):
    report = generate_questions(resume_texts[i], rk)
    credibility_results[rk] = {
        "overall_score": round(report.overall_score, 3),
        "dimension_scores": report.dimension_scores,
        "n_claims": len(report.claims),
        "n_questions": len(report.questions),
        "n_red_flags": len(report.red_flags),
        "red_flags": report.red_flags,
        "questions": [
            {"question": q.question, "brief_answer": q.brief_answer, "priority": q.priority, "reason": q.reason}
            for q in report.questions
        ],
        "ground_truth": ground_truth.get(rk, None),
    }
    gt = ground_truth.get(rk, None)
    gt_str = f"(GT: {gt:.2f})" if gt is not None else ""
    flags = " ⚠️" * len(report.red_flags) if report.red_flags else ""
    print(f"  {rk:<35} 信度: {report.overall_score:.3f} {gt_str}{flags}")

# 计算信度评估准确率
if ground_truth:
    errors = []
    for rk, cr in credibility_results.items():
        if rk in ground_truth:
            errors.append(abs(cr["overall_score"] - ground_truth[rk]))
    mae = sum(errors) / len(errors) if errors else 0.0
    corr = np.corrcoef(
        [credibility_results[rk]["overall_score"] for rk in resume_order if rk in ground_truth],
        [ground_truth[rk] for rk in resume_order if rk in ground_truth],
    )[0, 1]
    print(f"\n  信度评估 MAE: {mae:.4f}, 与 ground truth 相关系数: {corr:.4f}")

# ---------- 为最佳算法生成面试问题（针对每个 JD 的黄金简历） ----------
print("\n--- 面试问题示例（最佳匹配算法 + 极限难例） ---")
best_algo_key = "A2"  # default, will be overwritten if needed
# Find the algorithm with the best extreme Top1 + margin
best_score = -1
for key in all_results:
    ev = all_results[key]["metrics"]
    score = ev.get("top1_extreme", 0) * 0.6 + ev.get("margin_norm", 0) * 0.4
    if score > best_score:
        best_score = score
        best_algo_key = key

interview_examples = {}
# 仅为极限难例中有 red flags 的简历生成示例
for rk in ["chenming_exaggerated_dev", "zhangli_vague_ds", "liuxia_sales_tech"]:
    if rk in credibility_results and credibility_results[rk]["n_red_flags"] > 0:
        cr = credibility_results[rk]
        interview_examples[rk] = {
            "credibility_score": cr["overall_score"],
            "red_flags": cr["red_flags"],
            "sample_questions": cr["questions"][:5],
        }
        print(f"  [{rk}] 信度: {cr['overall_score']:.2f}, 红牌: {cr['n_red_flags']}, 建议问题: {cr['n_questions']}")

# ---------- 保存 ----------
out = {
    "resume_order": resume_order,
    "jd_ids": [jd["id"] for jd in jds],
    "gold": gold,
    "algorithms": all_results,
    "credibility": credibility_results,
    "interview_examples": interview_examples,
    "best_algorithm": best_algo_key,
    "credibility_mae": mae if ground_truth else None,
    "credibility_correlation": float(corr) if ground_truth else None,
}
(RESULTS / "results.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("\n结果已保存至:", RESULTS / "results.json")
print(f"最佳算法: {best_algo_key} ({all_results[best_algo_key]['name']})")

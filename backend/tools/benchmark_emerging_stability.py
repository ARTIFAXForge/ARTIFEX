"""在真实库上做"稳定性 + 准确度"量化评测（bootstrap + 评审式 golden）。

目标：量化"准确度高且稳定"，两条线（规则线 / 规则线+LLM语义判定）都能给出可复现指标。

**稳定性（不需标注，测抗扰动）**
- 对 70 条真实 JD 做 N 轮 **bootstrap（有放回重采样等规模）**，每轮重跑规则线
  ``run_discovery``（仅规则清洗，LLM 不进循环以保持确定性与速度）；
- 每个基准候选统计 **包含率**：在 N 轮中有多少轮出现"覆盖其大部分成员的候选"，
  衡量该主题对语料抽样波动的稳健程度（越低越像偶发/误报）；
- 记录幸存候选的新颖度**均值与标准差**（评分波动）；
- 整体划分稳定性：每轮候选成员集与基准成员集的 **Jaccard**（复用 evaluate.stability）均值。

**准确度（需参考标注）**
- 以 ``outputs/emerging-real-jd/golden.json`` 的评审式标注为参考，按 job 成员名匹配 job_id；
- 计算规则线候选与"规则线+LLM语义过滤后"候选的 **精确率 / 召回(覆盖) / F1**。

**只读、零副作用**：仅 SELECT + 确定性计算，不写库。输出 JSON + Markdown。

运行（backend/ 下，.env 已配置远程库；可选 ``--profile`` 供 LLM 语义判定）::

    uv run python tools/benchmark_emerging_stability.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
from datetime import datetime
from pathlib import Path
from statistics import mean, pstdev
from typing import Any

os.environ.setdefault("ARTIFEX_AUTH_MODE", "dev_auto_login")
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"

from artifex.core.settings import Settings  # noqa: E402
from artifex.discovery.evaluate import coverage, member_precision, stability  # noqa: E402
from artifex.discovery.llm_refine import (  # noqa: E402
    LLMEmergingRoleRefiner,
    apply_candidate_reviews,
)
from artifex.discovery.pipeline import run_discovery  # noqa: E402
from artifex.discovery.schema import EmergingRoleCandidateResult  # noqa: E402
from artifex.discovery.skills_clean import clean_listings  # noqa: E402
from artifex.llm import create_llm_runtime  # noqa: E402

# `tools/` 不是可导入包，按文件路径加载规则线评测脚本以复用 fetch_listings。
import importlib.util  # noqa: E402

_REAL_JD_BENCH = Path(__file__).resolve().parent / "benchmark_emerging_real_jd.py"
_spec = importlib.util.spec_from_file_location("_benchmark_real_jd", _REAL_JD_BENCH)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)  # type: ignore[union-attr]
fetch_listings = _module.fetch_listings

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
DEFAULT_OUTPUT = REPOSITORY_ROOT / "outputs" / "emerging-real-jd"
GOLDEN_FILE = DEFAULT_OUTPUT / "golden.json"

DEFAULT_DRAWS = 30
DEFAULT_SEED = 7
# 覆盖某候选大部分成员即视为该轮"幸存"
SURVIVAL_RATIO = 0.6


def _load_golden() -> dict[str, bool]:
    data = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    return {name: bool(item["emerging"]) for name, item in data["labels"].items()}


def _golden_by_job(
    listings,
    golden_by_name: dict[str, bool],
) -> dict[str, bool]:
    """按岗位名把评审标注解析到 job_id；同名取该领域普通规则无法细分的取首个。"""
    result: dict[str, bool] = {}
    for listing in listings:
        if listing.name in golden_by_name:
            result[listing.job_id] = golden_by_name[listing.name]
    return result


def _candidate_job_ids(candidate: EmergingRoleCandidateResult) -> set[str]:
    return {member.job_id for member in candidate.members}


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# 新兴岗位发现 · 真实 JD 稳定性/准确度评测")
    lines.append("")
    lines.append(f"> 数据源：{report['listed_count']} 条真实 JD；bootstrap {report['draws']} 轮；"
                 f"生成 `{report['generated_at']}`")
    lines.append(f"> golden 参考：`outputs/emerging-real-jd/golden.json`（评审式标注，"
                 f"新兴 {report['accuracy']['gold_emerging']} 条）")
    lines.append("")
    lines.append("## 一、准确度（参考 golden）")
    lines.append("")
    lines.append("| 管线 | 精确率 | 召回 | F1 |")
    lines.append("| --- | --- | --- | --- |")
    a = report["accuracy"]
    lines.append(f"| 规则线（全候选） | {a['rule_precision']:.3f} | {a['rule_recall']:.3f} | {a['rule_f1']:.3f} |")
    lines.append(f"| 规则线 + LLM语义过滤 | {a['llm_precision']:.3f} | {a['llm_recall']:.3f} | {a['llm_f1']:.3f} |")
    lines.append("")
    lines.append("## 二、稳定性（bootstrap 重采样）")
    lines.append("")
    lines.append(f"- 整体划分稳定性（基准 vs 每轮成员集合 Jaccard 均值）："
                 f"**{report['stability']['overall_jaccard']:.3f}**")
    lines.append("")
    lines.append("### 各基准候选的 bootstrap 稳健度")
    lines.append("")
    lines.append("| 候选 | 新颖度 | 内聚度 | 成员数 | 包含率 | 幸存新颖度均值 | 幸存新颖度 std | 评级 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for c in report["stability"]["candidates"]:
        rate = c["inclusion_rate"]
        rating = ("稳健" if rate >= 0.9 else "中等" if rate >= 0.5 else "脆弱")
        lines.append(
            f"| {c['name']} | {c['novelty']:.2f} | {c['coherence']:.2f} | {c['member_count']} | "
            f"{rate:.2f} | {c['survived_novelty_mean']:.3f} | {c['survived_novelty_std']:.3f} | {rating} |"
        )
    lines.append("")
    if report["stability"]["note"]:
        lines.append(f"> {report['stability']['note']}")
        lines.append("")
    return "\n".join(lines)


def _f1(p: float, r: float) -> float:
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


async def _run(settings: Settings, out_dir: Path, seed: int, draws: int, profile: str) -> int:
    listings = fetch_listings(settings)
    print(f"读取到已发布真实 JD：{len(listings)} 条")

    cleaned = clean_listings(listings)
    base_result = run_discovery(cleaned, clean_soft_skills=False)
    base_candidates = base_result.candidates

    # ---------- 稳定性：bootstrap 重采样重跑规则线 ----------
    rng = random.Random(seed)
    # 候选成员 -> 每轮是否幸存
    base_member_sets = [_candidate_job_ids(c) for c in base_candidates]
    survived_flags = [0] * len(base_candidates)
    survived_novelties: list[list[float]] = [[] for _ in base_candidates]
    jaccards: list[float] = []
    for draw_index in range(draws):
        draw = tuple(rng.choice(listings) for _ in listings)
        draw_cleaned = clean_listings(draw)
        draw_result = run_discovery(draw_cleaned, clean_soft_skills=False)
        jaccards.append(stability(base_candidates, draw_result.candidates))
        for idx, target in enumerate(base_member_sets):
            # 找到覆盖 target 的 draw 候选（用名字近似判别）
            best_overlap = 0.0
            best_cand = None
            for cand in draw_result.candidates:
                members = _candidate_job_ids(cand)
                overlap = len(target & members) / max(len(target), 1)
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_cand = cand
            if best_overlap >= SURVIVAL_RATIO and best_cand is not None:
                survived_flags[idx] += 1
                survived_novelties[idx].append(best_cand.novelty)

    stability_items = []
    for idx, candidate in enumerate(base_candidates):
        rate = survived_flags[idx] / draws
        vals = survived_novelties[idx]
        stability_items.append({
            "name": candidate.name,
            "novelty": candidate.novelty,
            "coherence": candidate.coherence,
            "member_count": len(candidate.members),
            "inclusion_rate": round(rate, 3),
            "survived_novelty_mean": round(mean(vals), 3) if vals else 0.0,
            "survived_novelty_std": round(pstdev(vals), 3) if len(vals) > 1 else 0.0,
        })

    # ---------- LLM 语义过滤（规则线 + LLM 判定） ----------
    scenario = "evolution_context" if profile == "default" else profile
    runtime = create_llm_runtime(settings, scenario=scenario)
    try:
        refiner = LLMEmergingRoleRefiner(runtime, settings, profile=scenario)
        reviews = await refiner.review_candidates(base_candidates)
        final = apply_candidate_reviews(base_candidates, reviews)
    finally:
        await runtime.close()

    # ---------- 准确度：对照 golden ----------
    golden = _golden_by_job(listings, _load_golden())
    gold_emerging = sum(1 for v in golden.values() if v)
    if gold_emerging == 0:
        raise SystemExit("golden 中没有新兴标注，无法计算准确度")
    rr_p = member_precision(base_candidates, golden)
    rr_r = coverage(base_candidates, golden)
    llm_p = member_precision(final, golden)
    llm_r = coverage(final, golden)

    report: dict[str, Any] = {
        "listed_count": len(listings),
        "draws": draws,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "accuracy": {
            "gold_emerging": gold_emerging,
            "rule_precision": round(rr_p, 3),
            "rule_recall": round(rr_r, 3),
            "rule_f1": round(_f1(rr_p, rr_r), 3),
            "llm_precision": round(llm_p, 3),
            "llm_recall": round(llm_r, 3),
            "llm_f1": round(_f1(llm_p, llm_r), 3),
        },
        "stability": {
            "overall_jaccard": round(mean(jaccards), 3),
            "candidates": stability_items,
            "note": (
                "包含率 = 该候选在 bootstrap 各轮中'覆盖其≥60%成员'的候选出现的轮次占比；"
                "≥0.9为稳健、0.5~0.9为中等、<0.5为脆弱（抗扰动差，疑似偶发/误报）。"
            ),
        },
    }
    report["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "stability_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "stability_report.md").write_text(render_markdown(report), encoding="utf-8")

    print(f"\n准确度：规则线 P={rr_p:.3f}/R={rr_r:.3f}/F1={_f1(rr_p, rr_r):.3f}； "
          f"LLM过滤后 P={llm_p:.3f}/R={llm_r:.3f}/F1={_f1(llm_p, llm_r):.3f}")
    print(f"整体划分稳定性 Jaccard={mean(jaccards):.3f}（{draws} 轮 bootstrap）")
    print("各基准候选包含率：")
    for item in stability_items:
        rating = ("稳健" if item["inclusion_rate"] >= 0.9 else "中等" if item["inclusion_rate"] >= 0.5 else "脆弱")
        print(f"  - {item['inclusion_rate']:.2f} [{rating}] {item['name']} "
              f"(nov 均值{item['survived_novelty_mean']:.3f}±{item['survived_novelty_std']:.3f})")
    print(f"\n报告已写入：{out_dir / 'stability_report.json'} 与 {out_dir / 'stability_report.md'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="真实 JD 新兴岗位发现稳定性/准确度量化评测")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS, help="bootstrap 轮数")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--profile",
        default="default",
        help="LLM 场景（默认使用 evolution_context；保留 default 别名）",
    )
    args = parser.parse_args()
    settings = Settings()
    return asyncio.run(_run(settings, args.output_dir, args.seed, args.draws, args.profile))


if __name__ == "__main__":
    raise SystemExit(main())

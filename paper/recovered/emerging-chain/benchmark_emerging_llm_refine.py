"""在真实生产库上对"新兴岗位发现"做 LLM 辅助线的只读效果评测。

在 ``benchmark_emerging_real_jd.py``（规则线）基础上增加 LLM 辅助：

1. **规则线**：``run_discovery`` 默认清洗产出候选（基线）。
2. **软技能增量识别**：把规则黑名单之外的"多岗位 required 高频"技能词交给 LLM 判定，
   回写增量黑名单后追加清洗并重跑规则管线，得到候选 - 量化 LLM 清洗的增益。
3. **候选语义判定与精修**：对候选让 LLM 判定 emerging / common_role / heterogeneous_noise，
   剔除常规/异质误报，并对 emerging 给出拟命名与摘要。

**只读、零副作用**：仅 SELECT + 调用 LLM，不写入 emerging_role_* 四表。
输出 JSON + Markdown 对比报告。

运行（backend/ 下，``.env`` 已配置远程库 + LLM）::

    uv run python tools/benchmark_emerging_llm_refine.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("ARTIFEX_AUTH_MODE", "dev_auto_login")
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"

from artifex.core.settings import Settings  # noqa: E402
from artifex.discovery.llm_refine import (  # noqa: E402
    LLMEmergingRoleRefiner,
    apply_candidate_reviews,
)
from artifex.discovery.pipeline import run_discovery  # noqa: E402
from artifex.discovery.skills_clean import clean_listings  # noqa: E402
from artifex.llm import create_llm_runtime  # noqa: E402
from artifex.discovery.schema import EmergingRoleCandidateResult  # noqa: E402

# `tools/` 不是可导入包，按文件路径加载规则线评测脚本以复用 fetch_listings。
import importlib.util  # noqa: E402

_REAL_JD_BENCH = Path(__file__).resolve().parent / "benchmark_emerging_real_jd.py"
_spec = importlib.util.spec_from_file_location("_benchmark_real_jd", _REAL_JD_BENCH)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)  # type: ignore[union-attr]
fetch_listings = _module.fetch_listings

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_ROOT.parent
DEFAULT_OUTPUT = REPOSITORY_ROOT / "outputs" / "emerging-real-jd-llm"


def _run_rule_line(listings, extra_soft_skills=frozenset()) -> dict[str, Any]:
    cleaned = clean_listings(listings, extra_soft_skills=extra_soft_skills)
    result = run_discovery(cleaned, clean_soft_skills=False)
    return {
        "cleaned": cleaned,
        "result": result,
    }


def _candidate_view(candidate: EmergingRoleCandidateResult, review: dict | None) -> dict[str, Any]:
    view = {
        "name": candidate.name,
        "field_hint": candidate.field_hint,
        "novelty": candidate.novelty,
        "coherence": candidate.coherence,
        "member_count": len(candidate.members),
        "members": [m.name for m in candidate.members],
        "skills": [
            {"name": s.name, "type": s.requirement_type} for s in candidate.skills
        ],
    }
    if review is not None:
        review_dump = {
            "judgement": review.judgement,
            "refined_name": review.refined_name,
            "refined_summary": review.refined_summary,
            "reasons": review.reasons,
        }
        if review.judgement == "emerging":
            view["filtered_name"] = review.refined_name or candidate.name
        view["review"] = review_dump
        view["reviewed_out"] = review.judgement in {"common_role", "heterogeneous_noise"}
    return view


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# 新兴岗位发现 · 真实 JD 评测（规则线 + LLM 辅助线）")
    lines.append("")
    lines.append(f"> 数据源：真实生产库已发布 JD（只读评测，无写入）；生成 `{report['generated_at']}`")
    lines.append(f"> 规则线分析版本 `{report['rule_analysis_version']}`；LLM 精修 `{report['llm_refine_version']}`")
    lines.append("")
    lines.append("## 一、输入概览")
    lines.append("")
    lines.append(f"- 已发布/已批准岗位：**{report['listed_count']}** 条")
    lines.append(f"- 规则软技能清洗面：required 软词 **{report['soft_pollution']['required_soft_terms']}**")
    lines.append(f"- LLM 增量识别软词：**{len(report['extra_soft_skills'])}** 个")
    if report["extra_soft_skills"]:
        lines.append(f"  - 增量软词：{'、'.join(report['extra_soft_skills'])}")
    lines.append("")
    lines.append("## 二、候选规模对比")
    lines.append("")
    lines.append("| 阶段 | 候选数 | 说明 |")
    lines.append("| --- | --- | --- |")
    lines.append(f"| 规则线（默认清洗） | {report['rule']['candidate_count']} | 纯规则基线 |")
    lines.append(f"| 规则线 + LLM软词增量清洗 | {report['llm_cleaned']['candidate_count']} | 规则线追加 LLM 识别的软词 |")
    lines.append(f"| LLM 语义判定后（保留 emerging） | {report['final']['candidate_count']} | 剔除常规/异质误报 + 拟命名 |")
    lines.append("")
    lines.append("## 三、LLM 判定的候选明细")
    lines.append("")
    for item in report["candidates"]:
        flag = "✅ 判定新兴" if item.get("review", {}).get("judgement") == "emerging" else "❌ 建议剔除"
        lines.append(f"### {item['filtered_name'] if 'filtered_name' in item else item['name']} {flag}")
        lines.append("")
        lines.append(f"- 领域：{item['field_hint']}；新颖度：{item['novelty']:.2f}；内聚度：{item['coherence']:.2f}；成员数：{item['member_count']}")
        skills = "、".join(f"{s['name']}({s['type']})" for s in item["skills"]) or "（无必需技能画像）"
        lines.append(f"- 核心技能：{skills}")
        lines.append(f"- 成员岗位：{'、'.join(item['members'])}")
        if item["review"]:
            lines.append(f"- LLM 判定：`{item['review']['judgement']}`；理由：{item['review']['reasons']}")
            if item["review"]["refined_name"]:
                lines.append(f"- 拟命名：{item['review']['refined_name']}")
            if item["review"]["refined_summary"]:
                lines.append(f"- 拟摘要：{item['review']['refined_summary']}")
        lines.append("")
    return "\n".join(lines)


async def _run(settings: Settings, out_dir: Path, profile: str = "default") -> int:
    print(f"目标数据库：{settings.postgres_host}/{settings.postgres_db} (env={settings.environment})")
    listings = fetch_listings(settings)
    print(f"读取到已发布真实 JD：{len(listings)} 条")

    # 1) 规则线
    rule = _run_rule_line(listings)
    rule_result = rule["result"]

    # 2) LLM 软词增量识别 + 追加清洗
    scenario = "evolution_context" if profile == "default" else profile
    runtime = create_llm_runtime(settings, scenario=scenario)
    try:
        refiner = LLMEmergingRoleRefiner(runtime, settings, profile=scenario)
        extra_soft = await refiner.identify_extra_soft_skills(listings)
        print(f"LLM 增量识别软词（{len(extra_soft)}）：{'、'.join(sorted(extra_soft))}")
        llm_cleaned = _run_rule_line(listings, extra_soft_skills=extra_soft)
        llm_cleaned_result = llm_cleaned["result"]

        # 3) 候选语义判定与精修
        reviews = await refiner.review_candidates(llm_cleaned_result.candidates)
        final = apply_candidate_reviews(llm_cleaned_result.candidates, reviews)
    finally:
        await runtime.close()

    def _soft_pollution(listings_all):
        return {
            "required_soft_terms": sum(
                1
                for listing in listings_all
                for s in listing.skills
                if s.requirement_type == "required"
            ),
            "listed_count": len(listings_all),
        }

    report: dict[str, Any] = {
        "rule_analysis_version": rule_result.analysis_version,
        "llm_refine_version": refiner.refine_version,
        "listed_count": len(listings),
        "soft_pollution": _soft_pollution(listings),
        "extra_soft_skills": sorted(extra_soft),
        "rule": {
            "candidate_count": rule_result.candidate_count,
        },
        "llm_cleaned": {
            "candidate_count": llm_cleaned_result.candidate_count,
        },
        "final": {
            "candidate_count": len(final),
        },
        "candidates": [
            _candidate_view(candidate, reviews.get(candidate.name))
            for candidate in llm_cleaned_result.candidates
        ],
    }
    report["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")

    print(f"\n规则线候选：{rule_result.candidate_count}；LLM软词清洗后：{llm_cleaned_result.candidate_count}；"
          f"LLM判定后保留：{len(final)}")
    for candidate in llm_cleaned_result.candidates:
        review = reviews.get(candidate.name)
        judgement = review.judgement if review else "no_review"
        filtered_name = review.refined_name if review and review.refined_name else candidate.name
        print(f"  - [{judgement}] {filtered_name} "
              f"(新颖{candidate.novelty:.2f}/内聚{candidate.coherence:.2f}/{len(candidate.members)}人)")
    print(f"\n报告已写入：{out_dir / 'report.json'} 与 {out_dir / 'report.md'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="真实 JD 新兴岗位发现 LLM 辅助线只读评测")
    parser.add_argument(
        "--output-dir", type=Path, default=DEFAULT_OUTPUT,
        help="报告输出目录（默认 <repo>/outputs/emerging-real-jd-llm）",
    )
    parser.add_argument(
        "--profile",
        default="default",
        help="LLM 场景（默认使用 evolution_context；保留 default 别名）",
    )
    args = parser.parse_args()
    settings = Settings()
    out_dir = args.output_dir
    return asyncio.run(_run(settings, out_dir, profile=args.profile))


if __name__ == "__main__":
    raise SystemExit(main())

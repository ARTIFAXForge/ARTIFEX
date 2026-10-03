"""新兴岗位发现·可复现评测运行器（评测契约的执行层）。

把一个或多个一次性评测脚本收敛为**单一、可复现、可加 CI 门槛**的运行器：

- 固定种子 + 语料指纹：相同输入产出可对比的报告；
- 规则线准确度（对照版本化 golden）+ bootstrap 划分稳定性 +（可选）LLM 线；
- 输出 JSON/MD 报告，并支持 ``--check``：任一指标低于评测契约门限即非零退出，
  用于在优化/合入前拦截"准确度或稳定性回归"。

**只读、零副作用**：仅 SELECT + 确定性计算，不写库、不改 golden。
运行（backend/ 下，.env 已配置远程库）::

    uv run python tools/benchmark_emerging_contract.py            # 规则线 + 稳定性
    uv run python tools/benchmark_emerging_contract.py --with-llm # 追加 LLM 语义线
    uv run python tools/benchmark_emerging_contract.py --web      # 追加 web 外部证据（复用 WebSearchService）
    uv run python tools/benchmark_emerging_contract.py --check    # 门槛不达即退出码 1
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import hashlib
import importlib.util
import json
import os
import random
from datetime import datetime
from pathlib import Path
from statistics import mean
from urllib.parse import urlsplit

os.environ.setdefault("ARTIFEX_AUTH_MODE", "dev_auto_login")
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"

from artifex.core.settings import Settings  # noqa: E402
from artifex.discovery.evaluate import coverage, member_precision, stability  # noqa: E402
from artifex.discovery.pipeline import run_discovery  # noqa: E402
from artifex.discovery.schema import EmergingRoleCandidateResult  # noqa: E402
from artifex.discovery.skills_clean import clean_listings  # noqa: E402
from artifex.evaluation.emerging_contract import (  # noqa: E402
    EVAL_CONTRACT_VERSION,
    EmergingMetricReport,
    GoldenLabelSet,
    ReviewRow,
    WebEvidenceReport,
    WebEvidenceUnavailable,
    WebHit,
    build_review_rows,
    check_gate,
    collect_web_evidence,
    parse_golden,
    render_markdown,
    render_review_datasheet,
    render_web_evidence,
)
from artifex.llm import create_llm_runtime  # noqa: E402
from artifex.websearch.service import build_web_search_service  # noqa: E402

# `tools/` 不是可导入包，按文件路径加载现有脚本以复用 fetch_listings。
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


def _f1(p: float, r: float) -> float:
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def corpus_fingerprint(listings) -> str:
    """对整个输入语料做确定性哈希，跨运行比对"是否同一批输入"。"""
    parts = []
    for item in sorted(listings, key=lambda x: x.job_id):
        skills = "|".join(
            f"{s.skill_id}:{s.requirement_type}:{round(s.weight, 3)}"
            for s in sorted(item.skills, key=lambda s: s.skill_id)
        )
        parts.append(f"{item.job_id}\u2063{item.name}\u2063{item.field}\u2063{skills}")
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:16]


def _golden_by_job(listings, golden: GoldenLabelSet) -> dict[str, bool]:
    """按岗位名把评审标注解析到 job_id；同名取首个。"""
    result: dict[str, bool] = {}
    for listing in listings:
        if listing.name in golden.labels:
            result[listing.job_id] = golden.labels[listing.name]
    return result


def _candidate_job_ids(candidate: EmergingRoleCandidateResult) -> set[str]:
    return {member.job_id for member in candidate.members}


async def _run_rule_metrics(
    listings,
    golden: GoldenLabelSet,
    seed: int,
    draws: int,
) -> tuple[EmergingMetricReport, int]:
    cleaned = clean_listings(listings)
    base_result = run_discovery(cleaned, clean_soft_skills=False)
    base_candidates = base_result.candidates

    rng = random.Random(seed)
    jaccards: list[float] = []
    for _ in range(draws):
        draw = tuple(rng.choice(listings) for _ in listings)
        draw_cleaned = clean_listings(draw)
        draw_result = run_discovery(draw_cleaned, clean_soft_skills=False)
        jaccards.append(stability(base_candidates, draw_result.candidates))
    stability_jaccard = mean(jaccards) if jaccards else 0.0

    golden_by_job = _golden_by_job(listings, golden)
    rr_p = member_precision(base_candidates, golden_by_job)
    rr_r = coverage(base_candidates, golden_by_job)
    return (
        EmergingMetricReport(
            rule_precision=round(rr_p, 4),
            rule_recall=round(rr_r, 4),
            rule_f1=round(_f1(rr_p, rr_r), 4),
            stability_jaccard=round(stability_jaccard, 4),
            listed_count=len(listings),
            candidate_count=len(base_candidates),
        ),
        len(base_candidates),
    )


async def _run_llm_metrics(settings, base_candidates: list[EmergingRoleCandidateResult], golden: GoldenLabelSet, listings, profile: str) -> tuple[float | None, float | None, float | None]:
    from artifex.discovery.llm_refine import LLMEmergingRoleRefiner, apply_candidate_reviews

    scenario = "evolution_context" if profile == "default" else profile
    runtime = create_llm_runtime(settings, scenario=scenario)
    try:
        refiner = LLMEmergingRoleRefiner(runtime, settings, profile=scenario)
        reviews = await refiner.review_candidates(tuple(base_candidates))
        final = apply_candidate_reviews(tuple(base_candidates), reviews)
    finally:
        await runtime.close()
    golden_by_job = _golden_by_job(listings, golden)
    llm_p = member_precision(final, golden_by_job) if final else 0.0
    llm_r = coverage(final, golden_by_job) if final else 0.0
    return round(llm_p, 4), round(llm_r, 4), _f1(llm_p, llm_r)


async def _run_web_evidence(
    settings: Settings,
    candidates: tuple[EmergingRoleCandidateResult, ...],
    provider_label: str,
    *,
    max_candidates: int = 5,
    max_results: int = 5,
    query_suffix: str = "",
) -> WebEvidenceReport:
    """用组员的 WebSearchService 对候选逐个检索外部证据（可选、非门槛）。

    复用 :func:`artifex.websearch.service.build_web_search_service` 构造共享服务；
    离线 provider（默认）或网络异常时由 ``collect_web_evidence`` 中性化（available=False），
    不改变任何门槛指标。``provider_label`` 用于报告标注实际使用的 provider。
    """
    service = build_web_search_service(settings)
    try:
        async def seek(query: str, max_results: int) -> tuple[WebHit, ...]:
            resp = await service.search(query, max_results=max_results)
            offline = resp.provider == "offline" or (resp.notice and not resp.results)
            if offline:
                raise WebEvidenceUnavailable(resp.notice or "offline provider")
            return tuple(
                WebHit(
                    rank=hit.rank,
                    title=hit.title,
                    url=hit.url,
                    domain=urlsplit(hit.url).hostname or "",
                )
                for hit in resp.results
            )

        return await collect_web_evidence(
            tuple(candidate.name for candidate in candidates),
            seek,
            provider=provider_label,
            max_candidates=max_candidates,
            max_results=max_results,
            query_suffix=query_suffix,
        )
    finally:
        await service.close()


def _web_evidence_to_dict(evidence: WebEvidenceReport | None) -> dict[str, object] | None:
    if evidence is None:
        return None
    return {
        "provider": evidence.provider,
        "available": evidence.available,
        "candidates_evaluated": evidence.candidates_evaluated,
        "total_hits": evidence.total_hits,
        "note": evidence.note,
        "by_candidate": [
            {
                "candidate_index": item.candidate_index,
                "candidate_name": item.candidate_name,
                "query": item.query,
                "hits": [
                    {
                        "rank": hit.rank,
                        "title": hit.title,
                        "url": hit.url,
                        "domain": hit.domain,
                    }
                    for hit in item.hits
                ],
            }
            for item in evidence.by_candidate
        ],
    }


def _write_review_batch(listings, out_dir: Path, corpus_fp: str) -> tuple[ReviewRow, ...]:
    """用当前算法在真实数据上生成候选，输出「人工评判数据单」供人抽检。

    这是独立于 golden 指标的**真实可用性抽检**：把算法产出（名称/成员/核心技能）
    交给人工逐条打"可用/不可用+理由"，对抗"对着测试集调参"的指标过拟合。
    """
    cleaned = clean_listings(listings)
    result = run_discovery(cleaned, clean_soft_skills=False)
    projections = [
        {
            "name": cand.name,
            "field_hint": cand.field_hint,
            "novelty": cand.novelty,
            "coherence": cand.coherence,
            "member_count": len(cand.members),
            "member_names": [member.name for member in cand.members],
            "core_skills": [
                skill.name for skill in cand.skills if skill.requirement_type == "required"
            ],
        }
        for cand in result.candidates
    ]
    rows = build_review_rows(projections)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"review_batch_{corpus_fp}.json").write_text(
        json.dumps([asdict(row) for row in rows], ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (out_dir / f"review_batch_{corpus_fp}.md").write_text(
        render_review_datasheet(
            rows,
            contract_version=EVAL_CONTRACT_VERSION,
            corpus_fingerprint=corpus_fp,
            note="由当前规则线在真实 JD 语料上生成，供人工评判是否可作为真实新兴岗位发布。",
        ),
        encoding="utf-8",
    )
    return rows


async def _run(
    settings: Settings,
    out_dir: Path,
    seed: int,
    draws: int,
    profile: str,
    with_llm: bool,
    check: bool,
    web: bool = False,
    web_provider: str | None = None,
    web_max_candidates: int = 5,
    web_max_results: int = 5,
    review_batch: bool = False,
) -> int:
    listings = fetch_listings(settings)
    golden = parse_golden(json.loads(GOLDEN_FILE.read_text(encoding="utf-8")))
    print(f"输入：{len(listings)} 条真实 JD；golden 版本={golden.golden_version or '（未标注）'} "
          f"指纹={golden.fingerprint}")
    if golden.true_count == 0:
        raise SystemExit("golden 中没有新兴标注，无法计算准确度")
    corpus_fp = corpus_fingerprint(listings)

    if review_batch:
        rows = _write_review_batch(listings, out_dir, corpus_fp)
        print(f"\n已生成人工评判数据单：{len(rows)} 条候选 "
              f"-> {out_dir / f'review_batch_{corpus_fp}.md'}（供人工填 可用/理由）")

    metrics, candidate_count = await _run_rule_metrics(listings, golden, seed, draws)
    if with_llm:
        # 重跑规则线以取基准候选（避免与 bootstrap 循环耦合），再跑 LLM 判定
        cleaned = clean_listings(listings)
        base_result = run_discovery(cleaned, clean_soft_skills=False)
        llm_p, llm_r, llm_f1 = await _run_llm_metrics(
            settings, list(base_result.candidates), golden, listings, profile
        )
        metrics = EmergingMetricReport(
            rule_precision=metrics.rule_precision,
            rule_recall=metrics.rule_recall,
            rule_f1=metrics.rule_f1,
            stability_jaccard=metrics.stability_jaccard,
            llm_precision=llm_p,
            llm_recall=llm_r,
            llm_f1=round(llm_f1, 4),
            listed_count=len(listings),
            candidate_count=candidate_count,
        )

    web_evidence: WebEvidenceReport | None = None
    if web:
        cleaned = clean_listings(listings)
        base_result = run_discovery(cleaned, clean_soft_skills=False)
        provider_label = web_provider or settings.agent_websearch_provider
        web_evidence = await _run_web_evidence(
            settings,
            tuple(base_result.candidates),
            provider_label,
            max_candidates=web_max_candidates,
            max_results=web_max_results,
        )
        print(f"\nWeb 证据：provider={provider_label} available={web_evidence.available} "
              f"评估候选={web_evidence.candidates_evaluated} 命中={web_evidence.total_hits}")

    outcome = check_gate(metrics)

    report = {
        "contract_version": EVAL_CONTRACT_VERSION,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "corpus_fingerprint": corpus_fp,
        "golden": {
            "version": golden.golden_version,
            "fingerprint": golden.fingerprint,
            "true_count": golden.true_count,
        },
        "params": {
            "seed": seed,
            "draws": draws,
            "with_llm": with_llm,
            "with_web": web,
        },
        "metrics": {
            "rule_precision": metrics.rule_precision,
            "rule_recall": metrics.rule_recall,
            "rule_f1": metrics.rule_f1,
            "stability_jaccard": metrics.stability_jaccard,
            "llm_precision": metrics.llm_precision,
            "llm_recall": metrics.llm_recall,
            "llm_f1": metrics.llm_f1,
            "listed_count": len(listings),
            "candidate_count": candidate_count,
        },
        "gate": {
            "passed": outcome.passed,
            "decisions": outcome.decisions,
            "margins": outcome.margins,
        },
        "web_evidence": _web_evidence_to_dict(web_evidence),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "contract_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md = render_markdown(
        contract_version=EVAL_CONTRACT_VERSION,
        golden=golden,
        metrics=metrics,
        outcome=outcome,
        params=report["params"],
    )
    if web_evidence is not None:
        md = md.rstrip() + "\n\n" + render_web_evidence(web_evidence).lstrip()
    (out_dir / "contract_report.md").write_text(md, encoding="utf-8")

    print("\n评测契约结果：")
    print(f"  规则线 P={metrics.rule_precision:.3f} / R={metrics.rule_recall:.3f} "
          f"/ F1={metrics.rule_f1:.3f}；稳定性 Jaccard={metrics.stability_jaccard:.3f}")
    if metrics.llm_f1 is not None:
        print(f"  LLM 线 P={metrics.llm_precision:.3f} / R={metrics.llm_recall:.3f} "
              f"/ F1={metrics.llm_f1:.3f}")
    print(outcome.render())
    print(f"报告已写入：{out_dir / 'contract_report.json'} 与 {out_dir / 'contract_report.md'}")

    if check and not outcome.passed:
        print("\n[gate] 存在未达门槛指标 → 退出码 1（回归拦截）")
        return 1
    if check:
        print("\n[gate] 全部达标。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="新兴岗位发现·可复现评测运行器")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS, help="bootstrap 轮数")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--profile",
        default="default",
        help="LLM 场景（默认使用 evolution_context；保留 default 别名）",
    )
    parser.add_argument("--with-llm", action="store_true", help="追加 LLM 语义线评测")
    parser.add_argument("--web", action="store_true", help="对候选追加 web 外部证据（非门槛）")
    parser.add_argument(
        "--web-provider",
        choices=("offline", "duckduckgo"),
        default=None,
        help="覆盖 web provider（缺省用配置；duckduckgo 需网络可达）",
    )
    parser.add_argument("--web-max-candidates", type=int, default=5)
    parser.add_argument("--web-max-results", type=int, default=5)
    parser.add_argument(
        "--review-batch",
        action="store_true",
        help="用当前算法生成候选并输出人工评判数据单（独立于 golden 指标）",
    )
    parser.add_argument("--check", action="store_true", help="门槛不达标以退出码 1 结束")
    args = parser.parse_args()
    if args.web_provider is not None:
        # 在 Settings() 构造前注入（env_prefix=ARTIFEX_），供 build_web_search_service 读取真实 provider
        os.environ["ARTIFEX_AGENT_WEBSEARCH_PROVIDER"] = args.web_provider
    settings = Settings()
    return asyncio.run(
        _run(
            settings,
            args.output_dir,
            args.seed,
            args.draws,
            args.profile,
            args.with_llm,
            args.check,
            web=args.web,
            web_provider=args.web_provider or settings.agent_websearch_provider,
            web_max_candidates=args.web_max_candidates,
            web_max_results=args.web_max_results,
            review_batch=args.review_batch,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())

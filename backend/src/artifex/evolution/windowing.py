"""岗位演化窗口的确定性选择、归一、聚合与就绪度判定。

该模块不访问数据库。仓储只负责读取事实行，所有会影响样本口径的规则集中在这里，
从而可以用真实快照或合成数据独立回放，并避免把统计策略散落在 SQL 读写代码中。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from artifex.evolution.pipeline import DEFAULT_MIN_WINDOW_POSTINGS
from artifex.evolution.service_types import (
    CohortCount,
    EvolutionReadiness,
    ExtractionCohort,
    SourceCount,
    WindowDiagnostics,
    WindowPosting,
)
from artifex.ontology import (
    canonicalize_skill_concept_name,
    normalize_ontology_name,
)


MIN_COHORT_COVERAGE = 0.80
MIN_GROUNDED_POSTING_SHARE = 0.80
MIN_PUBLISHED_AT_COVERAGE = 0.90
MIN_SOURCE_MIX_OVERLAP = 0.80


@dataclass(frozen=True, slots=True)
class WindowAggregate:
    counts: dict[str, int]
    skill_names: dict[str, str]
    evidence_ids: dict[str, list[str]]
    source_posting_ids: dict[str, list[str]]
    grounded_content_hashes: frozenset[str]


def enrich_skill_aliases(
    skills: dict[str, tuple[str, str, str | None]],
    explicit_aliases: dict[str, str],
) -> dict[str, str]:
    """Add conservative deterministic wrapper aliases to reviewed aliases.

    An inferred alias is emitted only when its unwrapped concept already exists
    as an exact catalog name.  Explicit aliases always win.
    """
    aliases = dict(explicit_aliases)
    exact_targets: dict[str, str] = {}
    for skill_id, (_name, normalized_name, _merged_into) in sorted(skills.items()):
        exact_targets.setdefault(normalized_name, skill_id)
    for skill_id, (name, normalized_name, _merged_into) in sorted(skills.items()):
        canonical_name = normalize_ontology_name(canonicalize_skill_concept_name(name))
        target = exact_targets.get(canonical_name)
        if target is not None and target != skill_id:
            aliases.setdefault(normalized_name, target)
    return aliases


def cohort_postings(
    postings: tuple[WindowPosting, ...],
) -> dict[ExtractionCohort, dict[str, WindowPosting]]:
    """按抽取 cohort 和内容哈希去重，保留排序最早的代表行。"""
    grouped: dict[ExtractionCohort, dict[str, WindowPosting]] = defaultdict(dict)
    for posting in sorted(
        postings,
        key=lambda item: (
            item.published_at,
            item.collected_at,
            item.raw_posting_id,
            item.job_version_id,
        ),
    ):
        if posting.cohort is None:
            continue
        grouped[posting.cohort].setdefault(posting.content_hash, posting)
    return dict(grouped)


def select_common_cohort(
    baseline: tuple[WindowPosting, ...],
    current: tuple[WindowPosting, ...],
) -> tuple[
    ExtractionCohort | None,
    tuple[WindowPosting, ...],
    tuple[WindowPosting, ...],
]:
    """选取两窗口共同覆盖最均衡的抽取 cohort，并在其中按内容去重。"""
    baseline_by_cohort = cohort_postings(baseline)
    current_by_cohort = cohort_postings(current)
    common = set(baseline_by_cohort) & set(current_by_cohort)
    if not common:
        return None, (), ()
    selected = min(
        common,
        key=lambda cohort: (
            -min(
                len(baseline_by_cohort[cohort]),
                len(current_by_cohort[cohort]),
            ),
            -(len(baseline_by_cohort[cohort]) + len(current_by_cohort[cohort])),
            cohort.key,
        ),
    )
    baseline_selected = tuple(
        baseline_by_cohort[selected][content_hash]
        for content_hash in sorted(baseline_by_cohort[selected])
    )
    current_selected = tuple(
        current_by_cohort[selected][content_hash]
        for content_hash in sorted(current_by_cohort[selected])
    )
    return selected, baseline_selected, current_selected


def canonical_skill_id(
    skill_id: str,
    *,
    skills: dict[str, tuple[str, str, str | None]],
    aliases: dict[str, str],
) -> str:
    """跟随已审核 merge 链，并接受跨表中明确登记的 alias。"""
    current = skill_id
    seen: set[str] = set()
    while current in skills:
        if current in seen:
            raise RuntimeError(f"技能合并/别名出现环: {current}")
        seen.add(current)
        _name, normalized_name, merged_into = skills[current]
        target = merged_into or aliases.get(normalized_name)
        if target is None or target == current:
            return current
        current = target
    return current


def aggregate_window(
    selected: tuple[WindowPosting, ...],
    rows: list[tuple[str, str, str, str]],
    *,
    skills: dict[str, tuple[str, str, str | None]],
    aliases: dict[str, str],
) -> WindowAggregate:
    """仅按 Evidence.raw_posting_id 归因技能；分母由 selected 独立提供。"""
    content_by_pair = {
        (posting.job_version_id, posting.raw_posting_id): posting.content_hash
        for posting in selected
    }
    skill_content: dict[str, set[str]] = defaultdict(set)
    evidence_ids: dict[str, set[str]] = defaultdict(set)
    source_posting_ids: dict[str, set[str]] = defaultdict(set)
    skill_names: dict[str, str] = {}
    grounded: set[str] = set()
    for skill_id, evidence_id, raw_posting_id, job_version_id in rows:
        content_hash = content_by_pair.get((job_version_id, raw_posting_id))
        if content_hash is None:
            continue
        canonical_id = canonical_skill_id(
            skill_id,
            skills=skills,
            aliases=aliases,
        )
        skill_content[canonical_id].add(content_hash)
        evidence_ids[canonical_id].add(evidence_id)
        source_posting_ids[canonical_id].add(raw_posting_id)
        skill_names[canonical_id] = skills.get(
            canonical_id,
            (canonical_id, canonical_id, None),
        )[0]
        grounded.add(content_hash)
    return WindowAggregate(
        counts={
            skill_id: len(content_hashes)
            for skill_id, content_hashes in sorted(skill_content.items())
        },
        skill_names=dict(sorted(skill_names.items())),
        evidence_ids={
            skill_id: sorted(values)
            for skill_id, values in sorted(evidence_ids.items())
        },
        source_posting_ids={
            skill_id: sorted(values)
            for skill_id, values in sorted(source_posting_ids.items())
        },
        grounded_content_hashes=frozenset(grounded),
    )


def window_diagnostics(
    postings: tuple[WindowPosting, ...],
    selected: tuple[WindowPosting, ...],
    grounded_content_hashes: frozenset[str],
) -> WindowDiagnostics:
    raw_ids = {posting.raw_posting_id for posting in postings}
    extracted_raw_ids = {
        posting.raw_posting_id for posting in postings if posting.cohort is not None
    }
    content_hashes = {posting.content_hash for posting in postings}
    by_cohort = cohort_postings(postings)
    return WindowDiagnostics(
        raw_posting_count=len(raw_ids),
        deduplicated_posting_count=len(content_hashes),
        selected_posting_count=len(selected),
        duplicate_posting_count=max(0, len(raw_ids) - len(content_hashes)),
        missing_extraction_count=len(raw_ids - extracted_raw_ids),
        grounded_posting_count=len(grounded_content_hashes),
        cohort_counts=tuple(
            CohortCount(cohort=cohort, posting_count=len(values))
            for cohort, values in sorted(
                by_cohort.items(),
                key=lambda item: item[0].key,
            )
        ),
        source_counts=tuple(
            SourceCount(source_id=source_id, posting_count=posting_count)
            for source_id, posting_count in sorted(_source_counts(selected).items())
        ),
    )


def _source_counts(selected: tuple[WindowPosting, ...]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for posting in selected:
        counts[posting.source_id] += 1
    return dict(counts)


def evaluate_readiness(
    *,
    selected_cohort: ExtractionCohort | None,
    baseline: WindowDiagnostics,
    current: WindowDiagnostics,
    linked_posting_count: int,
    missing_published_at_count: int,
) -> EvolutionReadiness:
    """判定样本能否进入变化检测，并返回全部拒绝原因。"""
    reasons: list[str] = []
    if selected_cohort is None:
        reasons.append("no_common_extraction_cohort")
    elif selected_cohort.normalizer_version is None:
        reasons.append("unversioned_normalizer")
    if baseline.selected_posting_count < DEFAULT_MIN_WINDOW_POSTINGS:
        reasons.append("baseline_sample_too_small")
    if current.selected_posting_count < DEFAULT_MIN_WINDOW_POSTINGS:
        reasons.append("current_sample_too_small")
    if (
        baseline.deduplicated_posting_count > 0
        and baseline.selected_cohort_coverage < MIN_COHORT_COVERAGE
    ):
        reasons.append("baseline_cohort_coverage_low")
    if (
        current.deduplicated_posting_count > 0
        and current.selected_cohort_coverage < MIN_COHORT_COVERAGE
    ):
        reasons.append("current_cohort_coverage_low")
    if (
        baseline.selected_posting_count > 0
        and baseline.grounded_posting_share < MIN_GROUNDED_POSTING_SHARE
    ):
        reasons.append("baseline_grounded_share_low")
    if (
        current.selected_posting_count > 0
        and current.grounded_posting_share < MIN_GROUNDED_POSTING_SHARE
    ):
        reasons.append("current_grounded_share_low")
    if linked_posting_count == 0:
        reasons.append("no_linked_postings")
    elif (
        linked_posting_count - missing_published_at_count
    ) / linked_posting_count < MIN_PUBLISHED_AT_COVERAGE:
        reasons.append("published_at_coverage_low")
    readiness = EvolutionReadiness(
        ready=not reasons,
        reason_codes=tuple(reasons),
        selected_cohort=selected_cohort,
        baseline=baseline,
        current=current,
        linked_posting_count=linked_posting_count,
        missing_published_at_count=missing_published_at_count,
    )
    if (
        baseline.selected_posting_count > 0
        and current.selected_posting_count > 0
        and readiness.source_mix_overlap < MIN_SOURCE_MIX_OVERLAP
    ):
        reasons.append("source_mix_shift_high")
        readiness = EvolutionReadiness(
            ready=False,
            reason_codes=tuple(reasons),
            selected_cohort=selected_cohort,
            baseline=baseline,
            current=current,
            linked_posting_count=linked_posting_count,
            missing_published_at_count=missing_published_at_count,
        )
    return readiness


__all__ = [
    "MIN_COHORT_COVERAGE",
    "MIN_GROUNDED_POSTING_SHARE",
    "MIN_PUBLISHED_AT_COVERAGE",
    "MIN_SOURCE_MIX_OVERLAP",
    "WindowAggregate",
    "aggregate_window",
    "canonical_skill_id",
    "cohort_postings",
    "enrich_skill_aliases",
    "evaluate_readiness",
    "select_common_cohort",
    "window_diagnostics",
]

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from artifex.ontology.job_service import JobDetailResult


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _claim_support(
    *,
    claim_id: str,
    claim_type: str,
    text: str,
    requirement_type: str | None,
    evidence_ids: list[str],
    evidence_by_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    matched = [evidence_by_id[item] for item in evidence_ids if item in evidence_by_id]
    segment_ids = list(
        dict.fromkeys(
            str(item.get("segment_id", "")).strip()
            for item in matched
            if str(item.get("segment_id", "")).strip()
        )
    )
    valid_count = len(matched)
    citation_status = (
        "missing"
        if not evidence_ids or not valid_count
        else "complete"
        if valid_count == len(evidence_ids)
        else "partial"
    )
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "text": text,
        "requirement_type": requirement_type,
        "citation_status": citation_status,
        "referenced_segment_ids": segment_ids,
        "valid_segment_ids": segment_ids,
        "referenced_evidence_count": len(evidence_ids),
        "valid_evidence_count": valid_count,
        "independent_support_count": 0,
        "required_support_count": 0,
        "preferred_support_count": 0,
        "supporting_source_groups": [],
        "required_source_groups": [],
        "preferred_source_groups": [],
        "requirement_conflict": False,
    }


def build_server_evidence_quality_report(
    job: JobDetailResult,
    visible_claims: Sequence[Mapping[str, Any]],
    *,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a truthful server-owned audit from currently visible evidence.

    This endpoint intentionally does not infer source trust, freshness, duplication or
    semantic entailment when the current extraction does not expose those ledgers.
    Missing evidence stays missing instead of being converted into a zero-risk score.
    """

    evidence_by_id: dict[str, Mapping[str, Any]] = {}
    excerpts: list[dict[str, Any]] = []
    for claim in visible_claims:
        for raw_evidence in claim.get("evidence", []):
            evidence = _mapping(raw_evidence)
            evidence_id = str(evidence.get("evidence_id", "")).strip()
            segment_id = str(evidence.get("segment_id", "")).strip()
            text_span = str(evidence.get("text_span", "")).strip()
            source_text = str(evidence.get("source_text", "")).strip()
            if not evidence_id or not segment_id or not (text_span or source_text):
                continue
            if evidence_id in evidence_by_id:
                continue
            evidence_by_id[evidence_id] = evidence
            excerpts.append(
                {
                    "evidence_id": evidence_id,
                    "segment_id": segment_id,
                    "raw_posting_id": "not_available",
                    "text_span": text_span or source_text,
                    "source_text": source_text or None,
                }
            )

    claims: list[dict[str, Any]] = []
    if visible_claims:
        for index, claim in enumerate(visible_claims, start=1):
            evidence_ids = [
                str(item.get("evidence_id", "")).strip()
                for item in map(_mapping, claim.get("evidence", []))
                if str(item.get("evidence_id", "")).strip()
            ]
            claims.append(
                _claim_support(
                    claim_id=f"server-{claim.get('claim_type', 'claim')}-{index}",
                    claim_type=str(claim.get("claim_type", "definition")),
                    text=str(claim.get("text", "")),
                    requirement_type=(
                        str(claim["requirement_type"])
                        if claim.get("requirement_type") in {"required", "preferred"}
                        else None
                    ),
                    evidence_ids=evidence_ids,
                    evidence_by_id=evidence_by_id,
                )
            )
    else:
        static_claims: list[tuple[str, str, str, str | None, list[str]]] = [
            ("server-title", "title", job.job_name, None, []),
            ("server-field", "field", job.field_name or job.field, None, []),
            ("server-level", "level", job.level, None, []),
            ("server-definition", "definition", job.definition, None, []),
        ]
        static_claims.extend(
            (
                f"server-responsibility-{index}",
                "responsibility",
                text,
                None,
                [],
            )
            for index, text in enumerate(job.core_responsibilities, start=1)
        )
        static_claims.extend(
            (
                f"server-skill-required-{skill.skill_id}",
                "skill",
                skill.skill_name,
                "required",
                skill.evidence_ids,
            )
            for skill in job.required_skills
        )
        static_claims.extend(
            (
                f"server-skill-preferred-{skill.skill_id}",
                "skill",
                skill.skill_name,
                "preferred",
                skill.evidence_ids,
            )
            for skill in job.preferred_skills
        )
        static_claims.extend(
            (f"server-scenario-{index}", "scenario", text, None, [])
            for index, text in enumerate(job.application_scenarios, start=1)
        )
        claims = [
            _claim_support(
                claim_id=claim_id,
                claim_type=claim_type,
                text=text,
                requirement_type=requirement_type,
                evidence_ids=evidence_ids,
                evidence_by_id=evidence_by_id,
            )
            for claim_id, claim_type, text, requirement_type, evidence_ids in static_claims
        ]

    complete = sum(item["citation_status"] == "complete" for item in claims)
    partial = sum(item["citation_status"] == "partial" for item in claims)
    missing = sum(item["citation_status"] == "missing" for item in claims)
    skill_count = len(job.required_skills) + len(job.preferred_skills)
    has_original_text = any(item.get("source_text") for item in excerpts)

    return {
        "report_mode": "server_audit",
        "jd_quality": job.quality_scores,
        "job_context": {
            "field": job.field,
            "field_name": job.field_name,
            "level": job.level,
            "status": job.status,
            "published_at": job.published_at,
            "updated_at": job.updated_at,
        },
        "job_id": job.job_id,
        "job_version_id": job.job_version_id,
        "job_name": job.job_name,
        "generated_at": generated_at or datetime.now(UTC),
        "status": "insufficient_evidence",
        "overall_score": None,
        "summary": {
            "headline": "岗位证据已由服务端读取，完整审计所需来源台账仍不足。",
            "source_statement": (
                f"当前岗位有 {skill_count} 项技能关系，服务端读取到 {len(excerpts)} 个证据原文片段；"
                "来源可信度、清洗与去重台账未进入当前抽取快照。"
            ),
            "grounding_statement": (
                "已校验证据引用可以解析到原文；尚未执行语义蕴含和事实正确性核验。"
                if has_original_text
                else "当前抽取没有可展示的证据原文，不能判断引用完整或事实正确。"
            ),
        },
        "scope": {
            "normalized_name": job.normalized_name,
            "field": job.field_name or job.field,
            "level": job.level,
            "peer_job_count": 0,
            "document_count": 0,
            "evaluated_document_count": 0,
            "source_count": 0,
            "evaluated_source_count": 0,
            "independent_source_count": 0,
        },
        "dimensions": {
            "cross_source": {
                "target_skill_count": skill_count,
                "corroborated_skill_count": 0,
                "single_source_skill_count": 0,
                "unsupported_skill_count": skill_count,
                "requirement_conflict_count": 0,
                "trusted_independent_source_count": 0,
                "low_trust_only": False,
                "missing_is_negative_evidence": False,
            },
            "noise": {
                "segment_count": len(excerpts),
                "removed_duplicate_count": 0,
                "warning_count": 0,
                "penalized_warning_count": 0,
                "noisy_document_count": 0,
                "missing_result_document_count": 0,
                "warning_counts": {},
                "score": None,
            },
            "freshness": {
                "fresh_document_count": 0,
                "aging_document_count": 0,
                "stale_document_count": 0,
                "future_document_count": 0,
                "unknown_document_count": 0,
                "latest_published_at": None,
                "basis": "published_at_only",
            },
            "duplication": {
                "exact_duplicate_document_count": 0,
                "near_duplicate_document_count": 0,
                "same_origin_document_count": 0,
                "collapsed_document_count": 0,
                "statement": "当前抽取快照未携带可比较的来源原文，不执行重复关系推断。",
            },
            "grounding": {
                "assessment": "partial" if excerpts else "not_available",
                "total_claim_count": len(claims),
                "complete_claim_count": complete,
                "partial_claim_count": partial,
                "missing_claim_count": missing,
                "citation_coverage": (
                    (complete + 0.5 * partial) / len(claims)
                    if excerpts and claims
                    else None
                ),
                "semantic_verification": "not_assessed",
                "statement": (
                    "服务端已读取引用原文；引用存在不代表原文足以支持对应声明。"
                    if excerpts
                    else "服务端未取得对应证据片段，暂无法验证声明。"
                ),
            },
        },
        "claim_support": claims,
        "evidence_excerpts": excerpts,
        "sources": [],
        "findings": [
            {
                "code": "SOURCE_LEDGER_NOT_AVAILABLE",
                "severity": "warning" if excerpts else "critical",
                "title": "来源审计台账尚不完整",
                "detail": (
                    "服务端已返回当前抽取证据，但缺少来源可信度、清洗、时效和重复台账，"
                    "因此不会生成质量分或可靠结论。"
                ),
                "claim_ids": [item["claim_id"] for item in claims],
                "raw_posting_ids": [],
            }
        ],
        "policy": {
            "policy_version": "server-visible-evidence/1.0",
            "near_duplicate_threshold": 0,
            "shingle_size": 0,
            "max_documents": 0,
            "max_comparison_characters": 0,
            "comparison_text_truncated_document_count": 0,
            "comparison_truncated": False,
            "freshness_fresh_days": 0,
            "freshness_stale_days": 0,
            "reliable_min_independent_sources": 0,
            "reliable_trust_levels": [],
            "non_penalized_cleaning_warnings": [],
            "score_interpretation": "缺少完整来源台账时不生成证据质量分。",
            "noise_interpretation": "未取得清洗结果，不把零计数解释为无噪声。",
            "trust_level_interpretation": "未取得来源治理评级，不推断可信度。",
            "missing_cleaning_result_interpretation": "清洗结果缺失时保持未评估。",
            "duplication_interpretation": "未取得来源原文时不执行重复比较。",
            "threshold_interpretation": "当前报告不应用质量阈值。",
        },
    }


__all__ = ["build_server_evidence_quality_report"]

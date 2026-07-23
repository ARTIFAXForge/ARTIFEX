from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from artifex.extraction import JobExtractionResult
from artifex.ontology import normalize_ontology_name

from .dataset_models import QualityReport, ValidationReport


def validate_annotation(
    annotation: dict[str, Any] | None,
    *,
    cleaning_result: dict[str, Any],
    published_field_codes: set[str] | frozenset[str],
) -> tuple[JobExtractionResult | None, ValidationReport, QualityReport]:
    if annotation is None:
        report = ValidationReport(schema_errors=["缺少抽取标注"])
        return None, report, QualityReport(risk_reasons=["missing_annotation"])

    try:
        schema_result = JobExtractionResult.model_validate(annotation)
    except ValidationError as error:
        messages, paths = _validation_errors(error)
        report = ValidationReport(schema_errors=messages, invalid_paths=paths)
        return None, report, QualityReport(risk_reasons=["schema_invalid"])

    segments = cleaning_result.get("segments")
    allowed_ids = {
        str(segment.get("segment_id"))
        for segment in segments
        if isinstance(segment, dict) and segment.get("segment_id")
    } if isinstance(segments, list) else set()
    referenced_ids = schema_result.evidence_segment_ids()
    unknown_ids = sorted(referenced_ids - allowed_ids)

    try:
        result = JobExtractionResult.model_validate(
            annotation,
            context={
                "evidence_segment_ids": allowed_ids,
                "published_field_codes": published_field_codes,
            },
        )
    except ValidationError as error:
        messages, paths = _validation_errors(error)
        evidence_paths = [
            path for path, message in zip(paths, messages, strict=True)
            if "evidence" in message
        ]
        report = ValidationReport(
            schema_valid=True,
            evidence_valid=not unknown_ids,
            evidence_count=len(referenced_ids),
            matched_count=len(referenced_ids) - len(unknown_ids),
            unmatched_count=len(unknown_ids),
            invalid_paths=evidence_paths or paths,
            schema_errors=messages,
        )
        return None, report, QualityReport(risk_reasons=["context_invalid"])

    business_warnings = _business_warnings(result, cleaning_result)
    evidence_count = len(referenced_ids)
    report = ValidationReport(
        schema_valid=True,
        evidence_valid=True,
        evidence_count=evidence_count,
        matched_count=evidence_count,
        unmatched_count=0,
        business_warnings=business_warnings,
    )
    quality = _quality_report(result, cleaning_result, business_warnings)
    return result, report, quality


def _business_warnings(
    result: JobExtractionResult,
    cleaning_result: dict[str, Any],
) -> list[str]:
    warnings: list[str] = []
    normalized_skills = [
        normalize_ontology_name(skill.name) for skill in result.skills
    ]
    if len(result.skills) > 40:
        warnings.append("skill_count_abnormally_high")
    if len(normalized_skills) != len(set(normalized_skills)):
        warnings.append("duplicate_normalized_skills")
    if result.overall_confidence < 0.6:
        warnings.append("low_overall_confidence")
    if result.warnings:
        warnings.append("extractor_warnings_present")
    normalized_text = str(cleaning_result.get("normalized_text", ""))
    if len(normalized_text) > 8000:
        warnings.append("very_long_job_posting")
    return warnings


def _quality_report(
    result: JobExtractionResult,
    cleaning_result: dict[str, Any],
    business_warnings: list[str],
) -> QualityReport:
    text_length = len(str(cleaning_result.get("normalized_text", "")))
    risk_reasons = list(business_warnings)
    if len(result.skills) > 20:
        risk_reasons.append("many_skills")
    if text_length > 4000:
        risk_reasons.append("long_job_posting")
    if len(result.responsibilities) > 20:
        risk_reasons.append("many_responsibilities")

    penalty = min(0.45, 0.08 * len(business_warnings))
    score = max(0.0, min(1.0, float(result.overall_confidence) - penalty))
    if business_warnings or len(risk_reasons) >= 2:
        difficulty = "difficult"
    elif text_length < 400 or len(result.skills) <= 2:
        difficulty = "long_tail"
    else:
        difficulty = "normal"
    return QualityReport(
        score=round(score, 4),
        difficulty=difficulty,
        risk_reasons=sorted(set(risk_reasons)),
    )


def _validation_errors(error: ValidationError) -> tuple[list[str], list[str]]:
    messages: list[str] = []
    paths: list[str] = []
    for item in error.errors(include_url=False):
        path = ".".join(str(part) for part in item["loc"]) or "$"
        paths.append(path)
        messages.append(f"{path}: {item['msg']}")
    return messages, paths


__all__ = ["validate_annotation"]

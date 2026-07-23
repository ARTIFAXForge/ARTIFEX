from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .dataset_models import (
    DatasetRecord,
    DatasetReviewStatus,
    DatasetType,
    ReviewRecord,
    ReviewSubmission,
)
from .dataset_quality import validate_annotation


_PROMOTIONS = {
    DatasetType.GOLD_CANDIDATE: DatasetType.GOLD,
    DatasetType.DEV_CANDIDATE: DatasetType.DEV,
    DatasetType.TEST_CANDIDATE: DatasetType.TEST,
}


def merge_reviews(
    records: list[DatasetRecord],
    reviews: list[ReviewSubmission],
) -> list[DatasetRecord]:
    review_by_id: dict[str, ReviewSubmission] = {}
    for review in reviews:
        if review.record_id in review_by_id:
            raise ValueError(f"重复审核记录: {review.record_id}")
        review_by_id[review.record_id] = review

    known_ids = {record.record_id for record in records}
    unknown = sorted(set(review_by_id) - known_ids)
    if unknown:
        raise ValueError(f"审核结果包含未知 record_id: {', '.join(unknown[:5])}")

    merged: list[DatasetRecord] = []
    for source in records:
        record = source.model_copy(deep=True)
        submission = review_by_id.get(record.record_id)
        if submission is None:
            merged.append(record)
            continue

        reviewed_annotation = submission.reviewed_annotation
        if submission.review_status == DatasetReviewStatus.MODIFIED:
            if reviewed_annotation is None:
                raise ValueError(
                    f"modified 审核必须提供 reviewed_annotation: {record.record_id}"
                )
        elif submission.review_status == DatasetReviewStatus.APPROVED:
            if reviewed_annotation is None:
                reviewed_annotation = record.annotation

        if submission.review_status in {
            DatasetReviewStatus.APPROVED,
            DatasetReviewStatus.MODIFIED,
        }:
            field_codes = {
                str(field["code"])
                for field in record.field_catalog
                if field.get("code")
            }
            _, validation, quality = validate_annotation(
                reviewed_annotation,
                cleaning_result=record.cleaning_result,
                published_field_codes=field_codes,
            )
            if not validation.schema_valid or not validation.evidence_valid:
                raise ValueError(
                    f"审核后标注未通过生产契约校验: {record.record_id}"
                )
            record.validation = validation
            record.quality = quality
            record.dataset_type = _PROMOTIONS.get(
                record.dataset_type,
                record.dataset_type,
            )
        elif submission.review_status == DatasetReviewStatus.REJECTED:
            record.dataset_type = DatasetType.REJECTED

        record.review = ReviewRecord(
            review_status=submission.review_status,
            reviewer=submission.reviewer,
            reviewed_at=submission.reviewed_at or datetime.now(UTC),
            review_notes=submission.review_notes,
            reviewed_annotation=reviewed_annotation,
            annotation_diff=_diff(record.annotation, reviewed_annotation),
        )
        merged.append(record)
    return merged


def _diff(
    original: dict[str, Any] | None,
    reviewed: dict[str, Any] | None,
) -> dict[str, Any]:
    if original == reviewed:
        return {}
    original = original or {}
    reviewed = reviewed or {}
    changed = {
        key: {"before": original.get(key), "after": reviewed.get(key)}
        for key in sorted(set(original) | set(reviewed))
        if original.get(key) != reviewed.get(key)
    }
    return changed


__all__ = ["merge_reviews"]

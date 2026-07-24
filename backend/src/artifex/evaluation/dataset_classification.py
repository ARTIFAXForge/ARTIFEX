from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256

from .dataset_clustering import assign_near_duplicate_clusters
from .dataset_models import DatasetExtractionStatus, DatasetRecord, DatasetType
from .dataset_quality import validate_annotation


def classify_records(
    records: list[DatasetRecord],
    *,
    gold_candidates: int,
    dev_candidates: int,
    test_candidates: int,
    seed: int = 42,
    near_duplicate_threshold: float = 0.82,
) -> list[DatasetRecord]:
    if min(gold_candidates, dev_candidates, test_candidates) < 0:
        raise ValueError("候选数量不能为负数")

    validated: list[DatasetRecord] = []
    for source in records:
        record = source.model_copy(deep=True)
        field_codes = {
            str(field["code"])
            for field in record.field_catalog
            if isinstance(field, dict) and field.get("code")
        }
        _, validation, quality = validate_annotation(
            record.annotation,
            cleaning_result=record.cleaning_result,
            published_field_codes=field_codes,
        )
        record.validation = validation
        record.quality = quality
        if record.consistency_score is not None and record.consistency_score < 0.75:
            record.quality.score = round(
                max(0, record.quality.score - 0.15),
                4,
            )
            record.quality.risk_reasons = sorted(
                {*record.quality.risk_reasons, "low_repeat_consistency"}
            )
        record.dataset_type = DatasetType.UNCLASSIFIED
        validated.append(record)

    clustered = assign_near_duplicate_clusters(
        validated,
        threshold=near_duplicate_threshold,
    )
    all_groups = _cluster_groups(clustered)
    eligible_groups = [
        group
        for group in all_groups
        if all(_is_eligible(record) for record in group)
    ]
    eligible = [record for group in eligible_groups for record in group]
    eligible_ids = {record.record_id for record in eligible}
    assigned: set[str] = set()

    _assign_candidates(
        eligible_groups,
        assigned,
        target=test_candidates,
        dataset_type=DatasetType.TEST_CANDIDATE,
        seed=seed,
    )
    _assign_candidates(
        eligible_groups,
        assigned,
        target=dev_candidates,
        dataset_type=DatasetType.DEV_CANDIDATE,
        seed=seed + 1,
    )
    _assign_gold_candidates(
        eligible_groups,
        assigned,
        target=gold_candidates,
        seed=seed + 2,
    )

    for record in clustered:
        if record.dataset_type != DatasetType.UNCLASSIFIED:
            continue
        if record.record_id not in eligible_ids:
            record.dataset_type = DatasetType.SILVER_C
        elif record.quality.score >= 0.85 and not record.quality.risk_reasons:
            record.dataset_type = DatasetType.SILVER_A
        elif record.quality.score >= 0.65:
            record.dataset_type = DatasetType.SILVER_B
        else:
            record.dataset_type = DatasetType.SILVER_C
    assert_split_isolation(clustered)
    return clustered


def assert_split_isolation(records: list[DatasetRecord]) -> None:
    split_by_id: dict[str, str] = {}
    split_by_cluster: dict[str, str] = {}
    for record in records:
        split = _split(record.dataset_type)
        if split is None:
            continue
        previous_id_split = split_by_id.setdefault(record.record_id, split)
        if previous_id_split != split:
            raise ValueError(f"record_id 跨集合: {record.record_id}")
        if record.near_duplicate_cluster is None:
            continue
        previous_cluster_split = split_by_cluster.setdefault(
            record.near_duplicate_cluster,
            split,
        )
        if previous_cluster_split != split:
            raise ValueError(
                f"近重复簇跨集合: {record.near_duplicate_cluster}"
            )


def classification_counts(records: list[DatasetRecord]) -> dict[str, int]:
    return dict(sorted(Counter(str(record.dataset_type) for record in records).items()))


def _cluster_groups(
    records: list[DatasetRecord],
) -> list[list[DatasetRecord]]:
    groups: dict[str, list[DatasetRecord]] = defaultdict(list)
    for record in records:
        groups[record.near_duplicate_cluster or record.record_id].append(record)
    return list(groups.values())


def _assign_candidates(
    groups: list[list[DatasetRecord]],
    assigned: set[str],
    *,
    target: int,
    dataset_type: DatasetType,
    seed: int,
) -> None:
    _assign_balanced_by_field(
        groups,
        assigned,
        target=target,
        dataset_type=dataset_type,
        seed=seed,
    )


def _assign_gold_candidates(
    groups: list[list[DatasetRecord]],
    assigned: set[str],
    *,
    target: int,
    seed: int,
) -> None:
    quotas = {
        "normal": round(target * 0.5),
        "difficult": round(target * 0.3),
    }
    quotas["long_tail"] = target - sum(quotas.values())
    selected = 0
    for difficulty in ("normal", "difficult", "long_tail"):
        matching = [
            group
            for group in groups
            if _group_representative(group).quality.difficulty == difficulty
        ]
        selected += _assign_balanced_by_field(
            matching,
            assigned,
            target=quotas[difficulty],
            dataset_type=DatasetType.GOLD_CANDIDATE,
            seed=seed,
        )
    if selected < target:
        remaining = [
            group
            for group in groups
            if (
                _group_representative(group).near_duplicate_cluster
                or _group_representative(group).record_id
            )
            not in assigned
        ]
        selected += _assign_balanced_by_field(
            remaining,
            assigned,
            target=target - selected,
            dataset_type=DatasetType.GOLD_CANDIDATE,
            seed=seed + 7,
        )


def _assign_balanced_by_field(
    groups: list[list[DatasetRecord]],
    assigned: set[str],
    *,
    target: int,
    dataset_type: DatasetType,
    seed: int,
) -> int:
    buckets: dict[str, list[list[DatasetRecord]]] = defaultdict(list)
    for group in groups:
        representative = _group_representative(group)
        field = (
            str(representative.annotation.get("field", "unknown"))
            if representative.annotation
            else "unknown"
        )
        buckets[field].append(group)
    for field_groups in buckets.values():
        field_groups.sort(key=lambda value: _group_key(value, seed))
    field_order = sorted(
        buckets,
        key=lambda field: sha256(f"{seed}\x1f{field}".encode()).hexdigest(),
    )

    selected = 0
    while selected < target:
        progressed = False
        for field in field_order:
            candidates = buckets[field]
            while candidates:
                group = candidates.pop(0)
                representative = _group_representative(group)
                cluster = (
                    representative.near_duplicate_cluster
                    or representative.record_id
                )
                if cluster in assigned:
                    continue
                if selected + len(group) > target:
                    continue
                for record in group:
                    record.dataset_type = dataset_type
                assigned.add(cluster)
                selected += len(group)
                progressed = True
                break
            if selected >= target:
                break
        if not progressed:
            break
    return selected


def _group_key(group: list[DatasetRecord], seed: int) -> tuple[str, str]:
    record = _group_representative(group)
    stratum = "\x1f".join(
        (
            record.industry or "unknown",
            str(record.annotation.get("field", "unknown")) if record.annotation else "unknown",
            str(record.annotation.get("level", "unknown")) if record.annotation else "unknown",
            record.source or "unknown",
            record.quality.difficulty,
        )
    )
    digest = sha256(f"{seed}\x1f{stratum}\x1f{record.record_id}".encode()).hexdigest()
    return stratum, digest


def _group_representative(group: list[DatasetRecord]) -> DatasetRecord:
    return min(group, key=lambda item: item.record_id)


def _is_eligible(record: DatasetRecord) -> bool:
    return (
        record.extraction_status == DatasetExtractionStatus.SUCCEEDED
        and record.validation.schema_valid
        and record.validation.evidence_valid
    )


def _split(dataset_type: DatasetType) -> str | None:
    if dataset_type in {
        DatasetType.GOLD,
        DatasetType.GOLD_CANDIDATE,
        DatasetType.SILVER_A,
        DatasetType.SILVER_B,
        DatasetType.SILVER_C,
    }:
        return "train"
    if dataset_type in {DatasetType.DEV, DatasetType.DEV_CANDIDATE}:
        return "dev"
    if dataset_type in {DatasetType.TEST, DatasetType.TEST_CANDIDATE}:
        return "test"
    return None


__all__ = [
    "assert_split_isolation",
    "classification_counts",
    "classify_records",
]

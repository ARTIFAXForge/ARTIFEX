from __future__ import annotations

from collections import defaultdict
from hashlib import blake2b, sha256
import re
import unicodedata

from .dataset_models import DatasetRecord
from .similarity import jaccard_similarity


_CONTACT_OR_COMPENSATION_RE = re.compile(
    r"(?:薪资|工资|待遇|福利|联系电话|联系方式|邮箱|工作地点|办公地点|地址).{0,80}"
)
_NON_TEXT_RE = re.compile(r"[\W\d_]+", re.UNICODE)
_SIGNATURE_SIZE = 12
_BAND_SIZE = 3


def assign_near_duplicate_clusters(
    records: list[DatasetRecord],
    *,
    threshold: float = 0.82,
) -> list[DatasetRecord]:
    """Assign deterministic lightweight MinHash/LSH near-duplicate clusters."""
    if not 0 < threshold <= 1:
        raise ValueError("threshold 必须在 (0, 1] 范围内")

    shingles_by_index: list[set[str]] = []
    signatures: list[tuple[int, ...]] = []
    bands: dict[tuple[int, tuple[int, ...]], list[int]] = defaultdict(list)
    parents = list(range(len(records)))

    for index, record in enumerate(records):
        shingles = _shingles(record)
        signature = _signature(shingles)
        shingles_by_index.append(shingles)
        signatures.append(signature)
        for offset in range(0, _SIGNATURE_SIZE, _BAND_SIZE):
            bands[(offset, signature[offset : offset + _BAND_SIZE])].append(index)

    compared: set[tuple[int, int]] = set()
    for candidates in bands.values():
        for position, left in enumerate(candidates):
            for right in candidates[position + 1 :]:
                pair = (left, right)
                if pair in compared:
                    continue
                compared.add(pair)
                if (
                    jaccard_similarity(
                        shingles_by_index[left],
                        shingles_by_index[right],
                    )
                    >= threshold
                ):
                    _union(parents, left, right)

    members: dict[int, list[int]] = defaultdict(list)
    for index in range(len(records)):
        members[_find(parents, index)].append(index)

    result = [record.model_copy(deep=True) for record in records]
    for indexes in members.values():
        record_ids = sorted(records[index].record_id for index in indexes)
        cluster_id = f"cluster_{sha256(chr(31).join(record_ids).encode()).hexdigest()[:20]}"
        for index in indexes:
            result[index].near_duplicate_cluster = cluster_id
    return result


def _shingles(record: DatasetRecord) -> set[str]:
    text = unicodedata.normalize("NFKC", record.raw_text).casefold()
    text = _CONTACT_OR_COMPENSATION_RE.sub("", text)
    text = _NON_TEXT_RE.sub("", text)
    if len(text) <= 5:
        return {text}
    return {text[index : index + 5] for index in range(len(text) - 4)}


def _signature(shingles: set[str]) -> tuple[int, ...]:
    values = sorted(
        int.from_bytes(blake2b(value.encode(), digest_size=8).digest())
        for value in shingles
    )
    if not values:
        values = [0]
    return tuple((values + [values[-1]] * _SIGNATURE_SIZE)[:_SIGNATURE_SIZE])


def _find(parents: list[int], value: int) -> int:
    while parents[value] != value:
        parents[value] = parents[parents[value]]
        value = parents[value]
    return value


def _union(parents: list[int], left: int, right: int) -> None:
    left_root = _find(parents, left)
    right_root = _find(parents, right)
    if left_root != right_root:
        parents[max(left_root, right_root)] = min(left_root, right_root)


__all__ = ["assign_near_duplicate_clusters"]

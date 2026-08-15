from __future__ import annotations

from collections.abc import Iterable, Iterator
from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Any

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.dataset_models import DatasetRecord


def load_json_records(path: Path, *, limit: int | None = None) -> list[DatasetRecord]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        items: list[Any] = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}:{line_number} 涓嶆槸鍚堟硶 JSONL") from error
            items.append(item)
        value: Any = items
    else:
        value = json.loads(text)
    if isinstance(value, dict):
        items = value.get("items")
    else:
        items = value
    if not isinstance(items, list):
        raise ValueError("输入 JSON 必须是数组或包含 items 数组的对象")

    cleaner = JobPostingCleaner()
    records: list[DatasetRecord] = []
    for index, item in enumerate(items):
        if limit is not None and len(records) >= limit:
            break
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 条 JD 不是对象")
        title = _required_string(item, "title", index)
        raw_text = _required_string(item, "raw_text", index)
        cleaning_result = cleaner.clean(title=title, raw_text=raw_text)
        external_id = _optional_string(item.get("external_id")) or _optional_string(
            item.get("id")
        )
        record_id = _optional_string(item.get("id")) or _stable_record_id(
            cleaning_result.content_hash,
            external_id=external_id,
            source=_optional_string(item.get("source")),
        )
        records.append(
            DatasetRecord(
                record_id=record_id,
                raw_job_id=record_id,
                source=_optional_string(item.get("source")),
                external_id=external_id,
                title=title,
                company=_optional_string(item.get("company")),
                location=_optional_string(item.get("location")),
                industry=_optional_string(item.get("industry")),
                raw_text=raw_text,
                cleaning_result=cleaning_result.to_dict(),
                content_hash=cleaning_result.content_hash,
            )
        )
    return records


def iter_jsonl(path: Path) -> Iterator[DatasetRecord]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                yield DatasetRecord.model_validate_json(line)
            except Exception as error:
                raise ValueError(f"{path}:{line_number} 不是合法数据集记录") from error


def read_jsonl(path: Path) -> list[DatasetRecord]:
    return list(iter_jsonl(path))


def read_latest_jsonl(path: Path) -> dict[str, DatasetRecord]:
    return {record.record_id: record for record in read_jsonl(path)}


def write_jsonl(path: Path, records: Iterable[DatasetRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        for record in sorted(records, key=lambda item: item.record_id):
            stream.write(record.model_dump_json(exclude_none=False))
            stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def append_jsonl(path: Path, record: DatasetRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(record.model_dump_json(exclude_none=False))
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def write_json(path: Path, value: Any) -> None:
    _atomic_write(
        path,
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def fingerprint_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _required_string(item: dict[str, Any], name: str, index: int) -> str:
    value = _optional_string(item.get(name))
    if value is None:
        raise ValueError(f"第 {index + 1} 条 JD 缺少非空字段 {name}")
    return value


def _optional_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _stable_record_id(
    content_hash: str,
    *,
    external_id: str | None,
    source: str | None,
) -> str:
    digest = sha256(
        f"{source or ''}\x1f{external_id or ''}\x1f{content_hash}".encode()
    ).hexdigest()[:24]
    return f"ds_{digest}"


__all__ = [
    "append_jsonl",
    "fingerprint_file",
    "iter_jsonl",
    "load_json_records",
    "read_jsonl",
    "read_latest_jsonl",
    "write_json",
    "write_jsonl",
]

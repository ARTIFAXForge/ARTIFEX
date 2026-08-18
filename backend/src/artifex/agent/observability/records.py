"""Append-only structured usage records for the Agent observability plane.

Each record describes one logical LLM/embedding invocation attributed to an
Agent run, an evaluation case, or a workspace expert. Records are written as
JSONL and aggregated offline (p50/p95 latency, cost, rates) so the production
runtime stays dependency-free while the aggregation layer stays explicit.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import threading
from typing import Any, Iterator

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from artifex.llm import LLMUsage


USAGE_RECORD_SCHEMA_VERSION = "artifex-usage-record/1.0"


class UsageRecord(BaseModel):
    """One attributed model invocation; immutable after writing."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = USAGE_RECORD_SCHEMA_VERSION
    record_id: str
    occurred_at: datetime
    run_id: str | None = None
    session_id: str | None = None
    workspace_id: str | None = None
    actor_id: str | None = None
    node: str | None = None
    model: str
    provider: str
    endpoint_hostname: str | None = None
    requests: int = Field(default=1, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    outcome: str | None = None
    accepted: bool = False
    expert_reviewed: bool = False
    empty_result: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_usage(
        cls,
        *,
        record_id: str,
        occurred_at: datetime | None = None,
        usage: LLMUsage,
        model: str,
        provider: str,
        **extra: Any,
    ) -> "UsageRecord":
        """Build a record from the framework-independent ``LLMUsage`` counters.

        Callers may pass ``metadata=...`` inside ``extra`` to extend (not
        replace) the counters' ``details``; both are merged with the record's
        own fields taking precedence.
        """
        metadata = dict(usage.details)
        incoming = extra.pop("metadata", None)
        if incoming is not None:
            if not isinstance(incoming, dict):
                raise TypeError("metadata must be a dict or None")
            metadata.update(incoming)
        return cls(
            record_id=record_id,
            occurred_at=occurred_at or datetime.now(UTC),
            model=model,
            provider=provider,
            requests=usage.requests,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            metadata=metadata,
            **extra,
        )


class UsageRecordSink:
    """Thread-safe JSONL writer for usage records.

    ``shard_by_day`` splits records into ``{stem}-YYYYMMDD{suffix}`` files so
    long-running services can keep append costs bounded and readers can select
    a time window by filename.
    """

    def __init__(self, path: Path, *, shard_by_day: bool = False) -> None:
        self._path = path
        self._shard_by_day = shard_by_day
        self._lock = threading.Lock()

    def _target(self, occurred_at: datetime) -> Path:
        if not self._shard_by_day:
            return self._path
        return self._path.parent / (
            f"{self._path.stem}-{occurred_at.astimezone(UTC):%Y%m%d}"
            f"{self._path.suffix}"
        )

    def append(self, record: UsageRecord) -> None:
        line = record.model_dump_json() + "\n"
        with self._lock:
            target = self._target(record.occurred_at)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line)


class UsageRecordReader:
    """Iterate over one or more JSONL record files, skipping corrupt lines."""

    def __init__(self, paths: Iterator[Path] | list[Path]) -> None:
        self._paths = list(paths)
        self.skipped_lines = 0

    def iter_records(self) -> Iterator[UsageRecord]:
        seen: set[Path] = set()
        for path in sorted(self._paths):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            for raw in resolved.read_text(encoding="utf-8").splitlines():
                if not raw.strip():
                    continue
                try:
                    yield UsageRecord.model_validate_json(raw)
                except ValidationError:
                    self.skipped_lines += 1


__all__ = [
    "USAGE_RECORD_SCHEMA_VERSION",
    "UsageRecord",
    "UsageRecordReader",
    "UsageRecordSink",
]

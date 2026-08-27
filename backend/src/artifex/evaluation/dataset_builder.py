from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Protocol
from urllib.parse import urlparse

from artifex.extraction import (
    NORMALIZER_VERSION,
    JobExtractionOutcome,
    JobPostingExtractor,
    build_extraction_fingerprint,
)
from artifex.models.extraction import ExtractionRun
from artifex.ontology import FieldCatalogEntry
from artifex.ontology import normalize_ontology_name

from .dataset_io import append_jsonl, read_latest_jsonl, write_jsonl
from .dataset_models import DatasetExtractionStatus, DatasetRecord
from .dataset_quality import validate_annotation
from .similarity import jaccard_similarity


class ExtractionModel(Protocol):
    model_name: str
    runtime_provider: str
    endpoint_hostname: str
    route_config_version: str | None
    output_strategy: str
    runtime_version: str
    graph_version: str
    prompt_version: str
    schema_version: str
    extractor_version: str

    async def extract(
        self,
        cleaning_result: dict[str, object],
        *,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> JobExtractionOutcome: ...


HistoricalLookup = Callable[[str], Awaitable[ExtractionRun | None]]


class DatasetBuilder:
    def __init__(
        self,
        extractor: ExtractionModel,
        *,
        fields: tuple[FieldCatalogEntry, ...],
        historical_lookup: HistoricalLookup,
        model_provider: str,
        concurrency: int = 5,
        requests_per_minute: float | None = None,
        max_attempts: int = 3,
        consistency_runs: int = 1,
        repeat_high_risk_only: bool = True,
    ) -> None:
        if concurrency < 1 or max_attempts < 1 or consistency_runs < 1:
            raise ValueError(
                "concurrency、max_attempts 和 consistency_runs 必须至少为 1"
            )
        self._extractor = extractor
        self._fields = fields
        self._historical_lookup = historical_lookup
        self._model_provider = model_provider
        self._concurrency = concurrency
        self._max_attempts = max_attempts
        self._consistency_runs = consistency_runs
        self._repeat_high_risk_only = repeat_high_risk_only
        self._rate_limiter = _RateLimiter(requests_per_minute)
        self._write_lock = asyncio.Lock()

    async def build(
        self,
        records: list[DatasetRecord],
        output_dir: Path,
        *,
        resume: bool = True,
    ) -> list[DatasetRecord]:
        output_dir.mkdir(parents=True, exist_ok=True)
        state_path = output_dir / "build_state.jsonl"
        resumed = read_latest_jsonl(state_path) if resume else {}
        working = [
            (
                resumed[record.record_id]
                if record.record_id in resumed
                and resumed[record.record_id].content_hash == record.content_hash
                else record
            ).model_copy(deep=True)
            for record in records
        ]
        semaphore = asyncio.Semaphore(self._concurrency)

        async def process(record: DatasetRecord) -> DatasetRecord:
            if self._can_resume_success(record):
                return record
            async with semaphore:
                updated = await self._process_one(record)
                async with self._write_lock:
                    append_jsonl(state_path, updated)
                return updated

        results = await asyncio.gather(*(process(record) for record in working))
        write_jsonl(output_dir / "records.jsonl", results)
        return results

    async def _process_one(self, source: DatasetRecord) -> DatasetRecord:
        record = source.model_copy(deep=True)
        record.field_catalog = [field.to_prompt_data() for field in self._fields]
        record.schema_version = self._extractor.schema_version
        record.prompt_version = self._extractor.prompt_version
        record.model_name = self._extractor.model_name
        record.model_provider = self._model_provider
        record.extractor_version = self._extractor.extractor_version
        fingerprint = build_extraction_fingerprint(
            content_hash=record.content_hash,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            route_config_version=self._extractor.route_config_version,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            normalizer_version=NORMALIZER_VERSION,
            extractor_version=self._extractor.extractor_version,
        )
        record.extraction_fingerprint = fingerprint
        history = await self._historical_lookup(fingerprint)
        if history is not None and history.parsed_result is not None:
            _, validation, quality = validate_annotation(
                history.parsed_result,
                cleaning_result=record.cleaning_result,
                published_field_codes={field.code for field in self._fields},
            )
            if validation.schema_valid and validation.evidence_valid:
                record.extraction_run_id = history.extraction_id
                record.extracted_at = history.finished_at or history.created_at
                record.latency_ms = history.latency_ms
                record.input_tokens = history.input_tokens
                record.output_tokens = history.output_tokens
                record.raw_model_output = history.raw_response
                record.annotation = history.parsed_result
                record.validation = validation
                record.quality = quality
                record.reused_history = True
                record.extraction_status = DatasetExtractionStatus.SUCCEEDED
                record.error_type = None
                record.error_message = None
                await self._run_consistency_checks(record)
                return record

        for attempt_in_run in range(1, self._max_attempts + 1):
            record.attempts += 1
            try:
                await self._rate_limiter.acquire()
                outcome = await self._extractor.extract(
                    record.cleaning_result,
                    fields=self._fields,
                )
            except Exception as error:
                record.error_type = type(error).__name__
                record.error_message = str(error)[:1000]
                if attempt_in_run < self._max_attempts:
                    await asyncio.sleep(min(2 ** (attempt_in_run - 1), 8))
                    continue
                record.extraction_status = DatasetExtractionStatus.FAILED
                return record

            annotation = outcome.result.model_dump(mode="json")
            _, validation, quality = validate_annotation(
                annotation,
                cleaning_result=record.cleaning_result,
                published_field_codes={field.code for field in self._fields},
            )
            record.annotation = annotation
            record.raw_model_output = outcome.raw_response
            record.input_tokens = outcome.input_tokens
            record.output_tokens = outcome.output_tokens
            record.cache_read_tokens = outcome.cache_read_tokens
            record.cache_write_tokens = outcome.cache_write_tokens
            record.prompt_cache_hit_tokens = outcome.prompt_cache_hit_tokens
            record.prompt_cache_miss_tokens = outcome.prompt_cache_miss_tokens
            record.usage_details = outcome.usage_details or {}
            record.latency_ms = outcome.latency_ms
            record.extracted_at = datetime.now(UTC)
            record.validation = validation
            record.quality = quality
            record.extraction_status = (
                DatasetExtractionStatus.SUCCEEDED
                if validation.schema_valid and validation.evidence_valid
                else DatasetExtractionStatus.VALIDATION_FAILED
            )
            record.error_type = None
            record.error_message = None
            await self._run_consistency_checks(record)
            return record
        return record

    async def _run_consistency_checks(self, record: DatasetRecord) -> None:
        if self._consistency_runs <= 1 or record.annotation is None:
            return
        if self._repeat_high_risk_only and record.quality.difficulty != "difficult":
            return

        annotations = [record.annotation]
        for _ in range(1, self._consistency_runs):
            try:
                await self._rate_limiter.acquire()
                outcome = await self._extractor.extract(
                    record.cleaning_result,
                    fields=self._fields,
                )
            except Exception as error:
                record.consistency_warnings.append(
                    f"repeat_failed:{type(error).__name__}"
                )
                continue
            annotation = outcome.result.model_dump(mode="json")
            _, validation, _ = validate_annotation(
                annotation,
                cleaning_result=record.cleaning_result,
                published_field_codes={field.code for field in self._fields},
            )
            record.consistency_runs.append(
                {
                    "annotation": annotation,
                    "raw_model_output": outcome.raw_response,
                    "input_tokens": outcome.input_tokens,
                    "output_tokens": outcome.output_tokens,
                    "cache_read_tokens": outcome.cache_read_tokens,
                    "cache_write_tokens": outcome.cache_write_tokens,
                    "prompt_cache_hit_tokens": outcome.prompt_cache_hit_tokens,
                    "prompt_cache_miss_tokens": outcome.prompt_cache_miss_tokens,
                    "usage_details": outcome.usage_details or {},
                    "latency_ms": outcome.latency_ms,
                    "schema_valid": validation.schema_valid,
                    "evidence_valid": validation.evidence_valid,
                }
            )
            if validation.schema_valid and validation.evidence_valid:
                annotations.append(annotation)
        if len(annotations) > 1:
            record.consistency_score = _annotation_consistency(annotations)
            if record.consistency_score < 0.75:
                record.consistency_warnings.append("low_repeat_consistency")

    def _can_resume_success(self, record: DatasetRecord) -> bool:
        expected_fingerprint = build_extraction_fingerprint(
            content_hash=record.content_hash,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            route_config_version=self._extractor.route_config_version,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            normalizer_version=NORMALIZER_VERSION,
            extractor_version=self._extractor.extractor_version,
        )
        return (
            record.extraction_status == DatasetExtractionStatus.SUCCEEDED
            and record.extraction_fingerprint == expected_fingerprint
        )


class _RateLimiter:
    def __init__(self, requests_per_minute: float | None) -> None:
        if requests_per_minute is not None and requests_per_minute <= 0:
            raise ValueError("requests_per_minute 必须大于 0")
        self._interval = (
            60.0 / requests_per_minute if requests_per_minute is not None else 0
        )
        self._lock = asyncio.Lock()
        self._next_request_at = 0.0

    async def acquire(self) -> None:
        if self._interval == 0:
            return
        async with self._lock:
            now = monotonic()
            delay = self._next_request_at - now
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_request_at = max(now, self._next_request_at) + self._interval


def model_provider_from_url(base_url: str) -> str:
    return urlparse(base_url).hostname or "openai-compatible"


def _annotation_consistency(annotations: list[dict[str, object]]) -> float:
    primary = annotations[0]
    scores: list[float] = []
    for annotation in annotations[1:]:
        exact_fields = ("normalized_title", "field", "level")
        scores.extend(
            1.0 if _normalize_text(primary.get(field)) == _normalize_text(
                annotation.get(field)
            ) else 0.0
            for field in exact_fields
        )
        scores.append(
            jaccard_similarity(
                _skill_values(primary.get("skills")),
                _skill_values(annotation.get("skills")),
            )
        )
        scores.append(
            jaccard_similarity(
                _text_values(primary.get("responsibilities")),
                _text_values(annotation.get("responsibilities")),
            )
        )
    return round(sum(scores) / len(scores), 4) if scores else 1.0


def _skill_values(value: object) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {
        f"{normalize_ontology_name(str(item.get('name', '')))}:"
        f"{item.get('requirement_type', '')}"
        for item in value
        if isinstance(item, dict)
    }


def _text_values(value: object) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {
        _normalize_text(item.get("text"))
        for item in value
        if isinstance(item, dict) and item.get("text")
    }


def _normalize_text(value: object) -> str:
    return normalize_ontology_name(str(value or ""))


def assert_production_extractor_compatible(extractor: JobPostingExtractor) -> None:
    """Static/runtime guard documenting that production satisfies the protocol."""
    required = (
        "model_name",
        "prompt_version",
        "schema_version",
        "extractor_version",
        "extract",
    )
    missing = [name for name in required if not hasattr(extractor, name)]
    if missing:
        raise TypeError(f"生产抽取器缺少数据集协议成员: {', '.join(missing)}")


__all__ = [
    "DatasetBuilder",
    "ExtractionModel",
    "assert_production_extractor_compatible",
    "model_provider_from_url",
]

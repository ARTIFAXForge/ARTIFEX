from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    model_validator,
)

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.evaluation.dataset_io import append_jsonl, write_jsonl
from artifex.evaluation.dataset_models import DatasetRecord
from artifex.evaluation.dataset_quality import validate_annotation
from artifex.llm import (
    GRAPH_VERSION,
    RUNTIME_VERSION,
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    build_llm_model_settings,
    resolve_llm_profile,
)
from artifex.ontology import FieldCatalogEntry


FIELD_RELABEL_PROMPT_VERSION = "field-relabel/1.0.0"

_INSTRUCTIONS = """
你是岗位职业职能分类器，只修改 field 相关信息，不重新抽取其他字段。
field 表示这个岗位的人主要做什么，不表示公司行业、业务场景或使用的技术。
必须为 jobs 中的每个 record_id 返回一个结果，并从 available_fields 中选择一个 code。
结合岗位名称和定义，以核心职责及主要交付物为准。
技术词、行业词和平台词只能辅助判断。只有证据不足、多个岗位混杂或确实无匹配类别时才选 other_uncertain。
confidence 取 0 到 1。只输出结构化结果，不增加其他字段。
""".strip()


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldRelabelResult(_StrictModel):
    record_id: str
    field: Annotated[
        str,
        StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", min_length=1, max_length=64),
    ]
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_catalog(self, info: ValidationInfo) -> FieldRelabelResult:
        context = info.context if isinstance(info.context, dict) else {}
        raw_fields = context.get("field_codes")
        raw_record_ids = context.get("record_ids")
        fields = set(raw_fields) if raw_fields is not None else None
        record_ids = set(raw_record_ids) if raw_record_ids is not None else None
        if fields is not None and self.field not in fields:
            raise ValueError(f"field 不在候选目录中: {self.field}")
        if record_ids is not None and self.record_id not in record_ids:
            raise ValueError(f"record_id 不在输入中: {self.record_id}")
        return self


class FieldRelabelBatchResult(_StrictModel):
    items: Annotated[list[FieldRelabelResult], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_complete_batch(self, info: ValidationInfo) -> FieldRelabelBatchResult:
        context = info.context if isinstance(info.context, dict) else {}
        expected = context.get("record_ids")
        if expected is None:
            return self
        actual = [item.record_id for item in self.items]
        if len(actual) != len(set(actual)):
            raise ValueError("items 中的 record_id 不能重复")
        if set(actual) != set(expected):
            raise ValueError("items 必须完整覆盖输入 record_id")
        return self


@dataclass(frozen=True, slots=True)
class FieldRelabelOutcome:
    result: FieldRelabelResult
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    usage_details: dict[str, int]


class FieldClassifier(Protocol):
    model_name: str
    model_provider: str
    relabel_version: str

    async def classify_batch(
        self,
        records: list[DatasetRecord],
        fields: tuple[FieldCatalogEntry, ...],
    ) -> list[FieldRelabelOutcome]: ...


class LLMFieldClassifier:
    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        settings: Settings | LLMProfileSettings,
    ) -> None:
        llm_config = resolve_llm_profile(settings, "job_field_relabel")
        self.model_name = runtime.model_name
        self.model_provider = runtime.endpoint_hostname
        self.relabel_version = _field_relabel_version(
            runtime.output_strategy,
        )
        self._runtime = runtime
        self._retries = llm_config.max_retries
        self._model_settings = build_llm_model_settings(
            llm_config,
            temperature=0.0,
        )

    async def classify_batch(
        self,
        records: list[DatasetRecord],
        fields: tuple[FieldCatalogEntry, ...],
    ) -> list[FieldRelabelOutcome]:
        payload = _build_batch_payload(records, fields)
        record_ids = frozenset(record.record_id for record in records)
        usage_accumulator = LLMUsageAccumulator()
        started = perf_counter()
        result = await self._runtime.run(
            output_type=FieldRelabelBatchResult,
            instructions=_INSTRUCTIONS,
            prompt=(
                "请重新判断以下岗位的职业职能：\n"
                + json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            ),
            validation_context={
                "field_codes": frozenset(field.code for field in fields),
                "record_ids": record_ids,
            },
            retries=self._retries,
            model_settings=self._model_settings,
            usage=usage_accumulator,
        )
        usage = result.usage
        details = {
            key: int(value)
            for key, value in usage.details.items()
            if isinstance(value, (int, float))
        }
        latency_ms = round((perf_counter() - started) * 1000)
        items = {item.record_id: item for item in result.output.items}
        return [
            FieldRelabelOutcome(
                result=items[record.record_id],
                latency_ms=latency_ms,
                input_tokens=_share(usage.input_tokens, len(records), index),
                output_tokens=_share(usage.output_tokens, len(records), index),
                cache_read_tokens=_share(usage.cache_read_tokens, len(records), index),
                cache_write_tokens=_share(
                    usage.cache_write_tokens, len(records), index
                ),
                usage_details={
                    key: _share(value, len(records), index)
                    for key, value in details.items()
                },
            )
            for index, record in enumerate(records)
        ]


class _State(_StrictModel):
    record_id: str
    status: str
    model_name: str
    model_provider: str
    relabel_version: str = FIELD_RELABEL_PROMPT_VERSION
    relabeled_at: datetime
    field: str | None = None
    confidence: float | None = None
    evidence_segment_ids: list[str] = Field(default_factory=list)
    latency_ms: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usage_details: dict[str, int] = Field(default_factory=dict)
    error_type: str | None = None
    error_message: str | None = None


class FieldRelabelBuilder:
    def __init__(
        self,
        classifier: FieldClassifier,
        *,
        fields: tuple[FieldCatalogEntry, ...],
        concurrency: int,
        batch_size: int = 25,
        max_attempts: int = 2,
    ) -> None:
        if concurrency < 1 or batch_size < 1 or max_attempts < 1:
            raise ValueError("concurrency、batch_size 和 max_attempts 必须至少为 1")
        self._classifier = classifier
        self._fields = fields
        self._concurrency = concurrency
        self._batch_size = batch_size
        self._max_attempts = max_attempts
        self._write_lock = asyncio.Lock()

    async def build(
        self,
        records: list[DatasetRecord],
        output_dir: Path,
        *,
        resume: bool = True,
        target_record_ids: set[str] | None = None,
    ) -> list[DatasetRecord]:
        output_dir.mkdir(parents=True, exist_ok=True)
        state_path = output_dir / "field_relabel_state.jsonl"
        states = _read_states(state_path) if resume else {}
        semaphore = asyncio.Semaphore(self._concurrency)

        pending = [
            record
            for record in records
            if target_record_ids is None or record.record_id in target_record_ids
            if not self._can_resume_success(states.get(record.record_id))
        ]

        async def process(batch: list[DatasetRecord]) -> None:
            async with semaphore:
                batch_states = await self._classify_batch(batch)
                async with self._write_lock:
                    for state in batch_states:
                        states[state.record_id] = state
                        append_jsonl(state_path, state)

        batches = [
            pending[index : index + self._batch_size]
            for index in range(0, len(pending), self._batch_size)
        ]
        await asyncio.gather(*(process(batch) for batch in batches))
        updated = [
            _apply_state(record, states.get(record.record_id), self._fields)
            for record in records
        ]
        write_jsonl(output_dir / "records.jsonl", updated)
        return updated

    def _can_resume_success(self, state: _State | None) -> bool:
        return bool(
            state
            and state.status == "succeeded"
            and state.model_name == self._classifier.model_name
            and state.model_provider == self._classifier.model_provider
            and state.relabel_version == self._classifier.relabel_version
        )

    async def _classify_batch(self, records: list[DatasetRecord]) -> list[_State]:
        last_error: Exception | None = None
        for attempt in range(self._max_attempts):
            try:
                outcomes = await self._classifier.classify_batch(records, self._fields)
                return [
                    _State(
                        record_id=record.record_id,
                        status="succeeded",
                        model_name=self._classifier.model_name,
                        model_provider=self._classifier.model_provider,
                        relabel_version=self._classifier.relabel_version,
                        relabeled_at=datetime.now(UTC),
                        field=outcome.result.field,
                        confidence=outcome.result.confidence,
                        evidence_segment_ids=_supporting_evidence_ids(record),
                        latency_ms=outcome.latency_ms,
                        input_tokens=outcome.input_tokens,
                        output_tokens=outcome.output_tokens,
                        cache_read_tokens=outcome.cache_read_tokens,
                        cache_write_tokens=outcome.cache_write_tokens,
                        usage_details=outcome.usage_details,
                    )
                    for record, outcome in zip(records, outcomes, strict=True)
                ]
            except Exception as error:
                last_error = error
                if attempt + 1 < self._max_attempts:
                    await asyncio.sleep(min(2**attempt, 4))
        if last_error is None:
            raise RuntimeError("field relabel retry loop ended without an outcome")
        return [
            _State(
                record_id=record.record_id,
                status="failed",
                model_name=self._classifier.model_name,
                model_provider=self._classifier.model_provider,
                relabel_version=self._classifier.relabel_version,
                relabeled_at=datetime.now(UTC),
                error_type=type(last_error).__name__,
                error_message=str(last_error)[:1000],
            )
            for record in records
        ]


def _build_batch_payload(
    records: list[DatasetRecord],
    fields: tuple[FieldCatalogEntry, ...],
) -> dict[str, Any]:
    return {
        "available_fields": [
            {
                "code": field.code,
                "name": field.display_name,
                "description": field.description,
            }
            for field in fields
        ],
        "jobs": [
            {
                "record_id": record.record_id,
                "title": record.title[:180],
                "normalized_title": (record.annotation or {}).get("normalized_title"),
                "definition": str(
                    ((record.annotation or {}).get("definition") or {}).get("text", "")
                )[:180],
            }
            for record in records
        ],
    }


def _supporting_evidence_ids(record: DatasetRecord) -> list[str]:
    annotation = record.annotation or {}
    values = list(annotation.get("normalized_title_evidence_segment_ids") or [])
    values.extend(
        ((annotation.get("definition") or {}).get("evidence_segment_ids") or [])
    )
    unique = list(dict.fromkeys(values))
    if not unique:
        raise ValueError(f"{record.record_id} 没有可用于 field 判断的 evidence")
    return unique[:2]


def _share(total: int, count: int, index: int) -> int:
    quotient, remainder = divmod(total, count)
    return quotient + (1 if index < remainder else 0)


def _field_relabel_version(output_strategy: str) -> str:
    return (
        f"{FIELD_RELABEL_PROMPT_VERSION};"
        f"runtime={RUNTIME_VERSION};graph={GRAPH_VERSION};"
        f"output={output_strategy}"
    )


def _read_states(path: Path) -> dict[str, _State]:
    if not path.exists():
        return {}
    states: dict[str, _State] = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                state = _State.model_validate_json(line)
                states[state.record_id] = state
    return states


def _apply_state(
    source: DatasetRecord,
    state: _State | None,
    fields: tuple[FieldCatalogEntry, ...],
) -> DatasetRecord:
    record = source.model_copy(deep=True)
    if state is None or state.status != "succeeded" or record.annotation is None:
        return record
    annotation = dict(record.annotation)
    annotation["field"] = state.field
    annotation["field_confidence"] = state.confidence
    annotation["field_evidence_segment_ids"] = state.evidence_segment_ids
    _, validation, quality = validate_annotation(
        annotation,
        cleaning_result=record.cleaning_result,
        published_field_codes={field.code for field in fields},
    )
    if not validation.schema_valid or not validation.evidence_valid:
        raise ValueError(f"{record.record_id} field 重标后未通过契约校验")
    record.annotation = annotation
    record.field_catalog = [field.to_prompt_data() for field in fields]
    record.validation = validation
    record.quality = quality
    record.field_relabel_version = state.relabel_version
    record.field_relabel_model_name = state.model_name
    record.field_relabel_model_provider = state.model_provider
    record.field_relabel_at = state.relabeled_at
    record.field_relabel_latency_ms = state.latency_ms
    record.field_relabel_input_tokens = state.input_tokens
    record.field_relabel_output_tokens = state.output_tokens
    record.field_relabel_cache_read_tokens = state.cache_read_tokens
    record.field_relabel_cache_write_tokens = state.cache_write_tokens
    record.field_relabel_usage_details = state.usage_details
    return record


__all__ = [
    "FIELD_RELABEL_PROMPT_VERSION",
    "FieldClassifier",
    "FieldRelabelBuilder",
    "FieldRelabelBatchResult",
    "FieldRelabelOutcome",
    "FieldRelabelResult",
    "LLMFieldClassifier",
]

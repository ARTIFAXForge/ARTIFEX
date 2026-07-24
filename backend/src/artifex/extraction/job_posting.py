from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.models import Model

from artifex.cleaning import JobCleaningResult
from artifex.core.settings import Settings
from artifex.llm.prompts import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION as PROMPT_VERSION,
    render_job_posting_extraction_prompt,
)
from artifex.models.enums import (
    JobLevel,
    RequirementType,
    SkillCategory,
)
from artifex.ontology import FieldCatalogEntry, normalize_ontology_name


SCHEMA_VERSION = "1.2.0"
EXTRACTOR_VERSION = "llm-job-extractor/1.2.0"

_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)


Confidence = Annotated[float, Field(ge=0, le=1)]
EvidenceSegmentId = Annotated[
    str,
    StringConstraints(pattern=r"^seg_[A-Za-z0-9_-]+$"),
]
FieldCode = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", min_length=1, max_length=64),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupportedText(_StrictModel):
    text: Annotated[str, StringConstraints(min_length=1)]
    confidence: Confidence
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能包含重复值")
        return values


class ExtractedSkill(_StrictModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    category: SkillCategory
    requirement_type: RequirementType
    weight: Confidence
    confidence: Confidence
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能包含重复值")
        return values


class JobExtractionResult(_StrictModel):
    schema_version: Literal["1.2.0"]
    normalized_title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    normalized_title_confidence: Confidence
    normalized_title_evidence_segment_ids: Annotated[
        list[EvidenceSegmentId], Field(min_length=1)
    ]
    field: FieldCode
    field_confidence: Confidence
    field_evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]
    level: JobLevel
    level_confidence: Confidence
    level_evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]
    definition: SupportedText
    responsibilities: Annotated[list[SupportedText], Field(min_length=1)]
    skills: Annotated[list[ExtractedSkill], Field(min_length=1)]
    application_scenarios: list[SupportedText]
    overall_confidence: Confidence
    warnings: list[Annotated[str, StringConstraints(min_length=1)]]

    @field_validator(
        "normalized_title_evidence_segment_ids",
        "field_evidence_segment_ids",
        "level_evidence_segment_ids",
        "warnings",
    )
    @classmethod
    def validate_unique_values(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("列表不能包含重复值")
        return values

    @model_validator(mode="after")
    def validate_evidence_references(self, info: ValidationInfo) -> JobExtractionResult:
        context = info.context if isinstance(info.context, dict) else {}
        allowed = context.get("evidence_segment_ids")
        if allowed is None:
            return self

        unknown = self.evidence_segment_ids() - set(allowed)
        if unknown:
            values = ", ".join(sorted(unknown))
            raise ValueError(f"抽取结果引用了不存在的 evidence segment: {values}")
        return self

    @model_validator(mode="after")
    def validate_published_field(self, info: ValidationInfo) -> JobExtractionResult:
        context = info.context if isinstance(info.context, dict) else {}
        allowed = context.get("published_field_codes")
        if allowed is not None and self.field not in set(allowed):
            raise ValueError(f"field 不在已发布领域目录中: {self.field}")
        return self

    @model_validator(mode="after")
    def validate_unique_skills(self) -> JobExtractionResult:
        normalized_names = [
            normalize_ontology_name(skill.name) for skill in self.skills
        ]
        if len(normalized_names) != len(set(normalized_names)):
            raise ValueError("skills 不能包含重复的规范化技能名称")
        return self

    def evidence_segment_ids(self) -> set[str]:
        return {segment_id for segment_id, _ in self.evidence_references()}

    def evidence_references(self) -> list[tuple[str, float]]:
        references: list[tuple[str, float]] = []

        def append(segment_ids: list[str], confidence: float) -> None:
            references.extend((segment_id, confidence) for segment_id in segment_ids)

        append(
            self.normalized_title_evidence_segment_ids,
            self.normalized_title_confidence,
        )
        append(self.field_evidence_segment_ids, self.field_confidence)
        append(self.level_evidence_segment_ids, self.level_confidence)
        append(self.definition.evidence_segment_ids, self.definition.confidence)
        for item in self.responsibilities:
            append(item.evidence_segment_ids, item.confidence)
        for item in self.skills:
            append(item.evidence_segment_ids, item.confidence)
        for item in self.application_scenarios:
            append(item.evidence_segment_ids, item.confidence)
        return references


@dataclass(frozen=True, slots=True)
class ExtractionDependencies:
    evidence_segment_ids: frozenset[str]
    published_field_codes: frozenset[str]


@dataclass(frozen=True, slots=True)
class JobExtractionOutcome:
    result: JobExtractionResult
    raw_response: dict[str, Any]
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0
    usage_details: dict[str, int] | None = None


class JobExtractionError(RuntimeError):
    """Raised when an LLM extraction cannot produce a valid contract result."""


class JobPostingExtractor:
    def __init__(self, model: Model, settings: Settings) -> None:
        self.model_name = settings.llm_model
        self.prompt_version = PROMPT_VERSION
        self.schema_version = SCHEMA_VERSION
        self.extractor_version = EXTRACTOR_VERSION
        model_settings: dict[str, Any] = {
            "temperature": settings.llm_temperature,
        }
        if settings.llm_thinking_enabled is not None:
            if "dashscope.aliyuncs.com" in settings.llm_base_url:
                model_settings["extra_body"] = {
                    "enable_thinking": settings.llm_thinking_enabled,
                }
            else:
                model_settings["extra_body"] = {
                    "thinking": {
                        "type": (
                            "enabled"
                            if settings.llm_thinking_enabled
                            else "disabled"
                        ),
                    }
                }
        self._agent = Agent[ExtractionDependencies, JobExtractionResult](
            model,
            output_type=JobExtractionResult,
            instructions=JOB_POSTING_EXTRACTION_INSTRUCTIONS,
            deps_type=ExtractionDependencies,
            validation_context=self._validation_context,
            retries=settings.llm_max_retries,
            model_settings=model_settings,
        )

    @staticmethod
    def _validation_context(
        context: RunContext[ExtractionDependencies],
    ) -> dict[str, frozenset[str]]:
        return {
            "evidence_segment_ids": context.deps.evidence_segment_ids,
            "published_field_codes": context.deps.published_field_codes,
        }

    async def extract(
        self,
        cleaning_result: dict[str, Any],
        *,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> JobExtractionOutcome:
        if not fields:
            raise JobExtractionError("没有可用于岗位抽取的已发布领域")
        try:
            document = _CLEANING_RESULT_ADAPTER.validate_python(cleaning_result)
        except Exception as error:
            raise JobExtractionError("持久化的岗位清洗结果不符合契约") from error

        prompt_payload = {
            "schema_version": SCHEMA_VERSION,
            "available_fields": [field.to_prompt_data() for field in fields],
            "job_posting": {
                "cleaning_schema_version": document.schema_version,
                "normalized_title": document.normalized_title,
                "segments": [
                    {
                        "segment_id": segment.segment_id,
                        "kind": str(segment.kind),
                        "text": segment.text,
                    }
                    for segment in document.segments
                ],
            },
        }
        dependencies = ExtractionDependencies(
            evidence_segment_ids=frozenset(
                segment.segment_id for segment in document.segments
            ),
            published_field_codes=frozenset(field.code for field in fields),
        )
        started_at = perf_counter()
        try:
            run_result = await self._agent.run(
                render_job_posting_extraction_prompt(prompt_payload),
                deps=dependencies,
            )
        except Exception as error:
            raise JobExtractionError(
                f"LLM 岗位抽取失败：{type(error).__name__}: {error}"
            ) from error

        latency_ms = round((perf_counter() - started_at) * 1000)
        raw_response = ModelMessagesTypeAdapter.dump_python(
            [run_result.response], mode="json"
        )[0]
        usage = run_result.usage
        usage_details = {
            key: int(value)
            for key, value in usage.details.items()
            if isinstance(value, (int, float))
        }
        prompt_cache_hit_tokens = int(
            usage_details.get("prompt_cache_hit_tokens", usage.cache_read_tokens)
        )
        prompt_cache_miss_tokens = int(
            usage_details.get(
                "prompt_cache_miss_tokens",
                max(usage.input_tokens - prompt_cache_hit_tokens, 0),
            )
        )
        return JobExtractionOutcome(
            result=run_result.output,
            raw_response=raw_response,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=latency_ms,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            prompt_cache_hit_tokens=prompt_cache_hit_tokens,
            prompt_cache_miss_tokens=prompt_cache_miss_tokens,
            usage_details=usage_details,
        )


def build_extraction_fingerprint(
    *,
    content_hash: str,
    model_name: str,
    prompt_version: str,
    schema_version: str,
    extractor_version: str,
) -> str:
    """Build the stable cache key shared by production and dataset extraction."""
    value = "\x1f".join(
        (
            content_hash,
            model_name,
            prompt_version,
            schema_version,
            extractor_version,
        )
    ).encode("utf-8")
    return sha256(value).hexdigest()


__all__ = [
    "EXTRACTOR_VERSION",
    "PROMPT_VERSION",
    "SCHEMA_VERSION",
    "ExtractedSkill",
    "JobExtractionError",
    "JobExtractionOutcome",
    "JobExtractionResult",
    "FieldCode",
    "JobLevel",
    "JobPostingExtractor",
    "RequirementType",
    "SkillCategory",
    "SupportedText",
    "build_extraction_fingerprint",
]

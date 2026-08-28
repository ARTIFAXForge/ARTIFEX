from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import re
from time import perf_counter
from typing import Annotated, Any, Literal
import unicodedata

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

from artifex.cleaning import JobCleaningResult
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.llm import (
    GRAPH_VERSION,
    RUNTIME_VERSION,
    StructuredLLMRuntime,
    StructuredOutputRetry,
)
from artifex.llm.model import build_llm_model_settings, resolve_llm_profile
from artifex.llm.prompts import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION as PROMPT_VERSION,
    JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS,
    render_job_posting_extraction_prompt,
)
from artifex.extraction.limits import (
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_IDENTIFIER_CHARS,
    MAX_EXTRACTION_RESPONSIBILITIES,
    MAX_EXTRACTION_SCENARIOS,
    MAX_EXTRACTION_SKILL_NAME_CHARS,
    MAX_EXTRACTION_SKILLS,
    MAX_EXTRACTION_TEXT_CHARS,
    MAX_EXTRACTION_TITLE_CHARS,
    MAX_EXTRACTION_WARNING_CHARS,
    MAX_EXTRACTION_WARNINGS,
)
from artifex.models.enums import (
    JobLevel,
    RequirementType,
    SkillCategory,
)
from artifex.ontology import (
    FieldCatalogEntry,
    canonicalize_skill_concept_name,
    normalize_ontology_name,
)


SCHEMA_VERSION = "1.3.0"
EXTRACTOR_VERSION = "llm-job-extractor/1.6.0"
_MAX_OUTPUT_TOKENS = 4096

_TRAIT_NAME_SUFFIXES = (
    "能力",
    "意识",
    "思维",
    "素养",
    "精神",
    "态度",
    "力",
    "心",
)
_TRAIT_QUALITY_TERMS = tuple(
    sorted(
        (
            "非常强",
            "比较强",
            "较强",
            "很强",
            "强",
            "非常好",
            "比较好",
            "较好",
            "很好",
            "良好",
            "优秀",
            "突出",
            "出色",
            "较高",
            "很高",
            "高",
        ),
        key=len,
        reverse=True,
    )
)
_TRAIT_QUALITY_PATTERN = "|".join(re.escape(term) for term in _TRAIT_QUALITY_TERMS)
_QUALIFIED_TRAIT_PREFIX = re.compile(
    rf"^(?:(?:具备|具有|拥有))?(?:{_TRAIT_QUALITY_PATTERN})的?(?P<base>.+)$"
)
_TRAIT_WRAPPER_PREFIX = re.compile(r"^(?:具备|具有|拥有)(?P<base>.+)$")
_QUALIFIED_TRAIT_SUFFIX = re.compile(rf"^(?P<base>.+?)(?:{_TRAIT_QUALITY_PATTERN})$")
_CANONICAL_SOFT_SKILL_NAMES = {
    "上进心": "进取心",
    "有上进心": "进取心",
    "有进取心": "进取心",
}

_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)


Confidence = Annotated[float, Field(ge=0, le=1)]
EvidenceSegmentId = Annotated[
    str,
    StringConstraints(
        pattern=r"^seg_[A-Za-z0-9_-]+$",
        max_length=MAX_EXTRACTION_IDENTIFIER_CHARS,
    ),
]
FieldCode = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", min_length=1, max_length=64),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupportedText(_StrictModel):
    text: Annotated[
        str,
        StringConstraints(min_length=1, max_length=MAX_EXTRACTION_TEXT_CHARS),
    ]
    confidence: Confidence
    evidence_segment_ids: Annotated[
        list[EvidenceSegmentId],
        Field(min_length=1, max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES),
    ]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            duplicates = list(
                dict.fromkeys(value for value in values if values.count(value) > 1)
            )
            raise ValueError(
                "evidence_segment_ids 不能包含重复值: " + ", ".join(duplicates)
            )
        return values


class ExtractedSkill(_StrictModel):
    name: Annotated[
        str,
        StringConstraints(min_length=1, max_length=MAX_EXTRACTION_SKILL_NAME_CHARS),
    ]
    category: SkillCategory
    requirement_type: RequirementType
    weight: Confidence
    confidence: Confidence
    evidence_segment_ids: Annotated[
        list[EvidenceSegmentId],
        Field(min_length=1, max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES),
    ]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            duplicates = list(
                dict.fromkeys(value for value in values if values.count(value) > 1)
            )
            raise ValueError(
                "evidence_segment_ids 不能包含重复值: " + ", ".join(duplicates)
            )
        return values


def canonicalize_extracted_skill_name(value: str) -> str:
    """Return a reusable skill concept name for a model-extracted mention.

    The deterministic rules intentionally cover only evaluative wrappers around
    trait-like noun phrases.  They must not strip scope-bearing prefixes from
    technical concepts such as ``强化学习`` or ``Python数据分析``.
    """
    canonical = re.sub(
        r"\s+",
        " ",
        unicodedata.normalize("NFKC", value),
    ).strip()

    for _ in range(2):
        stripped = _strip_trait_quality(canonical)
        if stripped == canonical:
            break
        canonical = stripped

    normalized = normalize_ontology_name(canonical)
    canonical = _CANONICAL_SOFT_SKILL_NAMES.get(normalized, canonical)
    return canonicalize_skill_concept_name(canonical)


def _strip_trait_quality(value: str) -> str:
    for pattern in (
        _QUALIFIED_TRAIT_PREFIX,
        _TRAIT_WRAPPER_PREFIX,
        _QUALIFIED_TRAIT_SUFFIX,
    ):
        match = pattern.fullmatch(value)
        if match is None:
            continue
        base = match.group("base").strip()
        compact = re.sub(r"\s+", "", base)
        if len(compact) >= 3 and compact.endswith(_TRAIT_NAME_SUFFIXES):
            return base
    return value


def _canonicalize_extracted_skills(
    result: JobExtractionResult,
) -> JobExtractionResult:
    canonical_by_name: dict[str, ExtractedSkill] = {}
    ordered_names: list[str] = []
    for skill in result.skills:
        canonical_name = canonicalize_extracted_skill_name(skill.name)
        normalized_name = normalize_ontology_name(canonical_name)
        canonical_skill = skill.model_copy(update={"name": canonical_name})
        existing = canonical_by_name.get(normalized_name)
        if existing is None:
            canonical_by_name[normalized_name] = canonical_skill
            ordered_names.append(normalized_name)
            continue
        if existing.category != canonical_skill.category:
            raise StructuredOutputRetry(
                "规范化后的同名技能 category 不一致: "
                f"{canonical_name} ({existing.category} / {canonical_skill.category})"
            )
        evidence_segment_ids = list(
            dict.fromkeys(
                [
                    *existing.evidence_segment_ids,
                    *canonical_skill.evidence_segment_ids,
                ]
            )
        )
        requirement_type = (
            RequirementType.REQUIRED
            if RequirementType.REQUIRED
            in {existing.requirement_type, canonical_skill.requirement_type}
            else RequirementType.PREFERRED
        )
        canonical_by_name[normalized_name] = existing.model_copy(
            update={
                "requirement_type": requirement_type,
                "weight": max(existing.weight, canonical_skill.weight),
                "confidence": max(
                    existing.confidence,
                    canonical_skill.confidence,
                ),
                "evidence_segment_ids": evidence_segment_ids,
            }
        )
    return result.model_copy(
        update={
            "skills": [canonical_by_name[name] for name in ordered_names],
        }
    )


def _dedupe_string_values(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    seen: set[str] = set()
    deduplicated: list[Any] = []
    for item in value:
        if isinstance(item, str):
            if item in seen:
                continue
            seen.add(item)
        deduplicated.append(item)
    return deduplicated


def _dedupe_evidence_ids(container: Any) -> None:
    if isinstance(container, dict) and "evidence_segment_ids" in container:
        container["evidence_segment_ids"] = _dedupe_string_values(
            container["evidence_segment_ids"]
        )


def _validated_mergeable_skill(
    value: Any,
) -> tuple[str, SkillCategory, RequirementType] | None:
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    evidence_segment_ids = value.get("evidence_segment_ids")
    weight = value.get("weight")
    confidence = value.get("confidence")
    if (
        not isinstance(name, str)
        or not normalize_ontology_name(name)
        or not isinstance(evidence_segment_ids, list)
        or not evidence_segment_ids
        or not all(isinstance(item, str) for item in evidence_segment_ids)
        or not isinstance(weight, (int, float))
        or isinstance(weight, bool)
        or not 0 <= weight <= 1
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not 0 <= confidence <= 1
    ):
        return None
    try:
        category = SkillCategory(value.get("category"))
        requirement_type = RequirementType(value.get("requirement_type"))
    except (TypeError, ValueError):
        return None
    return normalize_ontology_name(name), category, requirement_type


def _repair_safe_contract_duplicates(value: Any) -> Any:
    """Repair only duplicate values whose merge has one deterministic answer.

    Invalid types, unknown evidence references, and category conflicts remain in
    the payload so normal contract validation can reject and regenerate them.
    """

    if not isinstance(value, dict):
        return value
    repaired = deepcopy(value)

    for key in (
        "normalized_title_evidence_segment_ids",
        "field_evidence_segment_ids",
        "level_evidence_segment_ids",
        "warnings",
    ):
        if key in repaired:
            repaired[key] = _dedupe_string_values(repaired[key])

    _dedupe_evidence_ids(repaired.get("definition"))
    for collection_name in (
        "responsibilities",
        "skills",
        "application_scenarios",
    ):
        collection = repaired.get(collection_name)
        if isinstance(collection, list):
            for item in collection:
                _dedupe_evidence_ids(item)

    skills = repaired.get("skills")
    if not isinstance(skills, list):
        return repaired

    merged_skills: list[Any] = []
    first_index_by_name: dict[str, int] = {}
    metadata_by_name: dict[str, tuple[SkillCategory, RequirementType]] = {}
    for skill in skills:
        metadata = _validated_mergeable_skill(skill)
        if metadata is None:
            merged_skills.append(skill)
            continue
        normalized_name, category, requirement_type = metadata
        existing_index = first_index_by_name.get(normalized_name)
        if existing_index is None:
            first_index_by_name[normalized_name] = len(merged_skills)
            metadata_by_name[normalized_name] = (category, requirement_type)
            merged_skills.append(skill)
            continue

        existing_category, existing_requirement_type = metadata_by_name[normalized_name]
        if existing_category != category:
            merged_skills.append(skill)
            continue

        existing = merged_skills[existing_index]
        if not isinstance(existing, dict):
            merged_skills.append(skill)
            continue
        existing["requirement_type"] = (
            RequirementType.REQUIRED.value
            if RequirementType.REQUIRED in {existing_requirement_type, requirement_type}
            else RequirementType.PREFERRED.value
        )
        existing["weight"] = max(existing["weight"], skill["weight"])
        existing["confidence"] = max(
            existing["confidence"],
            skill["confidence"],
        )
        existing["evidence_segment_ids"] = _dedupe_string_values(
            [
                *existing["evidence_segment_ids"],
                *skill["evidence_segment_ids"],
            ]
        )
        metadata_by_name[normalized_name] = (
            existing_category,
            RequirementType(existing["requirement_type"]),
        )

    repaired["skills"] = merged_skills
    return repaired


class JobExtractionResult(_StrictModel):
    schema_version: Literal["1.3.0"]
    normalized_title: Annotated[
        str,
        StringConstraints(min_length=1, max_length=MAX_EXTRACTION_TITLE_CHARS),
    ]
    normalized_title_confidence: Confidence
    normalized_title_evidence_segment_ids: Annotated[
        list[EvidenceSegmentId],
        Field(min_length=1, max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES),
    ]
    field: FieldCode
    field_confidence: Confidence
    field_evidence_segment_ids: Annotated[
        list[EvidenceSegmentId],
        Field(min_length=1, max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES),
    ]
    level: JobLevel
    level_confidence: Confidence
    level_evidence_segment_ids: Annotated[
        list[EvidenceSegmentId],
        Field(min_length=1, max_length=MAX_EXTRACTION_EVIDENCE_REFERENCES),
    ]
    definition: SupportedText
    responsibilities: Annotated[
        list[SupportedText],
        Field(min_length=1, max_length=MAX_EXTRACTION_RESPONSIBILITIES),
    ]
    skills: Annotated[
        list[ExtractedSkill],
        Field(min_length=1, max_length=MAX_EXTRACTION_SKILLS),
    ]
    application_scenarios: Annotated[
        list[SupportedText],
        Field(max_length=MAX_EXTRACTION_SCENARIOS),
    ]
    overall_confidence: Confidence
    warnings: Annotated[
        list[
            Annotated[
                str,
                StringConstraints(
                    min_length=1,
                    max_length=MAX_EXTRACTION_WARNING_CHARS,
                ),
            ]
        ],
        Field(max_length=MAX_EXTRACTION_WARNINGS),
    ]

    @model_validator(mode="before")
    @classmethod
    def repair_safe_contract_duplicates(cls, value: Any) -> Any:
        return _repair_safe_contract_duplicates(value)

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
            duplicates = list(
                dict.fromkeys(
                    skill.name
                    for skill, normalized_name in zip(
                        self.skills,
                        normalized_names,
                        strict=True,
                    )
                    if normalized_names.count(normalized_name) > 1
                )
            )
            raise ValueError(
                "skills 不能包含重复的规范化技能名称: " + ", ".join(duplicates)
            )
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
    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        settings: Settings | LLMProfileSettings,
        *,
        prompt_instructions: str | None = None,
        prompt_version: str | None = None,
    ) -> None:
        llm_config = resolve_llm_profile(settings, "job_extraction")
        self.model_name = runtime.model_name
        self.runtime_provider = runtime.provider
        self.endpoint_hostname = runtime.endpoint_hostname
        self.route_config_version = runtime.route_config_version
        self.output_strategy = runtime.output_strategy
        self.runtime_version = RUNTIME_VERSION
        self.graph_version = GRAPH_VERSION
        self.prompt_version = prompt_version or PROMPT_VERSION
        self.schema_version = SCHEMA_VERSION
        self.extractor_version = EXTRACTOR_VERSION
        self._runtime = runtime
        self._prompt_instructions = (
            prompt_instructions or JOB_POSTING_EXTRACTION_INSTRUCTIONS
        )
        self._model_settings = build_llm_model_settings(llm_config)
        configured_max_tokens = self._model_settings.get("max_tokens")
        request_max_tokens = (
            configured_max_tokens
            if isinstance(configured_max_tokens, int)
            and not isinstance(configured_max_tokens, bool)
            else llm_config.max_output_tokens or _MAX_OUTPUT_TOKENS
        )
        self._model_settings["max_tokens"] = min(
            request_max_tokens,
            _MAX_OUTPUT_TOKENS,
        )
        self._retries = llm_config.max_retries
        self._run_timeout_seconds = llm_config.timeout_seconds * max(
            llm_config.max_retries + 1,
            1,
        )

    @staticmethod
    def _validation_context(
        dependencies: ExtractionDependencies,
    ) -> dict[str, frozenset[str]]:
        return {
            "evidence_segment_ids": dependencies.evidence_segment_ids,
            "published_field_codes": dependencies.published_field_codes,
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
            async with asyncio.timeout(self._run_timeout_seconds):
                run_result = await self._runtime.run(
                    output_type=JobExtractionResult,
                    instructions=self._prompt_instructions,
                    prompt=render_job_posting_extraction_prompt(prompt_payload),
                    validation_context=self._validation_context(dependencies),
                    output_validator=_canonicalize_extracted_skills,
                    regeneration_instructions=(
                        JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS
                    ),
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
        except TimeoutError as error:
            raise JobExtractionError(
                f"LLM 岗位抽取超时：完整调用超过 {self._run_timeout_seconds:g} 秒"
            ) from error
        except Exception as error:
            raise JobExtractionError(
                f"LLM 岗位抽取失败：{type(error).__name__}: {error}"
            ) from error

        latency_ms = round((perf_counter() - started_at) * 1000)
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
            raw_response=run_result.raw_response,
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
    runtime_provider: str,
    endpoint_hostname: str,
    output_strategy: str,
    runtime_version: str,
    graph_version: str,
    prompt_version: str,
    schema_version: str,
    normalizer_version: str,
    extractor_version: str,
    route_config_version: str | None = None,
) -> str:
    """Build the stable cache key shared by production and dataset extraction."""
    value = "\x1f".join(
        (
            content_hash,
            model_name,
            runtime_provider,
            endpoint_hostname,
            route_config_version or "",
            output_strategy,
            runtime_version,
            graph_version,
            prompt_version,
            schema_version,
            normalizer_version,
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
    "canonicalize_extracted_skill_name",
]

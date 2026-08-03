from __future__ import annotations

import asyncio
from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.models import Model

from artifex.cleaning.resume import ResumeCleaningResult
from artifex.core.settings import Settings
from artifex.llm.model import build_llm_model_settings
from artifex.llm.prompts.resume_extraction import (
    RESUME_EXTRACTION_INSTRUCTIONS,
    RESUME_EXTRACTION_PROMPT_VERSION,
    render_resume_extraction_prompt,
)
from artifex.ontology.resume_skill import normalize_resume_skill_name


RESUME_SCHEMA_VERSION = "1.0.0"
RESUME_EXTRACTOR_VERSION = "llm-resume-extractor/1.0.0"
Confidence = Annotated[float, Field(ge=0, le=1)]
EvidenceSegmentId = Annotated[
    str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResumeExtractedSkill(_StrictModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    category: Annotated[str | None, StringConstraints(max_length=100)] = None
    level: Annotated[str | None, StringConstraints(max_length=30)] = None
    experience_months: Annotated[int | None, Field(ge=0)] = None
    confidence: Confidence
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def unique_evidence(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能重复")
        return values


class ResumeExtractionResult(_StrictModel):
    schema_version: Literal["1.0.0"]
    education: list[dict[str, Any]]
    work_experience_years: Annotated[float, Field(ge=0)]
    work_experiences: list[dict[str, Any]]
    project_experiences: list[dict[str, Any]]
    skills: list[ResumeExtractedSkill]
    overall_confidence: Confidence
    warnings: list[Annotated[str, StringConstraints(min_length=1)]]

    @model_validator(mode="after")
    def validate_unique_skills(self) -> ResumeExtractionResult:
        names = [normalize_resume_skill_name(skill.name) for skill in self.skills]
        if len(names) != len(set(names)):
            raise ValueError("skills 不能包含重复的规范化技能名")
        return self

    @model_validator(mode="after")
    def validate_evidence(self, info: ValidationInfo) -> ResumeExtractionResult:
        context = info.context if isinstance(info.context, dict) else {}
        allowed = context.get("evidence_segment_ids")
        if allowed is None:
            return self
        referenced = {
            segment_id
            for skill in self.skills
            for segment_id in skill.evidence_segment_ids
        }
        unknown = referenced - set(allowed)
        if unknown:
            raise ValueError(
                "抽取结果引用了不存在的证据段: " + ", ".join(sorted(unknown))
            )
        return self


@dataclass(frozen=True, slots=True)
class ResumeExtractionDependencies:
    evidence_segment_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class ResumeExtractionOutcome:
    result: ResumeExtractionResult
    raw_response: dict[str, Any]
    input_tokens: int
    output_tokens: int
    latency_ms: int


class ResumeExtractionError(RuntimeError):
    pass


class ResumeExtractor:
    def __init__(self, model: Model, settings: Settings) -> None:
        self.model_name = settings.llm_model
        self.prompt_version = RESUME_EXTRACTION_PROMPT_VERSION
        self.schema_version = RESUME_SCHEMA_VERSION
        self.extractor_version = RESUME_EXTRACTOR_VERSION
        self._timeout_seconds = settings.llm_timeout_seconds * max(
            settings.llm_max_retries + 1, 1
        )
        self._agent = Agent[ResumeExtractionDependencies, ResumeExtractionResult](
            model,
            output_type=ResumeExtractionResult,
            instructions=RESUME_EXTRACTION_INSTRUCTIONS,
            deps_type=ResumeExtractionDependencies,
            validation_context=self._validation_context,
            retries=settings.llm_max_retries,
            model_settings=build_llm_model_settings(settings),
        )

    @staticmethod
    def _validation_context(
        context: RunContext[ResumeExtractionDependencies],
    ) -> dict[str, frozenset[str]]:
        return {"evidence_segment_ids": context.deps.evidence_segment_ids}

    async def extract(
        self, cleaning_result: ResumeCleaningResult
    ) -> ResumeExtractionOutcome:
        payload = {
            "schema_version": RESUME_SCHEMA_VERSION,
            "resume": {
                "cleaning_schema_version": cleaning_result.schema_version,
                "segments": [segment.model_dump(mode="json") for segment in cleaning_result.segments],
            },
        }
        dependencies = ResumeExtractionDependencies(
            evidence_segment_ids=frozenset(
                segment.segment_id for segment in cleaning_result.segments
            )
        )
        started_at = perf_counter()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                run = await self._agent.run(
                    render_resume_extraction_prompt(payload), deps=dependencies
                )
        except Exception as error:
            raise ResumeExtractionError(
                f"LLM 简历抽取失败：{type(error).__name__}: {error}"
            ) from error
        latency_ms = round((perf_counter() - started_at) * 1000)
        raw_response = ModelMessagesTypeAdapter.dump_python(
            [run.response], mode="json"
        )[0]
        return ResumeExtractionOutcome(
            result=run.output,
            raw_response=raw_response,
            input_tokens=run.usage.input_tokens,
            output_tokens=run.usage.output_tokens,
            latency_ms=latency_ms,
        )


def build_resume_extraction_fingerprint(
    *,
    content_hash: str,
    model_name: str,
    prompt_version: str,
    schema_version: str,
    extractor_version: str,
) -> str:
    value = "\x1f".join(
        (content_hash, model_name, prompt_version, schema_version, extractor_version)
    )
    return sha256(value.encode("utf-8")).hexdigest()


__all__ = [
    "RESUME_EXTRACTOR_VERSION",
    "RESUME_SCHEMA_VERSION",
    "ResumeExtractedSkill",
    "ResumeExtractionError",
    "ResumeExtractionOutcome",
    "ResumeExtractionResult",
    "ResumeExtractor",
    "build_resume_extraction_fingerprint",
]

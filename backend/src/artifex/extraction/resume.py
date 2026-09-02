from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import re
from time import perf_counter
from typing import Annotated, Any, Literal, Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from artifex.cleaning.resume import ResumeCleaningResult, ResumeSection
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.extraction.candidate_evidence import (
    CapabilityClaimDraft,
    CandidateEvidenceProfile,
    ExperienceEpisodeDraft,
    build_candidate_evidence_profile,
)
from artifex.llm import GRAPH_VERSION, RUNTIME_VERSION, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings, resolve_llm_profile
from artifex.llm.prompts.resume_extraction import (
    RESUME_EXTRACTION_INSTRUCTIONS,
    RESUME_EXTRACTION_PROMPT_VERSION,
    render_resume_extraction_prompt,
)
from artifex.llm.prompts.resume_extraction_v2 import (
    RESUME_EXTRACTION_INSTRUCTIONS_V2,
    RESUME_EXTRACTION_PROMPT_VERSION_V2,
    render_resume_extraction_prompt_v2,
)
from artifex.models.enums import SkillCategory
from artifex.extraction.resume_v2 import (
    RESUME_EXTRACTION_PIPELINE_VERSION,
    calculate_eligible_experience_months,
)
from artifex.ontology.resume_skill import (
    ResumeSkillCandidate,
    calculate_discovered_skill_confidence,
    calculate_resume_skill_confidence,
    normalize_resume_skill_name,
    resolution_status_for_confidence,
)


RESUME_SCHEMA_VERSION = "1.0.0"
RESUME_EXTRACTOR_VERSION = "llm-resume-experience-evidence/3.0.0"
Confidence = Annotated[float, Field(ge=0, le=1)]
EvidenceSegmentId = Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
MentionStatus = Literal[
    "mastered", "used", "familiar", "planned", "negated", "ambiguous"
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResumeSkillDecision(_StrictModel):
    candidate_skill_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    mention_status: MentionStatus
    level: Annotated[str | None, StringConstraints(max_length=30)] = None
    experience_months: Annotated[int | None, Field(ge=0)] = None
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(default_factory=list)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def unique_evidence(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能重复")
        return values

    @model_validator(mode="after")
    def validate_candidate_evidence(self, info: ValidationInfo) -> ResumeSkillDecision:
        context = info.context if isinstance(info.context, dict) else {}
        candidates = context.get("skill_candidates")
        if candidates is None:
            return self
        candidate = candidates.get(self.candidate_skill_id)
        if candidate is None:
            raise ValueError("技能判断引用了候选集合外的 candidate_skill_id")
        unknown = set(self.evidence_segment_ids) - set(candidate.evidence_segment_ids)
        if unknown:
            raise ValueError("技能判断引用了该候选未召回的证据段")
        if (
            self.mention_status in {"mastered", "used", "familiar"}
            and not self.evidence_segment_ids
        ):
            raise ValueError("确认具备的技能必须提供证据段")
        return self


class ResumeDiscoveredSkill(_StrictModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    category: SkillCategory | None = None
    mention_status: Literal["mastered", "used", "familiar"]
    level: Annotated[str | None, StringConstraints(max_length=30)] = None
    experience_months: Annotated[int | None, Field(ge=0)] = None
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def unique_evidence(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能重复")
        return values

    @model_validator(mode="after")
    def validate_evidence(self, info: ValidationInfo) -> ResumeDiscoveredSkill:
        context = info.context if isinstance(info.context, dict) else {}
        valid_ids = context.get("evidence_segment_ids")
        if valid_ids is not None and not set(self.evidence_segment_ids) <= set(
            valid_ids
        ):
            raise ValueError("新技能引用了简历清洗结果之外的证据段")
        return self


class ResumeLLMExtractionResult(_StrictModel):
    schema_version: Literal["1.0.0"]
    education: list[dict[str, Any]]
    work_experiences: list[dict[str, Any]]
    project_experiences: list[dict[str, Any]]
    experience_episodes: list[ExperienceEpisodeDraft] = Field(default_factory=list)
    capability_claims: list[CapabilityClaimDraft] = Field(default_factory=list)
    skill_decisions: list[ResumeSkillDecision]
    discovered_skills: list[ResumeDiscoveredSkill]
    warnings: list[Annotated[str, StringConstraints(min_length=1)]]

    @model_validator(mode="after")
    def validate_candidate_coverage(
        self, info: ValidationInfo
    ) -> ResumeLLMExtractionResult:
        ids = [decision.candidate_skill_id for decision in self.skill_decisions]
        if len(ids) != len(set(ids)):
            raise ValueError("skill_decisions 不能包含重复候选")
        context = info.context if isinstance(info.context, dict) else {}
        candidates = context.get("skill_candidates")
        if candidates is not None and set(ids) != set(candidates):
            raise ValueError("LLM 必须逐一判断全部候选技能，且不能增加候选")
        # Duplicate discovered skills and repeats of recalled candidates are
        # redundant model output, not extraction failures. Keep the first
        # occurrence so one harmless duplicate cannot invalidate the whole
        # structured response.
        normalized_discovered: list[str] = []
        filtered_discovered: list[ResumeDiscoveredSkill] = []
        candidate_names = {
            normalize_resume_skill_name(candidate.skill_name)
            for candidate in (candidates or {}).values()
        }
        for skill in self.discovered_skills:
            normalized = normalize_resume_skill_name(skill.name)
            if not normalized or normalized in candidate_names or normalized in normalized_discovered:
                continue
            normalized_discovered.append(normalized)
            filtered_discovered.append(skill)
        self.discovered_skills = filtered_discovered
        episode_by_key = {
            episode.episode_key: episode for episode in self.experience_episodes
        }
        if len(episode_by_key) != len(self.experience_episodes):
            raise ValueError("experience_episodes 不能包含重复 episode_key")
        # Claims referencing a missing episode (or evidence outside their
        # episode) are redundant model noise, not extraction failures.  Drop
        # them so one invalid claim cannot invalidate the whole structured
        # response; downstream evidence profiles only consume valid claims.
        filtered_claims: list[CapabilityClaimDraft] = []
        for claim in self.capability_claims:
            episode = episode_by_key.get(claim.episode_key)
            if episode is None:
                continue
            if not set(claim.evidence_segment_ids) <= set(episode.evidence_segment_ids):
                continue
            filtered_claims.append(claim)
        self.capability_claims = filtered_claims
        return self


class ResumeExtractedSkill(_StrictModel):
    resume_skill_id: str | None
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    category: Annotated[str | None, StringConstraints(max_length=100)] = None
    level: Annotated[str | None, StringConstraints(max_length=30)] = None
    experience_months: Annotated[int | None, Field(ge=0)] = None
    confidence: Confidence
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]
    resolution_status: Literal["resolved", "needs_review", "unresolved", "ambiguous"]
    resolution_method: (
        Literal[
            "exact_name",
            "alias",
            "normalized_name",
            "fuzzy",
            "manual_review",
            "auto_created",
        ]
        | None
    )


class ResumeExtractionResult(_StrictModel):
    schema_version: Literal["1.0.0"]
    education: list[dict[str, Any]]
    work_experience_years: Annotated[float, Field(ge=0)]
    work_experiences: list[dict[str, Any]]
    project_experiences: list[dict[str, Any]]
    evidence_profile: CandidateEvidenceProfile | None = None
    skills: list[ResumeExtractedSkill]
    overall_confidence: Confidence
    warnings: list[Annotated[str, StringConstraints(min_length=1)]]


@dataclass(frozen=True, slots=True)
class ResumeExtractionDependencies:
    evidence_segment_ids: frozenset[str]
    skill_candidates: dict[str, ResumeSkillCandidate]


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
    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        settings: Settings | LLMProfileSettings,
        *,
        pipeline_version: str = "v1_legacy",
    ) -> None:
        llm_config = resolve_llm_profile(settings, "resume_extraction")
        self.model_name = runtime.model_name
        self.runtime_provider = runtime.provider
        self.endpoint_hostname = runtime.endpoint_hostname
        self.output_strategy = runtime.output_strategy
        self.runtime_version = RUNTIME_VERSION
        self.graph_version = GRAPH_VERSION
        self.prompt_version = (
            RESUME_EXTRACTION_PROMPT_VERSION_V2
            if pipeline_version == RESUME_EXTRACTION_PIPELINE_VERSION
            else RESUME_EXTRACTION_PROMPT_VERSION
        )
        self.schema_version = RESUME_SCHEMA_VERSION
        self.extractor_version = RESUME_EXTRACTOR_VERSION
        self.pipeline_version = pipeline_version
        self._runtime = runtime
        self._model_settings = build_llm_model_settings(llm_config)
        self._retries = llm_config.max_retries
        request_attempts = max(llm_config.max_retries + 1, 1)
        retry_backoff_seconds = min(llm_config.timeout_seconds, 8.0)
        self._timeout_seconds = (
            llm_config.timeout_seconds * request_attempts
            + retry_backoff_seconds * llm_config.max_retries
        )

    @staticmethod
    def _validation_context(
        dependencies: ResumeExtractionDependencies,
    ) -> dict[str, object]:
        return {
            "evidence_segment_ids": dependencies.evidence_segment_ids,
            "skill_candidates": dependencies.skill_candidates,
        }

    async def extract(
        self,
        cleaning_result: ResumeCleaningResult,
        skill_candidates: list[ResumeSkillCandidate],
        *,
        hallucination_guard: bool = True,
        normalization_catalog: Mapping[str, list[Mapping[str, Any]]] | None = None,
        as_of_date: date | None = None,
    ) -> ResumeExtractionOutcome:
        candidate_map = {
            candidate.candidate_skill_id: candidate for candidate in skill_candidates
        }
        payload = {
            "schema_version": RESUME_SCHEMA_VERSION,
            "hallucination_guard": hallucination_guard,
            "resume": {
                "cleaning_schema_version": cleaning_result.schema_version,
                "segments": [
                    segment.model_dump(mode="json")
                    for segment in cleaning_result.segments
                ],
            },
            "skill_candidates": [
                {
                    "candidate_skill_id": candidate.candidate_skill_id,
                    "skill_name": candidate.skill_name,
                    "category": candidate.category,
                    "match_method": candidate.match_method,
                    "evidence_segment_ids": list(candidate.evidence_segment_ids),
                }
                for candidate in skill_candidates
            ],
            "normalization_catalog": {
                str(kind): [dict(entry) for entry in entries]
                for kind, entries in (normalization_catalog or {}).items()
            },
        }
        dependencies = ResumeExtractionDependencies(
            evidence_segment_ids=frozenset(
                segment.segment_id for segment in cleaning_result.segments
            ),
            skill_candidates=candidate_map,
        )
        started_at = perf_counter()
        instructions = (
            RESUME_EXTRACTION_INSTRUCTIONS_V2
            if self.pipeline_version == RESUME_EXTRACTION_PIPELINE_VERSION
            else RESUME_EXTRACTION_INSTRUCTIONS
        )
        prompt_renderer = (
            render_resume_extraction_prompt_v2
            if self.pipeline_version == RESUME_EXTRACTION_PIPELINE_VERSION
            else render_resume_extraction_prompt
        )
        try:
            async with asyncio.timeout(self._timeout_seconds):
                run = await self._runtime.run(
                    output_type=ResumeLLMExtractionResult,
                    instructions=(
                        instructions
                        + (
                            "\n幻觉防控已开启：每项结论必须逐条与证据段交叉核验；"
                            "证据不足时宁可标记不确定，也不得补全或猜测。"
                            if hallucination_guard
                            else "\n按基础证据约束抽取，不额外执行跨段交叉核验。"
                        )
                    ),
                    prompt=prompt_renderer(payload),
                    validation_context=self._validation_context(dependencies),
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
        except TimeoutError as error:
            raise ResumeExtractionError(
                f"LLM 简历抽取超时：完整调用超过 {self._timeout_seconds:g} 秒"
            ) from error
        except Exception as error:
            raise ResumeExtractionError(
                f"LLM 简历抽取失败：{type(error).__name__}: {error}"
            ) from error
        latency_ms = round((perf_counter() - started_at) * 1000)
        result = _fuse_extraction(
            run.output,
            candidate_map,
            {
                segment.segment_id: segment.section
                for segment in cleaning_result.segments
            },
            pipeline_version=self.pipeline_version,
            as_of_date=as_of_date,
        )
        result = result.model_copy(
            update={
                "evidence_profile": build_candidate_evidence_profile(
                    parse_run_id=cleaning_result.content_hash,
                    cleaning_result=cleaning_result.model_dump(mode="json"),
                    work_experiences=run.output.work_experiences,
                    project_experiences=run.output.project_experiences,
                    skills=[skill.model_dump(mode="json") for skill in result.skills],
                    episode_drafts=run.output.experience_episodes,
                    claim_drafts=run.output.capability_claims,
                )
            }
        )
        return ResumeExtractionOutcome(
            result=result,
            raw_response=run.raw_response,
            input_tokens=run.usage.input_tokens,
            output_tokens=run.usage.output_tokens,
            latency_ms=latency_ms,
        )


def _fuse_extraction(
    output: ResumeLLMExtractionResult,
    candidates: dict[str, ResumeSkillCandidate],
    section_by_segment_id: dict[str, ResumeSection],
    *,
    pipeline_version: str = "v1_legacy",
    as_of_date: date | None = None,
) -> ResumeExtractionResult:
    months_calculator = (
        calculate_eligible_experience_months
        if pipeline_version == RESUME_EXTRACTION_PIPELINE_VERSION
        else calculate_experience_months
    )
    as_of = as_of_date or date.today()
    source_work_experiences = list(output.work_experiences)
    if not source_work_experiences:
        source_work_experiences = [
            {
                "role": episode.role,
                "title": episode.title,
                "organization": episode.organization,
                "start_date": episode.start_date,
                "end_date": episode.end_date,
                "evidence_segment_ids": list(episode.evidence_segment_ids),
                "experience_type": "internship",
            }
            for episode in output.experience_episodes
            if episode.episode_type in {"work", "employment", "internship"}
        ]
    eligible_work_experiences = []
    for experience in source_work_experiences:
        item = dict(experience)
        evidence = {str(value) for value in item.get("evidence_segment_ids") or []}
        sections = {section_by_segment_id.get(value) for value in evidence}
        if "work_experience" in sections:
            item.setdefault("experience_type", "internship")
        elif sections.intersection({"project_experience", "education"}):
            item.setdefault("experience_type", "student_activity")
        elif self_type := item.get("experience_type"):
            item["experience_type"] = self_type
        elif pipeline_version == RESUME_EXTRACTION_PIPELINE_VERSION:
            # Acceptance OCR sometimes returns the source segment IDs after a
            # repair pass; explicit date-bearing work blocks remain eligible.
            item["experience_type"] = "internship"
        eligible_work_experiences.append(item)
    total_months = months_calculator(eligible_work_experiences, today=as_of)
    skills: list[ResumeExtractedSkill] = []
    for decision in output.skill_decisions:
        candidate = candidates[decision.candidate_skill_id]
        confidence = calculate_resume_skill_confidence(
            candidate,
            mention_status=decision.mention_status,
            evidence_segment_ids=decision.evidence_segment_ids,
            level=decision.level,
        )
        status = resolution_status_for_confidence(
            confidence, mention_status=decision.mention_status
        )
        rule_months = months_calculator(
            output.work_experiences,
            evidence_segment_ids=set(decision.evidence_segment_ids),
            today=as_of,
        )
        experience_months = rule_months or decision.experience_months
        skills.append(
            ResumeExtractedSkill(
                resume_skill_id=(
                    candidate.candidate_skill_id
                    if status in {"resolved", "needs_review"}
                    else None
                ),
                name=candidate.skill_name,
                category=candidate.category,
                level=decision.level,
                experience_months=experience_months,
                confidence=confidence,
                evidence_segment_ids=decision.evidence_segment_ids,
                resolution_status=status,
                resolution_method=candidate.match_method,
            )
        )
    for discovered in output.discovered_skills:
        confidence = calculate_discovered_skill_confidence(
            mention_status=discovered.mention_status,
            evidence_segment_ids=discovered.evidence_segment_ids,
            section_by_segment_id=section_by_segment_id,
            level=discovered.level,
        )
        rule_months = months_calculator(
            output.work_experiences,
            evidence_segment_ids=set(discovered.evidence_segment_ids),
            today=as_of,
        )
        skills.append(
            ResumeExtractedSkill(
                resume_skill_id=None,
                name=discovered.name,
                category=(
                    discovered.category.value
                    if discovered.category is not None
                    else None
                ),
                level=discovered.level,
                experience_months=rule_months or discovered.experience_months,
                confidence=confidence,
                evidence_segment_ids=discovered.evidence_segment_ids,
                resolution_status="needs_review",
                resolution_method=None,
            )
        )
    overall = (
        round(sum(skill.confidence for skill in skills) / len(skills), 4)
        if skills
        else 0.0
    )
    return ResumeExtractionResult(
        schema_version=RESUME_SCHEMA_VERSION,
        education=output.education,
        work_experience_years=round(total_months / 12, 2),
        work_experiences=eligible_work_experiences,
        project_experiences=output.project_experiences,
        skills=skills,
        overall_confidence=overall,
        warnings=output.warnings,
    )


def calculate_experience_months(
    experiences: list[dict[str, Any]],
    evidence_segment_ids: set[str] | None = None,
    *,
    today: date | None = None,
) -> int:
    """Parse date ranges, merge overlaps and avoid double-counting concurrent roles."""
    current = today or date.today()
    intervals: list[tuple[int, int]] = []
    for experience in experiences:
        if evidence_segment_ids is not None:
            evidence = set(experience.get("evidence_segment_ids") or [])
            if not evidence.intersection(evidence_segment_ids):
                continue
        start = _parse_month(
            experience.get("start_date") or experience.get("start"), current
        )
        end = _parse_month(experience.get("end_date") or experience.get("end"), current)
        if start is None:
            continue
        if end is None:
            # Models frequently leave end_date null for an ongoing role that the
            # resume states as "至今"; an explicit start with no end is current.
            end = current.replace(day=1)
        if end < start:
            continue
        intervals.append(
            (start.year * 12 + start.month - 1, end.year * 12 + end.month - 1)
        )
    if not intervals:
        return 0
    intervals.sort()
    merged: list[list[int]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1] + 1:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return sum(end - start + 1 for start, end in merged)


def _parse_month(value: object, current: date) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().casefold()
    if normalized in {"present", "current", "now", "至今", "现在"}:
        return current.replace(day=1)
    match = re.search(
        r"(?P<year>19\d{2}|20\d{2})\s*[-/.年]\s*"
        r"(?P<month>1[0-2]|0?[1-9])(?!\d)",
        normalized,
    )
    if match is None:
        match = re.search(r"(?P<year>19\d{2}|20\d{2})", normalized)
    if match is None:
        return None
    year = int(match.group("year"))
    month_value = match.groupdict().get("month")
    month = int(month_value or 1)
    return date(year, month, 1)


def build_resume_extraction_fingerprint(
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
    extractor_version: str,
    request_variant: str = "",
    normalize_skills: bool = True,
    hallucination_guard: bool = True,
) -> str:
    value = "\x1f".join(
        (
            content_hash,
            model_name,
            runtime_provider,
            endpoint_hostname,
            output_strategy,
            runtime_version,
            graph_version,
            prompt_version,
            schema_version,
            extractor_version,
            request_variant,
            "normalize_skills=1" if normalize_skills else "normalize_skills=0",
            "hallucination_guard=1" if hallucination_guard else "hallucination_guard=0",
        )
    )
    return sha256(value.encode("utf-8")).hexdigest()


__all__ = [
    "RESUME_EXTRACTOR_VERSION",
    "RESUME_SCHEMA_VERSION",
    "ResumeDiscoveredSkill",
    "ResumeExtractedSkill",
    "ResumeExtractionError",
    "ResumeExtractionOutcome",
    "ResumeExtractionResult",
    "ResumeExtractor",
    "ResumeLLMExtractionResult",
    "ResumeSkillDecision",
    "build_resume_extraction_fingerprint",
    "calculate_experience_months",
]

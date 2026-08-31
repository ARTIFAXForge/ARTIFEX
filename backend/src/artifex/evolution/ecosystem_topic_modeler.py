"""Bounded LLM induction for evidence-first candidate topic clusters."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
import re
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.core.settings import LLMProfileSettings
from artifex.evolution.ecosystem_discovery import TopicDiscoveryReport
from artifex.evolution.ecosystem_schema import EcosystemEvidence
from artifex.evolution.ecosystem_topics import TopicDefinition
from artifex.llm import LLMCapacityLimiter, StructuredLLMResult, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings, detect_llm_backend
from artifex.llm.prompts.ecosystem_topic_induction import (
    ECOSYSTEM_TOPIC_INDUCTION_INSTRUCTIONS,
    render_ecosystem_topic_induction_prompt,
)
from artifex.llm.runtime import StructuredOutputRetry


_BATCH_SIZE = 8
_MAX_EVIDENCE_PER_TOPIC = 5
_MAX_EVIDENCE_PER_BATCH = 5
_MAX_PARALLEL_BATCHES = 4
_MAX_TEXT = 420
_MAX_OUTPUT_TOKENS = 4096
_MIN_TOPIC_MODELING_TIMEOUT_SECONDS = 300


class EcosystemTopicInductionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=100)
    decision: Literal["KEEP", "MERGE", "DEFER"]
    canonical_name: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=500)
    topic_type: str = Field(min_length=1, max_length=50)
    parent_topic_id: str | None = None
    aliases: list[str] = Field(default_factory=list, max_length=12)
    ecosystems: list[str] = Field(default_factory=list, max_length=8)
    categories: list[str] = Field(default_factory=list, max_length=8)
    concepts: list[str] = Field(default_factory=list, max_length=12)
    use_cases: list[str] = Field(default_factory=list, max_length=8)
    evidence_ids: list[str] = Field(min_length=1, max_length=_MAX_EVIDENCE_PER_TOPIC)
    confidence: float = Field(ge=0, le=1)

    @field_validator("evidence_ids")
    @classmethod
    def _unique_evidence_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("evidence_ids 不得重复")
        return value


class EcosystemTopicInductionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[EcosystemTopicInductionDecision] = Field(
        min_length=1,
        max_length=_BATCH_SIZE,
    )


@dataclass(frozen=True, slots=True)
class EcosystemTopicModelingMetrics:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


@dataclass(frozen=True, slots=True)
class EcosystemTopicModelingResult:
    discovery: TopicDiscoveryReport
    metrics: EcosystemTopicModelingMetrics
    error: Exception | None = None


class EcosystemTopicModeler:
    """Induce names and relationships only for bounded discovered candidates."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        profile: LLMProfileSettings,
        capacity_limiter: LLMCapacityLimiter | None = None,
    ) -> None:
        self._runtime = runtime
        self._semaphore = (
            capacity_limiter.semaphore if capacity_limiter is not None else None
        )
        self._timeout_seconds = max(
            _MIN_TOPIC_MODELING_TIMEOUT_SECONDS,
            profile.timeout_seconds * max(profile.max_retries + 1, 1),
        )
        model_profile = (
            profile.model_copy(
                update={"reasoning_effort": None, "thinking_enabled": False}
            )
            if detect_llm_backend(profile.base_url) == "alibaba"
            else profile
        )
        self._model_settings = build_llm_model_settings(
            model_profile,
            temperature=0,
            # Topic induction is a bounded classification task.  Hidden
            # reasoning on the production Alibaba route repeatedly exhausted
            # the full retry timeout and collapsed the visible topic set.
        )
        self._model_settings["max_tokens"] = min(
            profile.max_output_tokens or _MAX_OUTPUT_TOKENS,
            _MAX_OUTPUT_TOKENS,
        )

    async def model(
        self,
        discovery: TopicDiscoveryReport,
        *,
        evidence: tuple[EcosystemEvidence, ...],
    ) -> EcosystemTopicModelingResult:
        proposed_topic_ids = {
            item.proposed_topic_id
            for item in discovery.novelty_candidates
            if item.status == "promoted" and item.proposed_topic_id is not None
        }
        candidates = tuple(
            item
            for item in discovery.definitions
            if item.created_by == "evidence_discovery"
            and item.topic_id in proposed_topic_ids
        )
        if not candidates:
            return EcosystemTopicModelingResult(
                discovery=discovery,
                metrics=EcosystemTopicModelingMetrics(),
            )
        evidence_by_id = {item.evidence_id: item for item in evidence}
        known_topics = {
            item.topic_id: item
            for item in discovery.registry_definitions
            if item.created_by != "evidence_discovery"
        }
        decisions: dict[str, EcosystemTopicInductionDecision] = {}
        requests = 0
        input_tokens = 0
        output_tokens = 0
        modeling_error: Exception | None = None
        started = perf_counter()

        async def model_batch(
            batch: tuple[TopicDefinition, ...],
        ) -> StructuredLLMResult[EcosystemTopicInductionOutput]:
            package, allowed_evidence, allowed_parents, grounded_alias_text = (
                _evidence_package(
                    batch,
                    discovery=discovery,
                    evidence=evidence_by_id,
                    known_topics=known_topics,
                )
            )

            def validate(
                output: EcosystemTopicInductionOutput,
            ) -> EcosystemTopicInductionOutput:
                return _validate_output(
                    output,
                    allowed_evidence,
                    allowed_parents,
                    grounded_alias_text,
                    known_topics,
                    {item.topic_id: item for item in batch},
                )

            async def invoke() -> StructuredLLMResult[EcosystemTopicInductionOutput]:
                async with asyncio.timeout(self._timeout_seconds):
                    return await self._runtime.run(
                        output_type=EcosystemTopicInductionOutput,
                        instructions=ECOSYSTEM_TOPIC_INDUCTION_INSTRUCTIONS,
                        prompt=render_ecosystem_topic_induction_prompt(package),
                        output_validator=validate,
                        retries=1,
                        model_settings=self._model_settings,
                    )

            if self._semaphore is None:
                return await invoke()
            async with self._semaphore:
                return await invoke()

        batches = _candidate_batches(candidates, discovery)
        for index in range(0, len(batches), _MAX_PARALLEL_BATCHES):
            outcomes = await asyncio.gather(
                *(
                    model_batch(batch)
                    for batch in batches[index : index + _MAX_PARALLEL_BATCHES]
                ),
                return_exceptions=True,
            )
            for result in outcomes:
                if isinstance(result, Exception):
                    if modeling_error is None:
                        modeling_error = result
                    continue
                decisions.update(
                    {item.candidate_id: item for item in result.output.decisions}
                )
                requests += result.usage.requests
                input_tokens += result.usage.input_tokens
                output_tokens += result.usage.output_tokens
        if modeling_error is not None and not decisions:
            raise modeling_error

        applied = _apply_decisions(discovery, decisions, known_topics)
        if modeling_error is not None:
            applied = defer_unmodeled_topics(applied)

        return EcosystemTopicModelingResult(
            discovery=applied,
            metrics=EcosystemTopicModelingMetrics(
                requests=requests,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=round((perf_counter() - started) * 1000),
            ),
            error=modeling_error,
        )


def _candidate_batches(
    candidates: tuple[TopicDefinition, ...],
    discovery: TopicDiscoveryReport,
) -> tuple[tuple[TopicDefinition, ...], ...]:
    """Bound representative evidence as well as the candidate count."""

    evidence_counts: dict[str, int] = {}
    for candidate in discovery.novelty_candidates:
        if candidate.proposed_topic_id is not None:
            evidence_counts[candidate.proposed_topic_id] = (
                evidence_counts.get(candidate.proposed_topic_id, 0) + 1
            )

    batches: list[tuple[TopicDefinition, ...]] = []
    batch: list[TopicDefinition] = []
    evidence_total = 0
    for definition in candidates:
        evidence_cost = min(
            _MAX_EVIDENCE_PER_TOPIC,
            max(evidence_counts.get(definition.topic_id, 0), 1),
        )
        if batch and (
            len(batch) >= _BATCH_SIZE
            or evidence_total + evidence_cost > _MAX_EVIDENCE_PER_BATCH
        ):
            batches.append(tuple(batch))
            batch = []
            evidence_total = 0
        batch.append(definition)
        evidence_total += evidence_cost
    if batch:
        batches.append(tuple(batch))
    return tuple(batches)


def _evidence_package(
    definitions: tuple[TopicDefinition, ...],
    *,
    discovery: TopicDiscoveryReport,
    evidence: dict[str, EcosystemEvidence],
    known_topics: dict[str, TopicDefinition],
) -> tuple[
    dict[str, object],
    dict[str, frozenset[str]],
    dict[str, frozenset[str]],
    dict[str, str],
]:
    allowed_evidence: dict[str, frozenset[str]] = {}
    allowed_parents: dict[str, frozenset[str]] = {}
    grounded_alias_text: dict[str, str] = {}
    candidates: list[dict[str, object]] = []
    for definition in definitions:
        evidence_ids = tuple(
            item.evidence_id
            for item in discovery.novelty_candidates
            if item.proposed_topic_id == definition.topic_id
        )[:_MAX_EVIDENCE_PER_TOPIC]
        allowed_evidence[definition.topic_id] = frozenset(evidence_ids)
        parents = tuple(
            dict.fromkeys(
                (
                    *(
                        (definition.parent_topic_id,)
                        if definition.parent_topic_id
                        else ()
                    ),
                    *(
                        topic_id
                        for analysis in discovery.analyses
                        if analysis.evidence_id in evidence_ids
                        for topic_id in analysis.matched_topic_ids
                        if topic_id in known_topics
                    ),
                )
            )
        )
        allowed_parents[definition.topic_id] = frozenset(parents)
        grounded_alias_text[definition.topic_id] = " ".join(
            (
                definition.topic_name,
                *definition.aliases,
                *definition.concepts,
                *(
                    f"{item.title} {item.raw_text} {item.canonical_entity or ''}"
                    for evidence_id in evidence_ids
                    if (item := evidence.get(evidence_id)) is not None
                ),
            )
        ).casefold()
        candidates.append(
            {
                "candidate_id": definition.topic_id,
                "proposed_name": definition.topic_name,
                "proposed_type": definition.topic_type,
                "discovery_method": definition.discovery_method,
                "entities": list(definition.aliases),
                "concepts": list(definition.concepts),
                "ecosystems": list(definition.ecosystems),
                "categories": list(definition.categories),
                "use_cases": list(definition.use_cases),
                "allowed_evidence_ids": list(evidence_ids),
                "allowed_parent_ids": list(parents),
                "evidence": [
                    {
                        "evidence_id": item.evidence_id,
                        "source_type": item.source_type,
                        "title": _bounded(item.title),
                        "raw_text": _bounded(item.raw_text),
                        "observed_at": item.observed_at.isoformat(),
                    }
                    for evidence_id in evidence_ids
                    if (item := evidence.get(evidence_id)) is not None
                ],
            }
        )
    return (
        {"candidates": candidates},
        allowed_evidence,
        allowed_parents,
        grounded_alias_text,
    )


def _validate_output(
    output: EcosystemTopicInductionOutput,
    allowed_evidence: dict[str, frozenset[str]],
    allowed_parents: dict[str, frozenset[str]],
    grounded_alias_text: dict[str, str],
    known_topics: dict[str, TopicDefinition],
    candidate_topics: dict[str, TopicDefinition],
) -> EcosystemTopicInductionOutput:
    decisions_by_candidate: dict[str, list[EcosystemTopicInductionDecision]] = {}
    for decision in output.decisions:
        decisions_by_candidate.setdefault(decision.candidate_id, []).append(decision)
    completed_decisions: list[EcosystemTopicInductionDecision] = []
    # Unknown IDs are ignored; missing or conflicting input candidates stay pending.
    for candidate_id, candidate in candidate_topics.items():
        candidate_decisions = decisions_by_candidate.get(candidate_id, [])
        if len(candidate_decisions) == 1:
            completed_decisions.append(candidate_decisions[0])
            continue
        completed_decisions.append(
            _defer_unmodeled_candidate(
                candidate,
                allowed_evidence[candidate_id],
            )
        )
    safe_decisions: list[EcosystemTopicInductionDecision] = []
    for decision in completed_decisions:
        candidate_id = decision.candidate_id
        try:
            _validate_grounded_decision(
                decision,
                allowed_evidence=allowed_evidence[candidate_id],
                allowed_parents=allowed_parents[candidate_id],
                grounded_alias_text=grounded_alias_text[candidate_id],
                known_topics=known_topics,
                candidate=candidate_topics[candidate_id],
            )
        except StructuredOutputRetry:
            safe_decisions.append(
                _defer_unmodeled_candidate(
                    candidate_topics[candidate_id],
                    allowed_evidence[candidate_id],
                )
            )
        else:
            safe_decisions.append(decision)
    return output.model_copy(update={"decisions": safe_decisions})


def _validate_grounded_decision(
    decision: EcosystemTopicInductionDecision,
    *,
    allowed_evidence: frozenset[str],
    allowed_parents: frozenset[str],
    grounded_alias_text: str,
    known_topics: dict[str, TopicDefinition],
    candidate: TopicDefinition,
) -> None:
    if set(decision.evidence_ids) - allowed_evidence:
        raise StructuredOutputRetry("主题归纳引用了不属于候选的 evidence_id")
    if (
        decision.parent_topic_id is not None
        and decision.parent_topic_id not in allowed_parents
    ):
        raise StructuredOutputRetry("parent_topic_id 必须来自 allowed_parent_ids")
    if decision.decision == "MERGE" and decision.parent_topic_id is None:
        raise StructuredOutputRetry("MERGE 必须指定已存在的 parent_topic_id")
    if decision.decision == "MERGE":
        parent = known_topics.get(decision.parent_topic_id or "")
        if parent is None or parent.topic_type == "domain":
            raise StructuredOutputRetry("MERGE 只能指向已存在的具体技术主题")
        if candidate.topic_type in {
            "entity",
            "package",
            "library",
            "framework",
            "protocol",
            "model",
            "project",
        }:
            candidate_names = {
                _normalized_topic_name(value)
                for value in (
                    candidate.topic_name,
                    candidate.canonical_name,
                    *candidate.aliases,
                )
                if value
            }
            parent_names = {
                _normalized_topic_name(value)
                for value in (
                    parent.topic_name,
                    parent.canonical_name,
                    *parent.aliases,
                )
                if value
            }
            if not candidate_names.intersection(parent_names):
                raise StructuredOutputRetry(
                    "具体技术实体不能 MERGE 到宽泛父主题；应 KEEP 为子主题"
                )
    acronym = "".join(
        value[0]
        for value in re.findall(r"[a-z0-9]+", decision.canonical_name.casefold())
    )
    for alias in decision.aliases:
        normalized = " ".join(alias.casefold().split())
        if normalized and (normalized in grounded_alias_text or normalized == acronym):
            continue
        raise StructuredOutputRetry("主题别名必须来自候选证据或名称缩写")


def _defer_unmodeled_candidate(
    candidate: TopicDefinition,
    evidence_ids: frozenset[str],
) -> EcosystemTopicInductionDecision:
    """Conservatively retain a candidate that cannot be modeled safely."""

    return EcosystemTopicInductionDecision(
        candidate_id=candidate.topic_id,
        decision="DEFER",
        canonical_name=candidate.canonical_name or candidate.topic_name,
        display_name=candidate.topic_name,
        description=candidate.description or "Awaiting grounded topic induction",
        topic_type=candidate.topic_type,
        parent_topic_id=candidate.parent_topic_id,
        evidence_ids=sorted(evidence_ids),
        confidence=candidate.discovery_confidence,
    )


def _apply_decisions(
    discovery: TopicDiscoveryReport,
    decisions: dict[str, EcosystemTopicInductionDecision],
    known_topics: dict[str, TopicDefinition],
) -> TopicDiscoveryReport:
    replacements: dict[str, TopicDefinition] = {}
    removed: set[str] = set()
    for definition in discovery.definitions:
        decision = decisions.get(definition.topic_id)
        if decision is None:
            continue
        if decision.decision != "KEEP":
            removed.add(definition.topic_id)
            continue
        parent = known_topics.get(decision.parent_topic_id or "")
        replacements[definition.topic_id] = replace(
            definition,
            topic_name=decision.display_name,
            canonical_name=decision.canonical_name,
            description=decision.description,
            topic_type=decision.topic_type,
            parent_topic_id=decision.parent_topic_id or definition.parent_topic_id,
            aliases=tuple(
                dict.fromkeys(
                    (
                        definition.topic_name,
                        decision.display_name,
                        *definition.aliases,
                        *decision.aliases,
                    )
                )
            ),
            ecosystems=tuple(
                dict.fromkeys((*definition.ecosystems, *decision.ecosystems))
            ),
            categories=tuple(
                dict.fromkeys((*definition.categories, *decision.categories))
            ),
            concepts=tuple(dict.fromkeys((*definition.concepts, *decision.concepts))),
            use_cases=tuple(
                dict.fromkeys((*definition.use_cases, *decision.use_cases))
            ),
            impacts=parent.impacts if parent is not None else definition.impacts,
            capability_id=(
                parent.capability_id if parent is not None else definition.capability_id
            ),
            capability_name=(
                parent.capability_name
                if parent is not None
                else definition.capability_name
            ),
            discovery_method="llm_induction",
            created_by="llm_topic_modeler",
            discovery_confidence=decision.confidence,
        )

    definitions = tuple(
        replacements.get(item.topic_id, item)
        for item in discovery.definitions
        if item.topic_id not in removed
    )
    registry = tuple(
        replacements.get(item.topic_id, item)
        for item in discovery.registry_definitions
        if item.topic_id not in removed
    )
    assignments = dict(discovery.assignments)
    novelty = []
    affected_evidence_ids: set[str] = set()
    deferred_evidence_ids: set[str] = set()
    for candidate in discovery.novelty_candidates:
        decision = decisions.get(candidate.proposed_topic_id or "")
        if decision is None or decision.decision == "KEEP":
            novelty.append(candidate)
            continue
        affected_evidence_ids.add(candidate.evidence_id)
        if decision.decision == "MERGE" and decision.parent_topic_id is not None:
            assignments[candidate.evidence_id] = (decision.parent_topic_id,)
            novelty.append(
                replace(
                    candidate,
                    proposed_topic_id=decision.parent_topic_id,
                    discovery_method="llm_induction",
                )
            )
        else:
            remaining_parents = tuple(
                topic_id
                for topic_id in assignments.get(candidate.evidence_id, ())
                if topic_id not in removed
                and topic_id in known_topics
                and known_topics[topic_id].topic_type != "domain"
            )
            if remaining_parents:
                assignments[candidate.evidence_id] = remaining_parents
            else:
                assignments.pop(candidate.evidence_id, None)
            deferred_evidence_ids.add(candidate.evidence_id)
            novelty.append(
                replace(
                    candidate,
                    status="pending",
                    proposed_topic_id=None,
                    reason_codes=(
                        *candidate.reason_codes,
                        "llm_requested_more_evidence",
                    ),
                )
            )
    analyses = tuple(
        replace(
            item,
            matched_topic_ids=assignments.get(item.evidence_id, ()),
            resolution_state=(
                (
                    "ambiguous"
                    if item.evidence_id in deferred_evidence_ids
                    else "existing_topic"
                )
                if item.evidence_id in assignments
                else "novel_candidate"
            )
            if item.evidence_id in affected_evidence_ids
            else item.resolution_state,
        )
        for item in discovery.analyses
    )
    return TopicDiscoveryReport(
        definitions=definitions,
        registry_definitions=registry,
        analyses=analyses,
        novelty_candidates=tuple(novelty),
        assignments=assignments,
    )


def defer_unmodeled_topics(
    discovery: TopicDiscoveryReport,
    *,
    reason_code: str = "topic_modeling_unavailable",
) -> TopicDiscoveryReport:
    """Keep every evidence item pending when grounded induction cannot finish."""

    promoted_ids = {
        item.proposed_topic_id
        for item in discovery.novelty_candidates
        if item.status == "promoted" and item.proposed_topic_id is not None
    }
    proposals = tuple(
        item
        for item in discovery.definitions
        if item.created_by == "evidence_discovery" and item.topic_id in promoted_ids
    )
    if not proposals:
        return discovery

    decisions: dict[str, EcosystemTopicInductionDecision] = {}
    affected_evidence: set[str] = set()
    for proposal in proposals:
        all_evidence_ids = tuple(
            item.evidence_id
            for item in discovery.novelty_candidates
            if item.proposed_topic_id == proposal.topic_id
        )
        evidence_ids = all_evidence_ids[:_MAX_EVIDENCE_PER_TOPIC]
        affected_evidence.update(all_evidence_ids)
        decisions[proposal.topic_id] = EcosystemTopicInductionDecision(
            candidate_id=proposal.topic_id,
            decision="DEFER",
            canonical_name=proposal.canonical_name or proposal.topic_name,
            display_name=proposal.topic_name,
            description=proposal.description or "Awaiting grounded topic induction",
            topic_type=proposal.topic_type,
            parent_topic_id=proposal.parent_topic_id,
            evidence_ids=list(evidence_ids),
            confidence=proposal.discovery_confidence,
        )

    known_topics = {
        item.topic_id: item
        for item in discovery.registry_definitions
        if item.created_by != "evidence_discovery"
    }
    deferred = _apply_decisions(discovery, decisions, known_topics)
    return replace(
        deferred,
        analyses=tuple(
            replace(item, reason_codes=(*item.reason_codes, reason_code))
            if item.evidence_id in affected_evidence
            else item
            for item in deferred.analyses
        ),
        novelty_candidates=tuple(
            replace(item, reason_codes=(*item.reason_codes, reason_code))
            if item.evidence_id in affected_evidence
            else item
            for item in deferred.novelty_candidates
        ),
    )


def _bounded(value: str) -> str:
    return " ".join(value.split())[:_MAX_TEXT]


def _normalized_topic_name(value: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value.casefold())


__all__ = [
    "EcosystemTopicInductionDecision",
    "EcosystemTopicInductionOutput",
    "EcosystemTopicModeler",
    "EcosystemTopicModelingMetrics",
    "EcosystemTopicModelingResult",
    "defer_unmodeled_topics",
]

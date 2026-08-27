"""Indexed hybrid Job search Tool backed by PostgreSQL and Neo4j."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, cast

from loguru import logger
from neo4j import AsyncTransaction
from neo4j.exceptions import DriverError, Neo4jError
from pydantic import ConfigDict, Field, StringConstraints, model_validator

from artifex.agent.contracts import (
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel, RequirementType, ReviewStatus
from artifex.ontology import normalize_ontology_name
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import (
    GraphJobSearchIntegrityError,
    GraphJobSearchCandidate,
    Neo4jGraphRepository,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.jobs import (
    JobRepository,
    JobSearchCandidateRow,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant.catalog import (
    CatalogCorpus,
    CatalogSemanticIndex,
    CatalogSemanticUnavailable,
)


BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedFieldCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
BoundedName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
BoundedSearchName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=300),
]
BoundedSkillName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
BoundedListText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]


class JobSkillMatchMode(StrEnum):
    ANY = "any"
    ALL = "all"


class JobSkillRequirement(StrEnum):
    ANY = "any"
    REQUIRED = RequirementType.REQUIRED.value
    PREFERRED = RequirementType.PREFERRED.value


class SearchJobsToolInput(StrictContract):
    """All non-empty filters are combined with AND; list values use OR."""

    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {"required": [name]}
                for name in (
                    "job_ids",
                    "name_query",
                    "field_codes",
                    "field_query",
                    "skill_ids",
                    "skill_names",
                )
            ]
        }
    )

    job_ids: tuple[BoundedIdentifier, ...] = Field(
        default=(),
        max_length=20,
        description="已知岗位 ID 时精确查询，例如 job_123；未知 ID 时不要填写。",
    )
    name_query: BoundedSearchName | None = Field(
        default=None,
        description=(
            "岗位名称的模糊关键词，支持中文、英文、多关键词和近似拼写；"
            "查询岗位时优先使用该字段，例如 人工智能算法、Java 开发、产品经理。"
        ),
        examples=["人工智能算法", "Java 开发", "产品经理"],
    )
    field_codes: tuple[BoundedFieldCode, ...] = Field(
        default=(),
        max_length=10,
        description="已知职业领域编码时精确过滤；不知道编码时使用 field_query。",
    )
    field_query: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = Field(
        default=None,
        description="职业领域名称或编码的模糊关键词，例如 人工智能、软件开发。",
    )
    levels: tuple[JobLevel, ...] = Field(
        default=(),
        max_length=5,
        description="用户明确要求岗位级别时才填写；不要猜测岗位级别。",
    )
    skill_ids: tuple[BoundedIdentifier, ...] = Field(
        default=(),
        max_length=10,
        description="已知技能 ID 时精确过滤；不知道 ID 时使用 skill_names。",
    )
    skill_names: tuple[BoundedSkillName, ...] = Field(
        default=(),
        max_length=10,
        description="用户明确要求的技能名称或已登记别名，例如 Python、机器学习。",
        examples=[["Python", "机器学习"]],
    )
    skill_match: JobSkillMatchMode = Field(
        default=JobSkillMatchMode.ALL,
        description="多个技能的匹配方式：all 要求全部命中，any 命中任一即可。",
    )
    skill_requirement: JobSkillRequirement = Field(
        default=JobSkillRequirement.REQUIRED,
        description="技能来源：required 为必需技能，preferred 为优先技能，any 不区分。",
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=20,
        description="返回岗位数量，默认 10，最多 20。",
    )

    @model_validator(mode="after")
    def validate_search_shape(self) -> SearchJobsToolInput:
        if not any(
            (
                self.job_ids,
                self.name_query,
                self.field_codes,
                self.field_query,
                self.skill_ids,
                self.skill_names,
            )
        ):
            raise ValueError(
                "at least one Job id, name, field, or skill filter is required"
            )
        for label, values in (
            ("job_ids", self.job_ids),
            ("field_codes", self.field_codes),
            ("skill_ids", self.skill_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} must not contain duplicates")
        normalized_skill_names = tuple(
            normalize_ontology_name(value) for value in self.skill_names
        )
        if len(normalized_skill_names) != len(set(normalized_skill_names)):
            raise ValueError("skill_names must not contain normalized duplicates")
        if len(self.levels) != len(set(self.levels)):
            raise ValueError("levels must not contain duplicates")
        return self


class JobSearchSkill(StrictContract):
    skill_id: BoundedIdentifier
    skill_name: BoundedSkillName
    requirement_type: RequirementType
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    matched_filter: bool


JobMatchReason = Literal["job_id", "name", "field", "level", "skill"]


class JobSearchItem(StrictContract):
    """Bounded safe projection; raw JD, Evidence, and notes stay private."""

    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    job_number: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    job_name: BoundedName
    normalized_name: BoundedName
    field: BoundedFieldCode
    field_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    level: JobLevel
    status: ReviewStatus
    version: int = Field(ge=1)
    definition_excerpt: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
    ]
    definition_truncated: bool
    confidence: float = Field(ge=0, le=1)
    core_responsibilities: tuple[BoundedListText, ...] = Field(max_length=8)
    responsibility_count: int = Field(ge=0)
    responsibilities_truncated: bool
    application_scenarios: tuple[BoundedListText, ...] = Field(max_length=5)
    application_scenario_count: int = Field(ge=0)
    scenarios_truncated: bool
    required_skills: tuple[JobSearchSkill, ...] = Field(max_length=20)
    preferred_skills: tuple[JobSearchSkill, ...] = Field(max_length=20)
    skill_count: int = Field(ge=0)
    skills_truncated: bool
    match_reasons: tuple[JobMatchReason, ...] = Field(min_length=1, max_length=5)
    updated_at: datetime


class SearchJobsToolOutput(StrictContract):
    items: tuple[JobSearchItem, ...] = Field(max_length=20)
    has_more: bool
    query_backend: Literal["qdrant_postgres", "neo4j_postgres", "postgres"]
    unresolved_skill_ids: tuple[BoundedIdentifier, ...] = Field(max_length=10)
    unresolved_skill_names: tuple[BoundedSkillName, ...] = Field(max_length=10)
    unresolved_field_codes: tuple[BoundedFieldCode, ...] = Field(max_length=10)


@dataclass(frozen=True, slots=True)
class _ResolvedFilters:
    skill_ids: tuple[str, ...]
    field_codes: tuple[str, ...]
    unresolved_skill_ids: tuple[str, ...]
    unresolved_skill_names: tuple[str, ...]
    unresolved_field_codes: tuple[str, ...]
    unsatisfiable: bool


class _UnboundJobSearchHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - tripwire
        del value, context
        raise RuntimeError("jobs.search@1 requires its server-owned database bindings")


JOB_SEARCH_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="jobs.search",
        version="1",
        description=(
            "Search published Workspace JDs by exact Job ids, fuzzy name, "
            "occupation field, level, and required or preferred skills. "
            "Filters are server-controlled and may use a fresh Neo4j graph for "
            "candidate traversal, but PostgreSQL always validates the final "
            "version and safe projection."
        ),
        input_model=SearchJobsToolInput,
        output_model=SearchJobsToolOutput,
        required_permissions=(Permission.CATALOG_READ,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(),
        risk_level=RiskLevel.R1,
        impact_class="job_catalog_search",
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        timeout_seconds=10,
        max_calls_per_run=20,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_UnboundJobSearchHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


class HybridJobSearchHandler:
    """Use Neo4j only for complete projections; PostgreSQL remains authoritative."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory | None = None,
        semantic_index: CatalogSemanticIndex | None = None,
        *,
        semantic_mode: Literal["off", "shadow", "active"] = "off",
        semantic_candidate_k: int = 50,
    ) -> None:
        self._session_factory = session_factory
        self._neo4j_session_factory = neo4j_session_factory
        self._semantic_index = semantic_index
        self._semantic_mode = semantic_mode
        self._semantic_candidate_k = semantic_candidate_k

    async def invoke(
        self,
        value: SearchJobsToolInput,
        *,
        context: ToolExecutionContext,
    ) -> SearchJobsToolOutput:
        normalized_name = (
            normalize_ontology_name(value.name_query)
            if value.name_query is not None
            else None
        )
        resolved, graph_complete = await self._resolve_filters(
            value,
            workspace_id=context.workspace_id,
            check_graph=self._neo4j_session_factory is not None,
        )
        if resolved.unsatisfiable:
            return _empty_output(resolved)

        semantic_candidates: tuple[tuple[str, str], ...] | None = None
        if (
            normalized_name is not None
            and self._semantic_index is not None
            and self._semantic_mode != "off"
        ):
            try:
                semantic_hits = await self._semantic_index.search(
                    corpus=CatalogCorpus.JOB,
                    workspace_id=context.workspace_id,
                    query=value.name_query or normalized_name,
                    top_k=self._semantic_candidate_k,
                )
                recalled_pairs = tuple(
                    (hit.document_id, hit.version_id)
                    for hit in semantic_hits
                    if hit.version_id is not None
                )
                if self._semantic_mode == "shadow":
                    logger.info(
                        "Job semantic recall shadow: workspace={} query_length={} candidates={}",
                        context.workspace_id,
                        len(value.name_query or ""),
                        len(recalled_pairs),
                    )
                    semantic_candidates = None
                else:
                    semantic_candidates = recalled_pairs or None
            except CatalogSemanticUnavailable as error:
                logger.warning(
                    "Job semantic recall unavailable; using graph/PostgreSQL: {}",
                    type(error).__name__,
                )
                semantic_candidates = None

        graph_candidates: tuple[GraphJobSearchCandidate, ...] | None = None
        if (
            semantic_candidates is None
            and graph_complete
            and self._neo4j_session_factory is not None
        ):
            try:
                graph_candidates = await self._search_graph(
                    value,
                    resolved,
                    normalized_name=normalized_name,
                    workspace_id=context.workspace_id,
                )
                if not graph_candidates and normalized_name is not None:
                    # Neo4j indexes literal name containment only. PostgreSQL
                    # also owns token/trigram recall, so an empty graph result
                    # cannot prove that a fuzzy name has no matching Job.
                    graph_candidates = None
            except (
                DriverError,
                Neo4jError,
                GraphJobSearchIntegrityError,
                OSError,
                TimeoutError,
            ):
                graph_candidates = None

        async with self._session_factory() as session:
            set_workspace_scope(session, context.workspace_id)
            try:
                repository = JobRepository(session)
                current = await _resolve_with_repository(repository, value)
                if current.unsatisfiable:
                    await session.rollback()
                    return _empty_output(current)
                use_graph = graph_candidates is not None and current == resolved
                if use_graph:
                    use_graph = await repository.published_graph_is_complete()

                graph_candidate_pairs = (
                    tuple(
                        (candidate.job_id, candidate.job_version_id)
                        for candidate in graph_candidates
                    )
                    if use_graph and graph_candidates is not None
                    else None
                )
                candidate_pairs = (
                    semantic_candidates
                    if semantic_candidates is not None
                    else graph_candidate_pairs
                )
                semantic_selected = semantic_candidates is not None
                rows = await repository.search_published_candidates(
                    job_ids=value.job_ids,
                    normalized_name_query=(
                        None if semantic_selected else normalized_name
                    ),
                    field_codes=current.field_codes,
                    levels=tuple(level.value for level in value.levels),
                    skill_ids=current.skill_ids,
                    skill_match=value.skill_match.value,
                    skill_requirement=value.skill_requirement.value,
                    limit=(
                        max(value.limit + 1, len(candidate_pairs))
                        if semantic_selected and candidate_pairs is not None
                        else value.limit + 1
                    ),
                    candidate_pairs=candidate_pairs,
                )
                if graph_candidate_pairs is not None:
                    row_by_pair = {
                        (row.job_id, row.job_version_id): row for row in rows
                    }
                    if set(row_by_pair) != set(graph_candidate_pairs):
                        candidate_pairs = None
                        rows = await repository.search_published_candidates(
                            job_ids=value.job_ids,
                            normalized_name_query=normalized_name,
                            field_codes=current.field_codes,
                            levels=tuple(level.value for level in value.levels),
                            skill_ids=current.skill_ids,
                            skill_match=value.skill_match.value,
                            skill_requirement=value.skill_requirement.value,
                            limit=value.limit + 1,
                        )
                    else:
                        rows = [row_by_pair[pair] for pair in graph_candidate_pairs]
                elif semantic_selected and semantic_candidates is not None:
                    row_by_pair = {
                        (row.job_id, row.job_version_id): row for row in rows
                    }
                    semantic_rows = [
                        row_by_pair[pair]
                        for pair in semantic_candidates
                        if pair in row_by_pair
                    ]
                    lexical_rows = await repository.search_published_candidates(
                        job_ids=value.job_ids,
                        normalized_name_query=normalized_name,
                        field_codes=current.field_codes,
                        levels=tuple(level.value for level in value.levels),
                        skill_ids=current.skill_ids,
                        skill_match=value.skill_match.value,
                        skill_requirement=value.skill_requirement.value,
                        limit=value.limit + 1,
                    )
                    if not semantic_rows:
                        candidate_pairs = None
                        semantic_selected = False
                        rows = lexical_rows
                    else:
                        seen = {
                            (row.job_id, row.job_version_id) for row in semantic_rows
                        }
                        rows = (
                            semantic_rows
                            + [
                                row
                                for row in lexical_rows
                                if (row.job_id, row.job_version_id) not in seen
                            ]
                        )[: value.limit + 1]

                has_more = len(rows) > value.limit
                selected = rows[: value.limit]
                items = await _build_items(
                    repository,
                    selected,
                    value=value,
                    resolved=current,
                )
                await session.rollback()
                return SearchJobsToolOutput(
                    items=items,
                    has_more=has_more,
                    query_backend=(
                        "qdrant_postgres"
                        if semantic_selected
                        else "neo4j_postgres"
                        if candidate_pairs is not None
                        else "postgres"
                    ),
                    unresolved_skill_ids=current.unresolved_skill_ids,
                    unresolved_skill_names=current.unresolved_skill_names,
                    unresolved_field_codes=current.unresolved_field_codes,
                )
            except BaseException:
                await session.rollback()
                raise

    async def _resolve_filters(
        self,
        value: SearchJobsToolInput,
        *,
        workspace_id: str,
        check_graph: bool,
    ) -> tuple[_ResolvedFilters, bool]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            try:
                repository = JobRepository(session)
                resolved = await _resolve_with_repository(repository, value)
                graph_complete = (
                    check_graph
                    and not resolved.unsatisfiable
                    and await repository.published_graph_is_complete()
                )
                await session.rollback()
                return resolved, graph_complete
            except BaseException:
                await session.rollback()
                raise

    async def _search_graph(
        self,
        value: SearchJobsToolInput,
        resolved: _ResolvedFilters,
        *,
        normalized_name: str | None,
        workspace_id: str,
    ) -> tuple[GraphJobSearchCandidate, ...]:
        factory = self._neo4j_session_factory
        if factory is None:  # pragma: no cover - guarded by caller
            return ()

        async def read(transaction) -> tuple[GraphJobSearchCandidate, ...]:
            return await Neo4jGraphRepository(
                cast(AsyncTransaction, transaction)
            ).search_published_jobs(
                workspace_id=workspace_id,
                job_ids=value.job_ids,
                normalized_name_query=normalized_name,
                field_codes=resolved.field_codes,
                levels=tuple(level.value for level in value.levels),
                skill_ids=resolved.skill_ids,
                skill_match=value.skill_match.value,
                skill_requirement=value.skill_requirement.value,
                candidate_limit=value.limit + 1,
            )

        async with factory() as session:
            return await session.execute_read(read)


def bind_job_search_tool(
    session_factory: AsyncSessionFactory,
    neo4j_session_factory: Neo4jSessionFactory | None = None,
    semantic_index: CatalogSemanticIndex | None = None,
    *,
    semantic_mode: Literal["off", "shadow", "active"] = "off",
    semantic_candidate_k: int = 50,
) -> RegisteredTool[SearchJobsToolInput, SearchJobsToolOutput]:
    return RegisteredTool(
        spec=JOB_SEARCH_TOOL.spec,
        handler=HybridJobSearchHandler(
            session_factory,
            neo4j_session_factory,
            semantic_index,
            semantic_mode=semantic_mode,
            semantic_candidate_k=semantic_candidate_k,
        ),
        risk_classifier=DeclaredRiskClassifier(),
    )


async def _resolve_with_repository(
    repository: JobRepository,
    value: SearchJobsToolInput,
) -> _ResolvedFilters:
    active_by_id = await repository.get_active_skills_by_ids(value.skill_ids)
    normalized_names = tuple(
        normalize_ontology_name(name) for name in value.skill_names
    )
    active_by_name = await repository.get_skills_by_normalized_names(
        list(normalized_names)
    )
    resolved_skill_ids = _unique(
        (
            *(skill_id for skill_id in value.skill_ids if skill_id in active_by_id),
            *(
                active_by_name[name].skill_id
                for name in normalized_names
                if name in active_by_name
            ),
        )
    )
    unresolved_skill_ids = tuple(
        skill_id for skill_id in value.skill_ids if skill_id not in active_by_id
    )
    unresolved_skill_names = tuple(
        original
        for original, normalized in zip(
            value.skill_names,
            normalized_names,
            strict=True,
        )
        if normalized not in active_by_name
    )

    active_field_codes = set(await repository.get_active_field_codes(value.field_codes))
    query_field_codes = (
        set(await repository.find_active_field_codes(value.field_query))
        if value.field_query is not None
        else None
    )
    if value.field_codes and query_field_codes is not None:
        field_codes = tuple(
            code for code in value.field_codes if code in query_field_codes
        )
    elif value.field_codes:
        field_codes = tuple(
            code for code in value.field_codes if code in active_field_codes
        )
    elif query_field_codes is not None:
        field_codes = tuple(sorted(query_field_codes))
    else:
        field_codes = ()
    unresolved_field_codes = tuple(
        code for code in value.field_codes if code not in active_field_codes
    )

    skill_filter_requested = bool(value.skill_ids or value.skill_names)
    unresolved_all_skill = skill_filter_requested and not resolved_skill_ids
    unresolved_required_skill = value.skill_match is JobSkillMatchMode.ALL and bool(
        unresolved_skill_ids or unresolved_skill_names
    )
    field_filter_requested = bool(value.field_codes or value.field_query)
    unsatisfiable = (
        unresolved_all_skill
        or unresolved_required_skill
        or (field_filter_requested and not field_codes)
    )
    return _ResolvedFilters(
        skill_ids=resolved_skill_ids,
        field_codes=field_codes,
        unresolved_skill_ids=unresolved_skill_ids,
        unresolved_skill_names=unresolved_skill_names,
        unresolved_field_codes=unresolved_field_codes,
        unsatisfiable=unsatisfiable,
    )


async def _build_items(
    repository: JobRepository,
    rows: list[JobSearchCandidateRow],
    *,
    value: SearchJobsToolInput,
    resolved: _ResolvedFilters,
) -> tuple[JobSearchItem, ...]:
    version_ids = tuple(row.job_version_id for row in rows)
    skill_rows = await repository.list_search_skills(
        version_ids,
        per_job_limit=40,
    )
    responsibility_rows = await repository.list_search_responsibilities(
        version_ids,
        per_job_limit=8,
    )
    scenario_rows = await repository.list_search_scenarios(
        version_ids,
        per_job_limit=5,
    )
    skills_by_version = _group_rows(skill_rows)
    responsibilities_by_version = _group_rows(responsibility_rows)
    scenarios_by_version = _group_rows(scenario_rows)
    requested_skill_ids = set(resolved.skill_ids)

    items: list[JobSearchItem] = []
    for row in rows:
        version_skills = skills_by_version[row.job_version_id]
        skills = tuple(
            JobSearchSkill(
                skill_id=item.skill_id,
                skill_name=_bounded(item.skill_name, 200, fallback=item.skill_id),
                requirement_type=item.requirement_type,
                weight=item.weight,
                confidence=item.confidence,
                matched_filter=item.skill_id in requested_skill_ids,
            )
            for item in version_skills
        )
        required = tuple(
            skill
            for skill in skills
            if skill.requirement_type is RequirementType.REQUIRED
        )[:20]
        preferred = tuple(
            skill
            for skill in skills
            if skill.requirement_type is RequirementType.PREFERRED
        )[:20]
        total_skill_count = version_skills[0].total_count if version_skills else 0
        responsibilities = responsibilities_by_version[row.job_version_id]
        scenarios = scenarios_by_version[row.job_version_id]
        responsibility_count = (
            responsibilities[0].total_count if responsibilities else 0
        )
        scenario_count = scenarios[0].total_count if scenarios else 0
        definition = row.definition.strip() or "未提供岗位定义"
        items.append(
            JobSearchItem(
                job_id=row.job_id,
                job_version_id=row.job_version_id,
                job_number=row.job_number,
                job_name=_bounded(row.job_name, 300, fallback=row.job_id),
                normalized_name=_bounded(
                    row.normalized_name,
                    300,
                    fallback=row.job_id,
                ),
                field=row.field,
                field_name=_bounded(row.field_name, 100, fallback=row.field),
                level=row.level,
                status=row.status,
                version=row.version,
                definition_excerpt=definition[:2_000],
                definition_truncated=len(definition) > 2_000,
                confidence=row.confidence,
                core_responsibilities=tuple(
                    _bounded(item.content, 500, fallback="未提供职责")
                    for item in responsibilities
                ),
                responsibility_count=responsibility_count,
                responsibilities_truncated=(
                    responsibility_count > len(responsibilities)
                ),
                application_scenarios=tuple(
                    _bounded(item.content, 500, fallback="未提供场景")
                    for item in scenarios
                ),
                application_scenario_count=scenario_count,
                scenarios_truncated=scenario_count > len(scenarios),
                required_skills=required,
                preferred_skills=preferred,
                skill_count=total_skill_count,
                skills_truncated=(total_skill_count > len(required) + len(preferred)),
                match_reasons=_match_reasons(value),
                updated_at=cast(datetime, row.updated_at),
            )
        )
    return tuple(items)


def _match_reasons(value: SearchJobsToolInput) -> tuple[JobMatchReason, ...]:
    reasons: list[JobMatchReason] = []
    if value.job_ids:
        reasons.append("job_id")
    if value.name_query is not None:
        reasons.append("name")
    if value.field_codes or value.field_query is not None:
        reasons.append("field")
    if value.levels:
        reasons.append("level")
    if value.skill_ids or value.skill_names:
        reasons.append("skill")
    return tuple(reasons)


def _empty_output(resolved: _ResolvedFilters) -> SearchJobsToolOutput:
    return SearchJobsToolOutput(
        items=(),
        has_more=False,
        query_backend="postgres",
        unresolved_skill_ids=resolved.unresolved_skill_ids,
        unresolved_skill_names=resolved.unresolved_skill_names,
        unresolved_field_codes=resolved.unresolved_field_codes,
    )


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _group_rows(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.job_version_id].append(row)
    return grouped


def _bounded(value: str, limit: int, *, fallback: str) -> str:
    return (value.strip() or fallback)[:limit]


__all__ = [
    "HybridJobSearchHandler",
    "JOB_SEARCH_TOOL",
    "JobSearchItem",
    "JobSearchSkill",
    "JobSkillMatchMode",
    "JobSkillRequirement",
    "SearchJobsToolInput",
    "SearchJobsToolOutput",
    "bind_job_search_tool",
]

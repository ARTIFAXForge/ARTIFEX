from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from artifex.api.routers.skills import (
    merge_skills as merge_skills_endpoint,
    unarchive_skill as unarchive_skill_endpoint,
)
from artifex.api.schemas.skill import CreateSkillRequest
from artifex.api.schemas.skill import MergeSkillsRequest
from artifex.identity.types import Principal
from artifex.main import create_app
from artifex.models.enums import ReviewStatus
from artifex.models.job import JobVersionSkill
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.skill_limits import (
    MAX_SKILL_ALIASES,
    MAX_SKILL_DESCRIPTION_CHARS,
    MAX_SKILL_IDENTIFIER_CHARS,
    MAX_SKILL_MERGE_REASON_CHARS,
    MAX_SKILL_MERGE_SOURCES,
)
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    MergeSkillsCommand,
    SkillConflictError,
    SkillMergeInProgressError,
    SkillNotFoundError,
    SkillService,
    SkillTransitionError,
    SkillValidationError,
)
from artifex.storage.postgres.skills import MergeStats, SkillRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


class FakeSkillRepository:
    def __init__(
        self,
        *,
        names_in_use: bool = False,
        resolution_run_lock_acquired: bool = True,
    ) -> None:
        self.names_in_use = names_in_use
        self.resolution_run_lock_acquired = resolution_run_lock_acquired
        self.resolution_run_lock_attempts = 0
        self.locked_names: set[str] | None = None
        self.created_skill: Skill | None = None
        self.created_aliases: list[SkillAlias] = []
        self.merged: tuple[str, list[str]] | None = None
        self.skill_for_update: Skill | None = None
        self.flush_count = 0

    async def try_lock_resolution_run(self) -> bool:
        self.resolution_run_lock_attempts += 1
        return self.resolution_run_lock_acquired

    async def lock_normalized_names(self, normalized_names: set[str]) -> None:
        self.locked_names = normalized_names

    async def normalized_names_in_use(self, _normalized_names: set[str]) -> bool:
        return self.names_in_use

    async def create_skill(
        self,
        skill: Skill,
        aliases: list[SkillAlias],
    ) -> Skill:
        self.created_skill = skill
        self.created_aliases = aliases
        return skill

    async def get_skill_for_update(self, _skill_id: str) -> Skill | None:
        return self.skill_for_update

    async def flush(self) -> None:
        self.flush_count += 1

    async def merge_skills(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
    ) -> MergeStats:
        self.merged = (target_skill_id, merged_skill_ids)
        return MergeStats(
            migrated_alias_count=2,
            migrated_relation_count=1,
            migrated_evidence_count=3,
            collapsed_relation_count=1,
        )


class FakeAuditLogRepository:
    def __init__(self) -> None:
        self.skill_merge: (
            tuple[
                str,
                list[str],
                str,
                MergeStats,
                str | None,
                str | None,
                str | None,
            ]
            | None
        ) = None

    def record_skill_merge(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
        stats: MergeStats,
        request_id: str | None = None,
        actor_type: str | None = None,
        actor_id: str | None = None,
    ) -> None:
        self.skill_merge = (
            target_skill_id,
            merged_skill_ids,
            reason,
            stats,
            request_id,
            actor_type,
            actor_id,
        )


class FakeOutboxRepository:
    def __init__(self) -> None:
        self.skill_merged: tuple[str, list[str], str] | None = None
        self.skill_archived: str | None = None
        self.skill_published: str | None = None

    def enqueue_skill_archived(self, skill_id: str) -> None:
        self.skill_archived = skill_id

    def enqueue_skill_published(self, skill_id: str) -> None:
        self.skill_published = skill_id

    def enqueue_skill_merged(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
    ) -> None:
        self.skill_merged = (target_skill_id, merged_skill_ids, reason)


def make_service(
    repository: FakeSkillRepository | None = None,
) -> tuple[
    SkillService,
    FakeSkillRepository,
    FakeAuditLogRepository,
    FakeOutboxRepository,
]:
    skill_repository = repository or FakeSkillRepository()
    audit_repository = FakeAuditLogRepository()
    outbox_repository = FakeOutboxRepository()
    return (
        SkillService(
            skill_repository,
            audit_repository,
            outbox_repository,
        ),
        skill_repository,
        audit_repository,
        outbox_repository,
    )


def test_create_skill_normalizes_names_and_preserves_aliases() -> None:
    service, repository, _, _ = make_service()

    result = asyncio.run(
        service.create_skill(
            CreateSkillCommand(
                skill_name=" Python ",
                category="software_development",
                description=None,
                aliases=["Py", "Python 3"],
            )
        )
    )

    assert result.status == "published"
    assert repository.locked_names == {"python", "py", "python 3"}
    assert repository.created_skill is not None
    assert repository.created_skill.normalized_name == "python"
    assert [alias.normalized_alias for alias in repository.created_aliases] == [
        "py",
        "python 3",
    ]


def test_archive_skill_sets_archived_status_and_enqueues_outbox_event() -> None:
    service, repository, _, outbox = make_service()
    skill = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status=ReviewStatus.PUBLISHED.value,
    )
    repository.skill_for_update = skill

    result = asyncio.run(service.archive_skill(skill.skill_id))

    assert result.skill_id == skill.skill_id
    assert result.status == ReviewStatus.ARCHIVED.value
    assert skill.status == ReviewStatus.ARCHIVED.value
    assert repository.flush_count == 1
    assert outbox.skill_archived == skill.skill_id


def test_archive_skill_is_idempotent_for_an_already_archived_skill() -> None:
    service, repository, _, outbox = make_service()
    skill = Skill(
        skill_id="skill_archived",
        name="Archived skill",
        normalized_name="archived skill",
        category="software_development",
        status=ReviewStatus.ARCHIVED.value,
    )
    repository.skill_for_update = skill

    result = asyncio.run(service.archive_skill(skill.skill_id))

    assert result.status == ReviewStatus.ARCHIVED.value
    assert repository.flush_count == 1
    assert outbox.skill_archived is None


def test_archive_skill_rejects_a_missing_skill() -> None:
    service, _, _, _ = make_service()

    with pytest.raises(SkillNotFoundError):
        asyncio.run(service.archive_skill("skill_missing"))


def test_unarchive_skill_publishes_and_enqueues_outbox_event() -> None:
    service, repository, _, outbox = make_service()
    skill = Skill(
        skill_id="skill_archived",
        name="Archived skill",
        normalized_name="archived skill",
        category="software_development",
        status=ReviewStatus.ARCHIVED.value,
    )
    repository.skill_for_update = skill

    result = asyncio.run(service.unarchive_skill(skill.skill_id))

    assert result.skill_id == skill.skill_id
    assert result.status == ReviewStatus.PUBLISHED.value
    assert skill.status == ReviewStatus.PUBLISHED.value
    assert repository.flush_count == 1
    assert outbox.skill_published == skill.skill_id


def test_unarchive_skill_is_idempotent_for_a_published_skill() -> None:
    service, repository, _, outbox = make_service()
    skill = Skill(
        skill_id="skill_published",
        name="Published skill",
        normalized_name="published skill",
        category="software_development",
        status=ReviewStatus.PUBLISHED.value,
    )
    repository.skill_for_update = skill

    result = asyncio.run(service.unarchive_skill(skill.skill_id))

    assert result.status == ReviewStatus.PUBLISHED.value
    assert repository.flush_count == 0
    assert outbox.skill_published is None


def test_unarchive_skill_rejects_a_merged_source_skill() -> None:
    service, repository, _, outbox = make_service()
    skill = Skill(
        skill_id="skill_merged_source",
        name="Merged source",
        normalized_name="merged source",
        category="software_development",
        status=ReviewStatus.ARCHIVED.value,
        merged_into_skill_id="skill_target",
    )
    repository.skill_for_update = skill

    with pytest.raises(SkillTransitionError, match="合并的来源技能"):
        asyncio.run(service.unarchive_skill(skill.skill_id))

    assert repository.flush_count == 0
    assert outbox.skill_published is None


def test_unarchive_skill_rejects_a_non_archived_skill() -> None:
    service, repository, _, _ = make_service()
    skill = Skill(
        skill_id="skill_draft",
        name="Draft skill",
        normalized_name="draft skill",
        category="software_development",
        status=ReviewStatus.DRAFT.value,
    )
    repository.skill_for_update = skill

    with pytest.raises(SkillTransitionError, match="不能取消归档"):
        asyncio.run(service.unarchive_skill(skill.skill_id))


def test_unarchive_endpoint_maps_transition_conflict() -> None:
    service = MagicMock()
    service.unarchive_skill = AsyncMock(
        side_effect=SkillTransitionError("已合并的来源技能不能取消归档")
    )

    response = asyncio.run(unarchive_skill_endpoint("skill_source", service))

    assert response.status_code == 409
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "SKILL_INVALID_TRANSITION"


@pytest.mark.parametrize(
    "aliases",
    [
        ["PYTHON"],
        ["Py", " py "],
    ],
)
def test_create_skill_rejects_semantically_duplicate_names(
    aliases: list[str],
) -> None:
    service, repository, _, _ = make_service()

    with pytest.raises(SkillValidationError):
        asyncio.run(
            service.create_skill(
                CreateSkillCommand(
                    skill_name="Python",
                    category="software_development",
                    description=None,
                    aliases=aliases,
                )
            )
        )

    assert repository.locked_names is None


def test_create_skill_checks_canonical_and_alias_namespaces_together() -> None:
    service, _, _, _ = make_service(FakeSkillRepository(names_in_use=True))

    with pytest.raises(SkillConflictError, match="已被占用"):
        asyncio.run(
            service.create_skill(
                CreateSkillCommand(
                    skill_name="Python",
                    category="software_development",
                    description=None,
                    aliases=["Py"],
                )
            )
        )


def test_create_skill_request_rejects_exact_duplicate_aliases() -> None:
    with pytest.raises(ValidationError):
        CreateSkillRequest(
            skill_name="Python",
            category="software_development",
            aliases=["Py", "Py"],
        )


@pytest.mark.parametrize(
    ("overrides", "field_name"),
    [
        (
            {"aliases": [f"alias-{index}" for index in range(MAX_SKILL_ALIASES + 1)]},
            "aliases",
        ),
        ({"description": "d" * (MAX_SKILL_DESCRIPTION_CHARS + 1)}, "description"),
    ],
)
def test_create_skill_request_rejects_oversized_mutation_inputs(
    overrides: dict[str, object],
    field_name: str,
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        CreateSkillRequest(
            skill_name="Python",
            category="software_development",
            **overrides,
        )

    assert field_name in str(exc_info.value)


def test_create_skill_service_rejects_too_many_aliases_before_repository_work() -> None:
    service, repository, _, _ = make_service()

    with pytest.raises(SkillValidationError, match="aliases"):
        asyncio.run(
            service.create_skill(
                CreateSkillCommand(
                    skill_name="Python",
                    category="software_development",
                    description=None,
                    aliases=[
                        f"alias-{index}" for index in range(MAX_SKILL_ALIASES + 1)
                    ],
                )
            )
        )

    assert repository.locked_names is None


def test_generated_openapi_marks_skill_arrays_unique() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    assert schemas["CreateSkillRequest"]["properties"]["aliases"]["uniqueItems"] is True
    assert (
        schemas["CreateSkillRequest"]["properties"]["aliases"]["maxItems"]
        == MAX_SKILL_ALIASES
    )
    assert (
        schemas["MergeSkillsRequest"]["properties"]["merged_skill_ids"]["uniqueItems"]
        is True
    )
    assert (
        schemas["MergeSkillsRequest"]["properties"]["merged_skill_ids"]["maxItems"]
        == MAX_SKILL_MERGE_SOURCES
    )
    assert (
        schemas["MergeSkillsData"]["properties"]["merged_skill_ids"]["uniqueItems"]
        is True
    )


def test_merge_skills_rejects_target_in_sources() -> None:
    service, _, _, _ = make_service()

    with pytest.raises(SkillValidationError):
        asyncio.run(
            service.merge_skills(
                MergeSkillsCommand(
                    target_skill_id="skill_python",
                    merged_skill_ids=["skill_python"],
                    reason="same skill",
                )
            )
        )


@pytest.mark.parametrize(
    ("overrides", "field_name"),
    [
        (
            {"target_skill_id": "t" * (MAX_SKILL_IDENTIFIER_CHARS + 1)},
            "target_skill_id",
        ),
        (
            {
                "merged_skill_ids": [
                    f"skill-{index}" for index in range(MAX_SKILL_MERGE_SOURCES + 1)
                ]
            },
            "merged_skill_ids",
        ),
        (
            {"merged_skill_ids": ["s" * (MAX_SKILL_IDENTIFIER_CHARS + 1)]},
            "merged_skill_ids",
        ),
        ({"reason": "r" * (MAX_SKILL_MERGE_REASON_CHARS + 1)}, "reason"),
    ],
)
def test_merge_skill_request_rejects_oversized_mutation_inputs(
    overrides: dict[str, object],
    field_name: str,
) -> None:
    payload: dict[str, object] = {
        "target_skill_id": "skill_python",
        "merged_skill_ids": ["skill_py_dev"],
        "reason": "synonym",
    }
    payload.update(overrides)

    with pytest.raises(ValidationError) as exc_info:
        MergeSkillsRequest(**payload)

    assert field_name in str(exc_info.value)


@pytest.mark.parametrize(
    "merged_skill_ids",
    [
        [],
        [f"skill-{index}" for index in range(MAX_SKILL_MERGE_SOURCES + 1)],
    ],
)
def test_merge_skill_service_rejects_invalid_source_count_before_locking(
    merged_skill_ids: list[str],
) -> None:
    service, repository, _, _ = make_service()

    with pytest.raises(SkillValidationError, match="merged_skill_ids"):
        asyncio.run(
            service.merge_skills(
                MergeSkillsCommand(
                    target_skill_id="skill_python",
                    merged_skill_ids=merged_skill_ids,
                    reason="synonym",
                )
            )
        )

    assert repository.resolution_run_lock_attempts == 0
    assert repository.merged is None


def test_merge_skills_records_reason_in_audit_and_outbox() -> None:
    service, repository, audit, outbox = make_service()

    result = asyncio.run(
        service.merge_skills(
            MergeSkillsCommand(
                target_skill_id="skill_python",
                merged_skill_ids=["skill_py_dev"],
                reason="synonym",
                request_id="req_skill_merge_001",
                actor_type="user",
                actor_id="usr_editor",
            )
        )
    )

    assert result.status == "succeeded"
    assert result.migrated_alias_count == 2
    assert repository.merged == ("skill_python", ["skill_py_dev"])
    assert audit.skill_merge is not None
    assert audit.skill_merge[:3] == (
        "skill_python",
        ["skill_py_dev"],
        "synonym",
    )
    assert audit.skill_merge[4] == "req_skill_merge_001"
    assert audit.skill_merge[5:] == ("user", "usr_editor")
    assert outbox.skill_merged == (
        "skill_python",
        ["skill_py_dev"],
        "synonym",
    )
    assert repository.resolution_run_lock_attempts == 1


def test_manual_merge_rejects_when_global_resolution_run_is_busy() -> None:
    repository = FakeSkillRepository(resolution_run_lock_acquired=False)
    service, repository, audit, outbox = make_service(repository)

    with pytest.raises(SkillMergeInProgressError, match="正在运行"):
        asyncio.run(
            service.merge_skills(
                MergeSkillsCommand(
                    target_skill_id="skill_python",
                    merged_skill_ids=["skill_py_dev"],
                    reason="synonym",
                )
            )
        )

    assert repository.merged is None
    assert audit.skill_merge is None
    assert outbox.skill_merged is None


def test_automatic_merge_reuses_outer_resolution_run_lock() -> None:
    service, repository, _, _ = make_service()

    result = asyncio.run(
        service.merge_skills(
            MergeSkillsCommand(
                target_skill_id="skill_python",
                merged_skill_ids=["skill_py_dev"],
                reason="automatic exact cluster",
            ),
            resolution_run_lock_held=True,
        )
    )

    assert result.status == "succeeded"
    assert repository.resolution_run_lock_attempts == 0


def test_merge_endpoint_returns_conflict_while_resolution_is_running() -> None:
    service = MagicMock()
    service.merge_skills = AsyncMock(
        side_effect=SkillMergeInProgressError("自动解析正在运行")
    )

    response = asyncio.run(
        merge_skills_endpoint(
            MergeSkillsRequest(
                target_skill_id="skill_python",
                merged_skill_ids=["skill_py_dev"],
                reason="manual merge",
            ),
            _request_with_principal(),
            service,
        )
    )

    assert response.status_code == 409
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "SKILL_MERGE_IN_PROGRESS"


def test_repository_batches_evidence_moves_during_skill_merge() -> None:
    evidence_result = MagicMock()
    evidence_result.all.return_value = [
        ("jobvs_source_1", "ev_001"),
        ("jobvs_source_1", "ev_002"),
        ("jobvs_source_2", "ev_001"),
    ]
    insert_result = MagicMock()
    insert_result.all.return_value = [
        ("jobvs_keeper", "ev_001"),
        ("jobvs_keeper", "ev_002"),
    ]
    session = MagicMock()
    session.info = {}
    session.execute = AsyncMock(side_effect=[evidence_result, insert_result])
    set_workspace_scope(session, "ws_default")

    migrated = asyncio.run(
        SkillRepository(session)._move_evidences(
            keeper_id="jobvs_keeper",
            source_ids=["jobvs_source_1", "jobvs_source_2"],
        )
    )

    assert migrated == 2
    assert session.execute.await_count == 2


def test_repository_chunks_large_evidence_moves() -> None:
    evidence_result = MagicMock()
    evidence_result.all.return_value = [
        ("jobvs_source", f"ev_{index:04d}") for index in range(501)
    ]
    session = MagicMock()
    session.info = {}
    session.execute = AsyncMock(
        side_effect=[
            evidence_result,
            MagicMock(all=MagicMock(return_value=[object()] * 500)),
            MagicMock(all=MagicMock(return_value=[object()])),
        ]
    )
    set_workspace_scope(session, "ws_default")

    migrated = asyncio.run(
        SkillRepository(session)._move_evidences(
            keeper_id="jobvs_keeper",
            source_ids=["jobvs_source"],
        )
    )

    assert migrated == 501
    assert session.execute.await_count == 3


def test_repository_moves_evidence_for_many_versions_with_one_read() -> None:
    relations = []
    evidence_rows = []
    for index in range(20):
        version_id = f"jobv_{index:02d}"
        target_relation_id = f"jobvs_target_{index:02d}"
        source_relation_id = f"jobvs_source_{index:02d}"
        relations.extend(
            [
                JobVersionSkill(
                    job_version_skill_id=target_relation_id,
                    job_version_id=version_id,
                    skill_id="skill_target",
                    requirement_type="preferred",
                    weight=0.5,
                    confidence=0.6,
                ),
                JobVersionSkill(
                    job_version_skill_id=source_relation_id,
                    job_version_id=version_id,
                    skill_id="skill_source",
                    requirement_type="required",
                    weight=0.8,
                    confidence=0.9,
                ),
            ]
        )
        evidence_rows.append((source_relation_id, f"ev_{index:02d}"))

    relation_result = MagicMock()
    relation_result.unique.return_value.all.return_value = relations
    evidence_result = MagicMock()
    evidence_result.all.return_value = evidence_rows
    session = MagicMock()
    session.info = {}
    session.scalars = AsyncMock(return_value=relation_result)
    session.execute = AsyncMock(
        side_effect=[
            evidence_result,
            MagicMock(all=MagicMock(return_value=[object()] * len(evidence_rows))),
        ]
    )
    session.delete = AsyncMock()
    session.flush = AsyncMock()
    set_workspace_scope(session, "ws_default")

    migrated, evidence_count, collapsed = asyncio.run(
        SkillRepository(session)._merge_relations(
            target_skill_id="skill_target",
            merged_skill_ids=["skill_source"],
        )
    )

    assert migrated == 0
    assert evidence_count == 20
    assert collapsed == 20
    assert session.scalars.await_count == 1
    assert session.execute.await_count == 2
    assert session.delete.await_count == 20


def _request_with_principal() -> MagicMock:
    request = MagicMock()
    request.state.principal = Principal(
        auth_kind="session",
        actor_id="usr_editor",
        user_id="usr_editor",
    )
    return request


def test_skill_repository_flush_delegates_to_session() -> None:
    session = MagicMock()
    session.flush = AsyncMock()

    asyncio.run(SkillRepository(session).flush())

    session.flush.assert_awaited_once_with()


def test_skill_repository_lists_archived_skills_last_before_pagination() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.unique.return_value.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(
        SkillRepository(session).list_skills(
            page=1,
            page_size=20,
            keyword=None,
            category=None,
            status=None,
        )
    )

    assert result.items == ()
    assert result.total == 0
    statement = session.scalars.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = " ".join(str(compiled).split())
    assert "ORDER BY CASE WHEN" in sql
    assert sql.index("ORDER BY CASE WHEN") < sql.index("LIMIT")
    assert ReviewStatus.ARCHIVED.value in compiled.params.values()


def test_repository_moves_source_aliases_before_adding_canonical_aliases() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    target = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="draft",
    )
    source = Skill(
        skill_id="skill_python_development",
        name="Python Development",
        normalized_name="python development",
        category="software_development",
        status="draft",
    )
    source_alias = SkillAlias(
        alias_id=1,
        skill_id=source.skill_id,
        alias="Python Dev",
        normalized_alias="python dev",
        source="manual",
    )
    scalar_result = MagicMock()
    scalar_result.unique.return_value.all.return_value = [source_alias]
    session.scalars = AsyncMock(return_value=scalar_result)
    session.scalar = AsyncMock(side_effect=[None, None])
    session.execute = AsyncMock()
    session.delete = AsyncMock()
    session.flush = AsyncMock()

    migrated = asyncio.run(
        SkillRepository(session)._merge_aliases(target=target, sources=[source])
    )

    assert migrated == 2
    assert source_alias.skill_id == target.skill_id
    assert source_alias.source == "merge"
    session.delete.assert_not_awaited()
    session.add.assert_called_once()
    canonical_alias = session.add.call_args.args[0]
    assert canonical_alias.normalized_alias == source.normalized_name
    assert canonical_alias.skill_id == target.skill_id


def test_repository_locks_merge_names_in_deterministic_order() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    canonical_names = MagicMock()
    canonical_names.all.return_value = ["python development", "python"]
    aliases = MagicMock()
    aliases.all.return_value = ["py", "python dev"]
    locked_skills = MagicMock()
    locked_skills.unique.return_value.all.return_value = []
    session.scalars = AsyncMock(side_effect=[canonical_names, aliases, locked_skills])
    session.execute = AsyncMock()

    asyncio.run(
        SkillRepository(session).lock_merge_candidates(
            ["skill_python_development", "skill_python"]
        )
    )

    assert "skill-merge" in str(session.execute.await_args_list[0].args[0])
    assert session.execute.await_count == 2
    name_lock_statement = session.execute.await_args_list[1].args[0]
    assert "pg_advisory_xact_lock" in str(name_lock_statement)
    assert "ORDER BY skill_name_locks.normalized_name" in " ".join(
        str(name_lock_statement).split()
    )
    locked_skill_query = session.scalars.await_args_list[2].args[0]
    assert locked_skill_query._for_update_arg is not None


def test_repository_chunks_large_skill_name_lock_sets() -> None:
    session = MagicMock()
    session.info = {}
    session.execute = AsyncMock()
    set_workspace_scope(session, "ws_default")

    asyncio.run(
        SkillRepository(session).lock_normalized_names(
            {f"skill name {index:04d}" for index in range(1001)}
        )
    )

    assert session.execute.await_count == 2


def test_repository_uses_global_resolution_lock_for_manual_merge() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.scalar = AsyncMock(return_value=False)

    acquired = asyncio.run(SkillRepository(session).try_lock_resolution_run())

    assert acquired is False
    statement = session.scalar.await_args.args[0]
    assert "pg_try_advisory_xact_lock" in str(statement)
    assert "skill-resolution-run" in str(statement)

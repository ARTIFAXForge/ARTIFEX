from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from artifex.api.schemas.skill import CreateSkillRequest
from artifex.main import create_app
from artifex.models.skill import Skill, SkillAlias
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    MergeSkillsCommand,
    SkillConflictError,
    SkillService,
    SkillValidationError,
)
from artifex.storage.postgres.skills import MergeStats, SkillRepository


class FakeSkillRepository:
    def __init__(self, *, names_in_use: bool = False) -> None:
        self.names_in_use = names_in_use
        self.locked_names: set[str] | None = None
        self.created_skill: Skill | None = None
        self.created_aliases: list[SkillAlias] = []
        self.merged: tuple[str, list[str]] | None = None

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
            tuple[str, list[str], str, MergeStats, str | None] | None
        ) = None

    def record_skill_merge(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
        stats: MergeStats,
        request_id: str | None = None,
    ) -> None:
        self.skill_merge = (
            target_skill_id,
            merged_skill_ids,
            reason,
            stats,
            request_id,
        )


class FakeOutboxRepository:
    def __init__(self) -> None:
        self.skill_merged: tuple[str, list[str], str] | None = None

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
                category="programming_language",
                description=None,
                aliases=["Py", "Python 3"],
            )
        )
    )

    assert result.status == "draft"
    assert repository.locked_names == {"python", "py", "python 3"}
    assert repository.created_skill is not None
    assert repository.created_skill.normalized_name == "python"
    assert [alias.normalized_alias for alias in repository.created_aliases] == [
        "py",
        "python 3",
    ]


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
                    category="programming_language",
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
                    category="programming_language",
                    description=None,
                    aliases=["Py"],
                )
            )
        )


def test_create_skill_request_rejects_exact_duplicate_aliases() -> None:
    with pytest.raises(ValidationError):
        CreateSkillRequest(
            skill_name="Python",
            category="programming_language",
            aliases=["Py", "Py"],
        )


def test_generated_openapi_marks_skill_arrays_unique() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    assert (
        schemas["CreateSkillRequest"]["properties"]["aliases"]["uniqueItems"]
        is True
    )
    assert (
        schemas["MergeSkillsRequest"]["properties"]["merged_skill_ids"][
            "uniqueItems"
        ]
        is True
    )
    assert (
        schemas["MergeSkillsData"]["properties"]["merged_skill_ids"][
            "uniqueItems"
        ]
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


def test_merge_skills_records_reason_in_audit_and_outbox() -> None:
    service, repository, audit, outbox = make_service()

    result = asyncio.run(
        service.merge_skills(
            MergeSkillsCommand(
                target_skill_id="skill_python",
                merged_skill_ids=["skill_py_dev"],
                reason="synonym",
                request_id="req_skill_merge_001",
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
    assert outbox.skill_merged == (
        "skill_python",
        ["skill_py_dev"],
        "synonym",
    )


def test_repository_moves_source_aliases_before_adding_canonical_aliases() -> None:
    session = MagicMock()
    target = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="programming_language",
        status="draft",
    )
    source = Skill(
        skill_id="skill_python_development",
        name="Python Development",
        normalized_name="python development",
        category="programming_language",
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

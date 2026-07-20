import asyncio

import pytest

from artifex.models.skill import Skill
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    MergeSkillsCommand,
    SkillService,
    SkillValidationError,
)
from artifex.storage.postgres.skills import MergeStats


class FakeSkillRepository:
    def __init__(self) -> None:
        self.created_skill: Skill | None = None
        self.created_aliases: list[object] = []
        self.merged: tuple[str, list[str]] | None = None

    async def normalized_skill_exists(self, _normalized_name: str) -> bool:
        return False

    async def normalized_alias_exists(self, _normalized_aliases: set[str]) -> bool:
        return False

    async def create_skill(
        self,
        skill: Skill,
        aliases: list[object],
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


class FakeOutboxRepository:
    def __init__(self) -> None:
        self.skill_merged: tuple[str, list[str]] | None = None

    def enqueue_skill_merged(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
    ) -> None:
        self.skill_merged = (target_skill_id, merged_skill_ids)


def test_create_skill_normalizes_and_deduplicates_aliases() -> None:
    repository = FakeSkillRepository()
    service = SkillService(repository, FakeOutboxRepository())

    result = asyncio.run(
        service.create_skill(
            CreateSkillCommand(
                skill_name=" Python ",
                category="programming_language",
                description=None,
                aliases=["Python", "Py", " py "],
            )
        )
    )

    assert result.status == "draft"
    assert repository.created_skill is not None
    assert repository.created_skill.normalized_name == "python"
    assert [alias.normalized_alias for alias in repository.created_aliases] == ["py"]


def test_merge_skills_rejects_target_in_sources() -> None:
    service = SkillService(FakeSkillRepository(), FakeOutboxRepository())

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


def test_merge_skills_enqueues_outbox_event() -> None:
    repository = FakeSkillRepository()
    outbox = FakeOutboxRepository()
    service = SkillService(repository, outbox)

    result = asyncio.run(
        service.merge_skills(
            MergeSkillsCommand(
                target_skill_id="skill_python",
                merged_skill_ids=["skill_py_dev"],
                reason="synonym",
            )
        )
    )

    assert result.status == "succeeded"
    assert result.migrated_alias_count == 2
    assert repository.merged == ("skill_python", ["skill_py_dev"])
    assert outbox.skill_merged == ("skill_python", ["skill_py_dev"])

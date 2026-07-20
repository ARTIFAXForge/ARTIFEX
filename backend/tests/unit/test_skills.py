from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.skills import create_skill, list_skills, merge_skills
from artifex.api.schemas.skill import CreateSkillRequest, MergeSkillsRequest
from artifex.main import create_app
from artifex.models.enums import ReviewStatus, SkillCategory
from artifex.models.job import JobVersionSkill
from artifex.models.skill import Skill, SkillAlias, SkillName
from artifex.ontology.skill_service import (
    CreateSkillCommand,
    MergeSkillsCommand,
    MergeSkillsResult,
    SkillAlreadyExistsError,
    SkillMergeConflictError,
    SkillMutationResult,
    SkillNotFoundError,
    SkillPageResult,
    SkillResult,
    SkillService,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skills import SkillRepository


def make_skill(**overrides: str | None) -> Skill:
    values = {
        "skill_id": "skill_python",
        "name": "Python",
        "normalized_name": "python",
        "category": "programming_language",
        "description": "Python language",
        "status": "draft",
        "merged_into_skill_id": None,
    }
    values.update(overrides)
    return Skill(**values)


def make_skill_result(**overrides: object) -> SkillResult:
    skill = make_skill()
    values = {
        "skill_id": skill.skill_id,
        "skill_name": skill.name,
        "normalized_name": skill.normalized_name,
        "category": skill.category,
        "description": skill.description,
        "aliases": ["Python 编程"],
        "status": skill.status,
        "merged_into_skill_id": skill.merged_into_skill_id,
    }
    values.update(overrides)
    return SkillResult(**values)


def test_service_creates_draft_skill_with_aliases() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=SkillRepository)
    repository.flush = AsyncMock()
    repository.get_name_owner = AsyncMock(return_value=None)
    outbox_repository = MagicMock(spec=OutboxRepository)
    command = CreateSkillCommand(
        skill_name="Python",
        category=SkillCategory.PROGRAMMING_LANGUAGE,
        description="Python language",
        aliases=["Python 编程"],
    )

    result = asyncio.run(
        SkillService(repository, outbox_repository, session).create(command)
    )

    assert result.skill_id.startswith("skill_")
    assert result.status == "draft"
    skill = repository.add.call_args.args[0]
    assert isinstance(skill, Skill)
    assert skill.normalized_name == "python"
    aliases = repository.add_aliases.call_args.args[0]
    assert len(aliases) == 1
    assert isinstance(aliases[0], SkillAlias)
    assert aliases[0].normalized_alias == "python 编程"
    names = repository.add_names.call_args.args[0]
    assert [name.normalized_name for name in names] == [
        "python",
        aliases[0].normalized_alias,
    ]
    assert all(isinstance(name, SkillName) for name in names)
    repository.flush.assert_awaited_once_with()


def test_service_rejects_cross_namespace_skill_name_conflict() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=SkillRepository)
    repository.get_name_owner = AsyncMock(
        return_value=SkillName(
            normalized_name="java",
            skill_id="skill_java",
            display_name="Java",
            name_type="canonical",
            source="test",
        )
    )
    service = SkillService(
        repository,
        MagicMock(spec=OutboxRepository),
        session,
    )

    with pytest.raises(SkillAlreadyExistsError):
        asyncio.run(
            service.create(
                CreateSkillCommand(
                    skill_name="Kotlin",
                    category=SkillCategory.PROGRAMMING_LANGUAGE,
                    description=None,
                    aliases=["Java"],
                )
            )
        )

    repository.add.assert_not_called()


def test_service_translates_duplicate_skill_and_rolls_back() -> None:
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    repository = MagicMock(spec=SkillRepository)
    repository.get_name_owner = AsyncMock(return_value=None)
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )
    outbox_repository = MagicMock(spec=OutboxRepository)
    command = CreateSkillCommand(
        skill_name="Python",
        category=SkillCategory.PROGRAMMING_LANGUAGE,
        description=None,
        aliases=[],
    )

    with pytest.raises(SkillAlreadyExistsError):
        asyncio.run(
            SkillService(repository, outbox_repository, session).create(command)
        )

    session.rollback.assert_awaited_once_with()


def test_repository_lists_filtered_page_with_aliases() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=2)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [make_skill()]
    session.scalars = AsyncMock(return_value=scalar_result)
    alias_rows = MagicMock()
    alias_rows.all.return_value = [("skill_python", "Python 编程")]
    session.execute = AsyncMock(return_value=alias_rows)

    items, aliases, total = asyncio.run(
        SkillRepository(session).list(
            page=2,
            page_size=1,
            keyword="python",
            category="programming_language",
            status="draft",
        )
    )

    assert items[0].skill_id == "skill_python"
    assert aliases == {"skill_python": ["Python 编程"]}
    assert total == 2
    page_query = session.scalars.await_args.args[0]
    assert page_query._offset_clause.value == 1
    assert page_query._limit_clause.value == 1


def test_service_merges_skills_and_enqueues_outbox() -> None:
    session = MagicMock(spec=AsyncSession)
    repository = MagicMock(spec=SkillRepository)
    repository.flush = AsyncMock()
    target = make_skill(skill_id="skill_python", status="published")
    source = make_skill(
        skill_id="skill_python_dev",
        name="Python 开发",
        normalized_name="python 开发",
        status="draft",
    )
    repository.get_skills_for_update = AsyncMock(return_value=[target, source])
    repository.get_alias_owner = AsyncMock(return_value=None)
    repository.get_name_owner = AsyncMock(return_value=None)
    repository.insert_alias_if_absent = AsyncMock(return_value=1)
    repository.migrate_aliases_to_target = AsyncMock(return_value=2)
    repository.migrate_names_to_target = AsyncMock(return_value=2)
    source_relation = JobVersionSkill(
        job_version_skill_id="jobvs_source",
        job_version_id="jobv_001",
        skill_id=source.skill_id,
        requirement_type="required",
        weight=0.9,
        confidence=0.8,
    )
    target_relation = JobVersionSkill(
        job_version_skill_id="jobvs_target",
        job_version_id="jobv_001",
        skill_id=target.skill_id,
        requirement_type="preferred",
        weight=0.4,
        confidence=0.95,
    )
    repository.list_relations_for_skills = AsyncMock(return_value=[source_relation])
    repository.get_target_relation = AsyncMock(return_value=target_relation)
    repository.migrate_relation_evidences = AsyncMock(return_value=3)
    repository.delete_relation = AsyncMock(return_value=1)
    outbox_repository = MagicMock(spec=OutboxRepository)
    command = MergeSkillsCommand(
        target_skill_id=target.skill_id,
        merged_skill_ids=[source.skill_id],
        reason="同义技能",
    )

    result = asyncio.run(
        SkillService(repository, outbox_repository, session).merge(command)
    )

    assert result == MergeSkillsResult(
        target_skill_id="skill_python",
        merged_skill_ids=["skill_python_dev"],
        status="succeeded",
        migrated_alias_count=3,
        migrated_relation_count=0,
        migrated_evidence_count=3,
        collapsed_relation_count=1,
    )
    assert source.status == "archived"
    assert source.merged_into_skill_id == "skill_python"
    assert target_relation.requirement_type == "required"
    assert target_relation.weight == 0.9
    assert target_relation.confidence == 0.95
    outbox_repository.enqueue_skill_merged.assert_called_once_with(
        target_skill_id="skill_python",
        merged_skill_ids=["skill_python_dev"],
    )


def test_service_rejects_missing_merge_skill() -> None:
    service = SkillService(
        MagicMock(spec=SkillRepository),
        MagicMock(spec=OutboxRepository),
        MagicMock(spec=AsyncSession),
    )
    service._repository.get_skills_for_update = AsyncMock(return_value=[])

    with pytest.raises(SkillNotFoundError):
        asyncio.run(
            service.merge(
                MergeSkillsCommand(
                    target_skill_id="skill_python",
                    merged_skill_ids=["skill_old"],
                    reason="同义技能",
                )
            )
        )


def test_service_rejects_archived_merge_skill() -> None:
    repository = MagicMock(spec=SkillRepository)
    repository.get_skills_for_update = AsyncMock(
        return_value=[
            make_skill(skill_id="skill_python", status="published"),
            make_skill(skill_id="skill_old", status="archived"),
        ]
    )
    service = SkillService(
        repository,
        MagicMock(spec=OutboxRepository),
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(SkillMergeConflictError):
        asyncio.run(
            service.merge(
                MergeSkillsCommand(
                    target_skill_id="skill_python",
                    merged_skill_ids=["skill_old"],
                    reason="同义技能",
                )
            )
        )


def test_list_endpoint_returns_contract_pagination() -> None:
    service = MagicMock(spec=SkillService)
    service.list = AsyncMock(
        return_value=SkillPageResult(
            items=[make_skill_result(), make_skill_result(skill_id="skill_rag")],
            page=1,
            page_size=2,
            total=3,
            has_next=True,
        )
    )

    result = asyncio.run(
        list_skills(
            service=service,
            page=1,
            page_size=2,
            keyword="python",
            category=SkillCategory.PROGRAMMING_LANGUAGE,
            skill_status=ReviewStatus.DRAFT,
        )
    )

    assert result["success"] is True
    assert result["data"]["total"] == 3
    assert [item["skill_id"] for item in result["data"]["items"]] == [
        "skill_python",
        "skill_rag",
    ]


def test_create_endpoint_returns_created_skill() -> None:
    service = MagicMock(spec=SkillService)
    service.create = AsyncMock(
        return_value=SkillMutationResult(skill_id="skill_python", status="draft")
    )
    payload = CreateSkillRequest(
        skill_name="Python",
        category="programming_language",
        aliases=["Python 编程"],
    )

    result = asyncio.run(create_skill(payload, service))

    assert not isinstance(result, JSONResponse)
    assert result["success"] is True
    assert result["data"] == {"skill_id": "skill_python", "status": "draft"}


def test_create_endpoint_rejects_duplicate_skill() -> None:
    service = MagicMock(spec=SkillService)
    service.create = AsyncMock(side_effect=SkillAlreadyExistsError())
    payload = CreateSkillRequest(
        skill_name="Python",
        category="programming_language",
    )

    result = asyncio.run(create_skill(payload, service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "SKILL_ALREADY_EXISTS"


def test_merge_endpoint_maps_errors_and_success() -> None:
    payload = MergeSkillsRequest(
        target_skill_id="skill_python",
        merged_skill_ids=["skill_old"],
        reason="同义技能",
    )
    service = MagicMock(spec=SkillService)
    service.merge = AsyncMock(side_effect=SkillNotFoundError())

    missing = asyncio.run(merge_skills(payload, service))

    assert isinstance(missing, JSONResponse)
    assert missing.status_code == 404

    service.merge = AsyncMock(side_effect=SkillMergeConflictError())
    conflict = asyncio.run(merge_skills(payload, service))
    assert isinstance(conflict, JSONResponse)
    assert conflict.status_code == 409

    service.merge = AsyncMock(
        return_value=MergeSkillsResult(
            target_skill_id="skill_python",
            merged_skill_ids=["skill_old"],
            status="succeeded",
            migrated_alias_count=1,
            migrated_relation_count=2,
            migrated_evidence_count=3,
            collapsed_relation_count=4,
        )
    )
    success = asyncio.run(merge_skills(payload, service))
    assert success["data"]["migrated_alias_count"] == 1


def test_invalid_skill_requests_use_contract_error_envelope() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/skills",
        json={"skill_name": "", "category": "unknown"},
    )

    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_openapi_declares_skill_response_models() -> None:
    schema = create_app().openapi()
    operations = schema["paths"]["/api/v1/skills"]
    merge_operation = schema["paths"]["/api/v1/skills/merge"]["post"]

    assert operations["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/SkillListResponse"}
    assert operations["post"]["responses"]["201"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/SkillMutationResponse"}
    assert merge_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/MergeSkillsResponse"}
    assert "422" not in operations["get"]["responses"]
    assert "422" not in operations["post"]["responses"]
    assert "422" not in merge_operation["responses"]

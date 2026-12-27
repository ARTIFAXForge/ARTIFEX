"""Workspace Core write guards against a real PostgreSQL dialect."""

from __future__ import annotations

import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.models.data_source import DataSource
from artifex.models.identity import Organization, Workspace
from artifex.models.resume import ResumeSkill
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres import create_postgres_engine
from artifex.storage.postgres.job_skills import JobSkillRepository, SkillProposal
from artifex.storage.postgres.resumes import (
    ResumeAutoSkillProposal,
    ResumeRepository,
)
from artifex.storage.postgres.workspace_scope import (
    WorkspaceScopeViolation,
    set_workspace_scope,
)


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database")
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("Integration tests refuse a production environment")
    database = (
        settings.mysql_db
        if settings.db_dialect == "mysql"
        else settings.postgres_db
    )
    if "test" not in database.casefold():
        pytest.fail("Integration tests require the isolated database name to contain 'test'")
    return settings


def test_core_writes_and_auto_skill_stay_in_the_active_workspace() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        organization_id = f"org_scope_{suffix}"
        workspace_id = f"ws_scope_{suffix}"
        other_workspace_id = f"ws_scope_other_{suffix}"
        source_id = f"src_scope_{suffix}"
        normalized_skill = f"scope_skill_{suffix}"

        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                session = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    session.add(
                        Organization(
                            organization_id=organization_id,
                            name="Workspace Scope Integration",
                            slug=f"workspace-scope-{suffix}",
                        )
                    )
                    session.add_all(
                        [
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Workspace Scope One",
                                slug="one",
                            ),
                            Workspace(
                                workspace_id=other_workspace_id,
                                organization_id=organization_id,
                                name="Workspace Scope Two",
                                slug="two",
                            ),
                        ]
                    )
                    await session.flush()
                    set_workspace_scope(session, workspace_id)

                    values = {
                        "source_id": source_id,
                        "name": "Scoped Source",
                        "source_type": "manual",
                        "trust_level": "medium",
                    }
                    with pytest.raises(WorkspaceScopeViolation, match="Core INSERT"):
                        await session.execute(
                            postgres_insert(DataSource).values(**values)
                        )
                    with pytest.raises(WorkspaceScopeViolation, match="Core INSERT"):
                        await session.execute(
                            postgres_insert(DataSource).values(
                                **values,
                                workspace_id=other_workspace_id,
                            )
                        )

                    await session.execute(
                        postgres_insert(DataSource).values(
                            **values,
                            workspace_id=workspace_id,
                        )
                    )
                    with pytest.raises(WorkspaceScopeViolation, match="UPSERT"):
                        await session.execute(
                            postgres_insert(DataSource)
                            .values(**values, workspace_id=workspace_id)
                            .on_conflict_do_update(
                                index_elements=[DataSource.source_id],
                                set_={"workspace_id": other_workspace_id},
                            )
                        )
                    with pytest.raises(WorkspaceScopeViolation, match="Core UPDATE"):
                        await session.execute(
                            update(DataSource)
                            .where(DataSource.source_id == source_id)
                            .values(workspace_id=other_workspace_id)
                        )

                    skill = await ResumeRepository(session).get_or_create_auto_skill(
                        resume_skill_id=f"rskill_{suffix}",
                        name="Scoped Skill",
                        normalized_name=normalized_skill,
                        category="software_development",
                    )
                    assert skill.workspace_id == workspace_id
                    stored_skill = await session.scalar(
                        select(ResumeSkill).where(
                            ResumeSkill.normalized_name == normalized_skill
                        )
                    )
                    assert stored_skill is not None
                    assert stored_skill.workspace_id == workspace_id

                    second_normalized_skill = f"scope_skill_second_{suffix}"
                    resume_skills = await ResumeRepository(
                        session
                    ).get_or_create_auto_skills(
                        (
                            ResumeAutoSkillProposal(
                                resume_skill_id=f"rskill_existing_{suffix}",
                                name="Scoped Skill",
                                normalized_name=normalized_skill,
                                category="software_development",
                            ),
                            ResumeAutoSkillProposal(
                                resume_skill_id=f"rskill_second_{suffix}",
                                name="Second Scoped Skill",
                                normalized_name=second_normalized_skill,
                                category="data_ai",
                            ),
                        )
                    )
                    assert resume_skills[normalized_skill].resume_skill_id == (
                        skill.resume_skill_id
                    )
                    assert (
                        resume_skills[second_normalized_skill].workspace_id
                        == workspace_id
                    )

                    direct_name = f"direct_{suffix}"
                    alias_name = f"alias_{suffix}"
                    alias_target_name = f"alias_target_{suffix}"
                    direct_skill = Skill(
                        skill_id=f"skill_direct_{suffix}",
                        workspace_id=workspace_id,
                        name="Direct Skill",
                        normalized_name=direct_name,
                        category="software_development",
                        status="published",
                    )
                    alias_target = Skill(
                        skill_id=f"skill_alias_target_{suffix}",
                        workspace_id=workspace_id,
                        name="Alias Target",
                        normalized_name=alias_target_name,
                        category="data_ai",
                        status="published",
                    )
                    session.add_all((direct_skill, alias_target))
                    await session.flush()
                    session.add(
                        SkillAlias(
                            workspace_id=workspace_id,
                            skill_id=alias_target.skill_id,
                            alias="Alias Skill",
                            normalized_alias=alias_name,
                            source="integration_test",
                        )
                    )
                    await session.flush()

                    created_name = f"created_{suffix}"
                    resolved = await JobSkillRepository(session).ensure_skills(
                        (
                            SkillProposal(
                                proposed_skill_id=f"skill_unused_{suffix}",
                                name="Direct Skill",
                                normalized_name=direct_name,
                                category="software_development",
                            ),
                            SkillProposal(
                                proposed_skill_id=f"skill_alias_unused_{suffix}",
                                name="Alias Skill",
                                normalized_name=alias_name,
                                category="data_ai",
                            ),
                            SkillProposal(
                                proposed_skill_id=f"skill_created_{suffix}",
                                name="Created Skill",
                                normalized_name=created_name,
                                category="domain_knowledge",
                            ),
                        )
                    )
                    assert resolved[direct_name].skill_id == direct_skill.skill_id
                    assert resolved[alias_name].skill_id == alias_target.skill_id
                    assert resolved[created_name].skill_id == f"skill_created_{suffix}"
                    assert resolved[created_name].workspace_id == workspace_id
                finally:
                    await session.close()
                    if transaction.is_active:
                        await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())

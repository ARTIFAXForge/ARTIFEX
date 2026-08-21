"""Verify the matching request contract and manual skill-name resolution.

Run from ``backend/``::

    uv run python tools/audit_matching_contract.py
    uv run python tools/audit_matching_contract.py --database \
        --workspace-id ws_default

The default checks are side-effect free. ``--database`` opens a read-only
PostgreSQL transaction and verifies that the matching repository resolves an
active canonical skill name (and an alias when available) inside one Workspace.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, text
import yaml

from artifex.api.schemas.matching import CreateMatchRequest
from artifex.core.settings import Settings
from artifex.main import create_app
from artifex.models.enums import ReviewStatus
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
STATIC_OPENAPI = REPOSITORY_ROOT / "contracts" / "api" / "openapi.yaml"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="验证匹配请求不会静默忽略输入，并可按技能名称解析",
    )
    parser.add_argument(
        "--database",
        action="store_true",
        help="额外对配置的 PostgreSQL 执行只读技能名称解析检查",
    )
    parser.add_argument(
        "--workspace-id",
        help="数据库检查使用的 Workspace；默认使用 ARTIFEX_AUTH_DEV_WORKSPACE_ID",
    )
    return parser.parse_args(argv)


def verify_request_validation() -> dict[str, int]:
    invalid_payloads: tuple[dict[str, Any], ...] = (
        {"target_job_id": "job_1"},
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "candidate_skills": [{"skill_id": "skill_python"}],
        },
        {
            "target_job_id": "job_1",
            "candidate_skills": [{"years_experience": -1}],
        },
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "options": {"include_recommendations": True},
        },
        {
            "target_job_id": "job_1",
            "resume_id": "resume_1",
            "options": {"include_learning_path": True},
        },
    )
    accepted_invalid: list[dict[str, Any]] = []
    for payload in invalid_payloads:
        try:
            CreateMatchRequest.model_validate(payload)
        except ValidationError:
            continue
        accepted_invalid.append(payload)
    if accepted_invalid:
        raise AssertionError(
            "matching request accepted ignored or ambiguous inputs: "
            + json.dumps(accepted_invalid, ensure_ascii=False, sort_keys=True)
        )

    CreateMatchRequest.model_validate({
        "target_job_id": "job_1",
        "candidate_skills": [
            {
                "skill_name": "Python",
                "source": "project_experience",
                "years_experience": 3,
            }
        ],
        "options": {
            "include_recommendations": False,
            "include_learning_path": False,
        },
    })
    return {"invalid_rejected": len(invalid_payloads), "valid_accepted": 1}


def verify_openapi_alignment() -> dict[str, int]:
    static = yaml.safe_load(STATIC_OPENAPI.read_text(encoding="utf-8"))
    runtime = create_app().openapi()
    static_schemas = static["components"]["schemas"]
    runtime_schemas = runtime["components"]["schemas"]
    pairs = {
        "MatchedSkill": "MatchedSkill",
        "MatchDetail": "MatchResult",
        "MatchListItem": "MatchListItem",
        "RecommendationItem": "RecommendationItem",
        "Recommendation": "Recommendation",
        "LearningPathStep": "LearningPathStep",
        "LearningPath": "LearningPath",
    }
    for runtime_name, static_name in pairs.items():
        runtime_schema = runtime_schemas[runtime_name]
        static_schema = static_schemas[static_name]
        if set(runtime_schema["properties"]) != set(static_schema["properties"]):
            raise AssertionError(f"{runtime_name} property set drifted")
        if set(runtime_schema["required"]) != set(static_schema["required"]):
            raise AssertionError(f"{runtime_name} required fields drifted")
        if runtime_schema.get("additionalProperties") is not False:
            raise AssertionError(f"{runtime_name} accepts extra response fields")
        if static_schema.get("additionalProperties") is not False:
            raise AssertionError(f"static {static_name} accepts extra response fields")
    return {"aligned_components": len(pairs)}


async def verify_database_resolution(workspace_id: str) -> dict[str, Any]:
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine)
    try:
        async with session_factory() as session:
            async with session.begin():
                await session.execute(text("SET TRANSACTION READ ONLY"))
                set_workspace_scope(session, workspace_id)
                skill = await session.scalar(
                    select(Skill)
                    .where(Skill.status != ReviewStatus.ARCHIVED.value)
                    .order_by(Skill.skill_id)
                    .limit(1)
                )
                if skill is None:
                    raise LookupError(
                        f"Workspace {workspace_id} 没有可用于检查的有效技能"
                    )
                repository = JobRepository(session)
                resolved = await repository.get_skills_by_normalized_names(
                    [skill.normalized_name]
                )
                if resolved.get(skill.normalized_name) is not skill:
                    raise AssertionError("canonical skill-name resolution failed")

                alias = await session.scalar(
                    select(SkillAlias)
                    .join(Skill, Skill.skill_id == SkillAlias.skill_id)
                    .where(Skill.status != ReviewStatus.ARCHIVED.value)
                    .order_by(SkillAlias.alias_id)
                    .limit(1)
                )
                alias_checked = False
                if alias is not None:
                    alias_result = await repository.get_skills_by_normalized_names(
                        [alias.normalized_alias]
                    )
                    if alias_result.get(alias.normalized_alias) is None:
                        raise AssertionError("skill-alias resolution failed")
                    alias_checked = True
                return {
                    "workspace_id": workspace_id,
                    "canonical_skill_checked": True,
                    "alias_checked": alias_checked,
                    "transaction": "read_only",
                }
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    report: dict[str, Any] = {
        "request": verify_request_validation(),
        "openapi": verify_openapi_alignment(),
    }
    if args.database:
        settings = Settings()
        workspace_id = args.workspace_id or settings.auth_dev_workspace_id
        report["database"] = asyncio.run(
            verify_database_resolution(workspace_id)
        )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

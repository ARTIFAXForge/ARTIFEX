"""Verify new job versions only reference published occupation fields."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

from artifex.models.job import Job
from artifex.models.occupation_field import OccupationField
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.job_service import JobService


class _FixedJobNumberGenerator:
    async def next(self) -> str:
        return "JOB-999999"


async def _manual_creation_is_blocked() -> bool:
    repository = MagicMock()
    repository.check_field_is_active = AsyncMock(return_value=False)
    repository.check_skills_exist = AsyncMock(return_value=[])
    repository.check_evidences_exist = AsyncMock(return_value=[])
    repository.flush = AsyncMock()
    service = JobService(
        repository,
        MagicMock(),
        job_number_generator=_FixedJobNumberGenerator(),
    )
    try:
        await service.create_draft(
            job_name="归档领域岗位",
            field="archived_field",
            definition="不应被创建",
            required_skills=[],
            preferred_skills=[],
            core_responsibilities=[],
            application_scenarios=[],
        )
    except LookupError:
        return True
    return False


async def _extraction_projection_is_blocked() -> bool:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="archived_field",
            display_name="已归档领域",
            status="archived",
        )
    )
    repository = MagicMock()
    repository.get_current_job_version = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    job = Job(
        job_id="job_audit",
        job_number="JOB-999998",
        normalized_name="audit_job",
        field="archived_field",
        level="senior",
        status="published",
        current_version=1,
    )
    try:
        await service._apply_relational_projection(
            job=job,
            payload={
                "title": "审计岗位",
                "field": "archived_field",
                "level": "senior",
                "definition": {"text": "不应被投影"},
                "skills": [],
                "responsibilities": [],
                "application_scenarios": [],
            },
            change_reason=None,
            source="ai",
        )
    except ValueError:
        return True
    return False


async def _main() -> int:
    checks = {
        "manual_creation_blocked": await _manual_creation_is_blocked(),
        "extraction_projection_blocked": await _extraction_projection_is_blocked(),
    }
    passed = all(checks.values())
    print(json.dumps({"audit": "active_field_references", "checks": checks, "passed": passed}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))

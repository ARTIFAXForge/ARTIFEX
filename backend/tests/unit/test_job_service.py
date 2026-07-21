from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.api.schemas.job import JobSkillInput as JobSkillRequest
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobService,
    JobSkillInput,
)


def test_create_skills_persists_evidence_links() -> None:
    repository = MagicMock()
    repository.flush = AsyncMock()
    service = JobService(repository, MagicMock())

    asyncio.run(
        service._create_skills(
            "jv_001",
            [
                JobSkillInput(
                    skill_id="skill_python",
                    weight=1.0,
                    confidence=0.9,
                    evidence_ids=["evidence_001", "evidence_002"],
                )
            ],
            [],
        )
    )

    assert repository.add_skill.call_count == 1
    assert repository.add_skill_evidence.call_count == 2
    assert {
        call.args[0].evidence_id
        for call in repository.add_skill_evidence.call_args_list
    } == {"evidence_001", "evidence_002"}
    assert repository.flush.await_count == 1


@pytest.mark.parametrize(
    "evidence_ids",
    [[], ["evidence_001", "evidence_001"]],
)
def test_job_skill_request_rejects_empty_or_duplicate_evidence_ids(
    evidence_ids: list[str],
) -> None:
    with pytest.raises(ValueError):
        JobSkillRequest(
            skill_id="skill_python",
            weight=1.0,
            confidence=0.9,
            evidence_ids=evidence_ids,
        )


def test_validate_evidences_rejects_unknown_references() -> None:
    repository = MagicMock()
    repository.check_evidences_exist = AsyncMock(return_value=["evidence_001"])
    service = JobService(repository, MagicMock())

    with pytest.raises(EvidenceNotFoundError, match="evidence_002"):
        asyncio.run(
            service._validate_evidences_exist(
                [
                    JobSkillInput(
                        skill_id="skill_python",
                        weight=1.0,
                        confidence=0.9,
                        evidence_ids=["evidence_001", "evidence_002"],
                    )
                ]
            )
        )

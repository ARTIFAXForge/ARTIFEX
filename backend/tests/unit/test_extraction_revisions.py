from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.extraction.limits import (
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_MUTATION_REASON_CHARS,
    MAX_EXTRACTION_RESPONSIBILITIES,
    MAX_EXTRACTION_SCENARIOS,
    MAX_EXTRACTION_SKILLS,
    MAX_EXTRACTION_TEXT_CHARS,
    MAX_EXTRACTION_WARNINGS,
)
from artifex.extraction.revisions import (
    CURRENT_EXTRACTION_SCHEMA_VERSION,
    build_diff,
    diff_summary,
    normalize_payload,
    payload_digest,
    upgrade_payload,
)
from artifex.models.enums import ReviewStatus
from artifex.models.extraction import (
    ExtractionRevision,
    ExtractionRevisionIdempotency,
)
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSource,
    JobVersionSkill,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.ontology.extraction_revision import (
    ExtractionMutationResult,
    ExtractionRevisionConflictError,
    ExtractionRevisionService,
    ExtractionValidationError,
)


def payload(
    *, title: str = "Python 工程师", skills: list[dict[str, object]] | None = None
) -> dict[str, object]:
    return {
        "title": title,
        "field": "software_development",
        "level": "senior",
        "definition": {
            "text": "负责后端服务。",
            "confidence": 0.9,
            "evidence_ids": ["ev_1"],
        },
        "responsibilities": [],
        "application_scenarios": [],
        "skills": skills
        if skills is not None
        else [
            {
                "skill_id": "skill_python",
                "name": "Python",
                "required": True,
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": ["ev_1"],
                "category": "software_development",
            }
        ],
        "overall_confidence": 0.9,
        "warnings": [],
    }


def test_normalization_is_canonical_and_digest_stable() -> None:
    first = payload(
        skills=[
            {
                "skill_id": "skill_z",
                "name": " Docker ",
                "required": True,
                "weight": 0.7,
                "confidence": 0.8,
                "evidence_ids": ["ev_2", "ev_1"],
            },
            {
                "skill_id": "skill_a",
                "name": "Ｐｙｔｈｏｎ",
                "required": True,
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": ["ev_1"],
            },
        ]
    )
    second = payload(
        skills=[
            {
                "skill_id": "skill_a",
                "name": "Python",
                "required": True,
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": ["ev_1"],
            },
            {
                "skill_id": "skill_z",
                "name": "Docker",
                "required": True,
                "weight": 0.7,
                "confidence": 0.8,
                "evidence_ids": ["ev_1", "ev_2"],
            },
        ]
    )

    normalized_first = normalize_payload(first)
    normalized_second = normalize_payload(second)

    assert normalized_first == normalized_second
    assert payload_digest(first) == payload_digest(second)
    assert [item["skill_id"] for item in normalized_first["skills"]] == [
        "skill_a",
        "skill_z",
    ]


@pytest.mark.parametrize(
    "candidate",
    (
        payload(title="x" * 301),
        payload(
            skills=[
                {
                    "skill_id": "skill_oversized",
                    "name": "x" * 201,
                    "required": True,
                    "weight": 0.9,
                    "confidence": 0.9,
                    "evidence_ids": [],
                }
            ]
        ),
    ),
)
def test_normalization_rejects_values_that_cannot_be_projected(
    candidate: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="too_long"):
        normalize_payload(candidate)


@pytest.mark.parametrize(
    ("field_name", "limit"),
    [
        ("responsibilities", MAX_EXTRACTION_RESPONSIBILITIES),
        ("application_scenarios", MAX_EXTRACTION_SCENARIOS),
        ("skills", MAX_EXTRACTION_SKILLS),
        ("warnings", MAX_EXTRACTION_WARNINGS),
    ],
)
def test_normalization_rejects_oversized_payload_collections(
    field_name: str,
    limit: int,
) -> None:
    candidate = payload()
    samples: dict[str, object] = {
        "responsibilities": {
            "text": "开发服务",
            "confidence": 0.9,
            "evidence_ids": [],
        },
        "application_scenarios": {
            "text": "生产系统",
            "confidence": 0.9,
            "evidence_ids": [],
        },
        "skills": candidate["skills"][0],  # type: ignore[index]
        "warnings": "需要人工复核",
    }
    candidate[field_name] = [samples[field_name]] * (limit + 1)

    with pytest.raises(ValueError, match="too_long"):
        normalize_payload(candidate)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("text", "定" * (MAX_EXTRACTION_TEXT_CHARS + 1)),
        (
            "evidence_ids",
            [f"ev_{index}" for index in range(MAX_EXTRACTION_EVIDENCE_REFERENCES + 1)],
        ),
    ],
    ids=("oversized_text", "too_many_evidence_ids"),
)
def test_normalization_rejects_oversized_nested_evidence_inputs(
    field_name: str,
    value: object,
) -> None:
    candidate = payload()
    candidate["definition"][field_name] = value  # type: ignore[index]

    with pytest.raises(ValueError, match="too_long"):
        normalize_payload(candidate)


def test_revision_service_rejects_oversized_payload_before_database_read() -> None:
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock()
    service = ExtractionRevisionService(
        MagicMock(),
        repository,
        MagicMock(),
        MagicMock(),
    )
    candidate = payload()
    candidate["definition"]["text"] = "定" * (MAX_EXTRACTION_TEXT_CHARS + 1)  # type: ignore[index]

    with pytest.raises(ExtractionValidationError, match="too_long"):
        asyncio.run(
            service.create_human_revision(
                job_id="job_1",
                payload=candidate,
                expected_revision_no=1,
                idempotency_key="request-1",
                change_reason="人工修订",
                actor_id="user_1",
            )
        )

    repository.get_job_for_update.assert_not_awaited()


def test_revision_service_rejects_oversized_reason_before_database_read() -> None:
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock()
    service = ExtractionRevisionService(
        MagicMock(),
        repository,
        MagicMock(),
        MagicMock(),
    )

    with pytest.raises(ExtractionValidationError, match="change_reason"):
        asyncio.run(
            service.create_human_revision(
                job_id="job_1",
                payload=payload(),
                expected_revision_no=1,
                idempotency_key="request-1",
                change_reason="修" * (MAX_EXTRACTION_MUTATION_REASON_CHARS + 1),
                actor_id="user_1",
            )
        )

    repository.get_job_for_update.assert_not_awaited()


def test_normalization_deduplicates_skill_identity_and_merges_evidence() -> None:
    normalized = normalize_payload(
        payload(
            skills=[
                {
                    "skill_id": "skill_python",
                    "name": " Python ",
                    "required": False,
                    "weight": 0.7,
                    "confidence": 0.8,
                    "evidence_ids": ["ev_1"],
                },
                {
                    "skill_id": "skill_python",
                    "name": "Python",
                    "required": True,
                    "weight": 0.9,
                    "confidence": 0.95,
                    "evidence_ids": ["ev_2", "ev_1"],
                },
            ]
        )
    )

    assert len(normalized["skills"]) == 1
    assert normalized["skills"][0]["required"] is True
    assert normalized["skills"][0]["weight"] == 0.9
    assert normalized["skills"][0]["evidence_ids"] == ["ev_1", "ev_2"]


def test_normalization_keeps_optional_manual_evidence_texts() -> None:
    candidate = payload(
        skills=[
            {
                "skill_id": "skill_python",
                "name": "Python",
                "required": True,
                "weight": 0.9,
                "confidence": 0.95,
                "evidence_ids": [],
                "evidence_texts": [
                    " 熟悉 Python 后端开发。 ",
                    "熟悉 Python 后端开发。",
                ],
            }
        ]
    )
    candidate["definition"]["evidence_texts"] = [" 负责后端服务。 "]  # type: ignore[index]

    normalized = normalize_payload(candidate)

    assert normalized["definition"]["evidence_texts"] == ["负责后端服务。"]  # type: ignore[index]
    assert normalized["skills"][0]["evidence_ids"] == []  # type: ignore[index]
    assert normalized["skills"][0]["evidence_texts"] == ["熟悉 Python 后端开发。"]  # type: ignore[index]


def test_evidence_validation_rejects_ids_not_owned_by_the_job() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
    service = ExtractionRevisionService(
        session,
        MagicMock(),
        MagicMock(),
        MagicMock(),
    )
    candidate = payload(skills=[])
    candidate["definition"]["evidence_ids"] = ["ev_other_job"]  # type: ignore[index]

    with pytest.raises(
        ExtractionValidationError,
        match="Evidence 不存在或不属于当前岗位: ev_other_job",
    ):
        asyncio.run(
            service._validate_evidence_references(
                candidate,
                job_id="job_1",
            )
        )

    statement = session.scalars.await_args.args[0]
    assert "job_versions.job_id" in str(statement)
    assert "job_version_sources" in str(statement)
    assert "job_skill_evidences" in str(statement)
    assert "job_1" in statement.compile().params.values()


def test_evidence_validation_accepts_ids_from_the_job_sources() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=["ev_own_job"]))
    )
    service = ExtractionRevisionService(
        session,
        MagicMock(),
        MagicMock(),
        MagicMock(),
    )
    candidate = payload(skills=[])
    candidate["definition"]["evidence_ids"] = ["ev_own_job"]  # type: ignore[index]

    asyncio.run(
        service._validate_evidence_references(
            candidate,
            job_id="job_1",
        )
    )


def test_evidence_validation_accepts_ids_linked_to_the_job_skills() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=["ev_linked_skill"]))
    )
    service = ExtractionRevisionService(
        session,
        MagicMock(),
        MagicMock(),
        MagicMock(),
    )
    candidate = payload()
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]
    candidate["skills"][0]["evidence_ids"] = ["ev_linked_skill"]  # type: ignore[index]

    asyncio.run(
        service._validate_evidence_references(
            candidate,
            job_id="job_1",
        )
    )

    statement = session.scalars.await_args.args[0]
    assert "job_skill_evidences" in str(statement)
    assert "job_version_skills" in str(statement)


def test_evidence_validation_accepts_verified_ecosystem_candidate_binding() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=["ecand_novagraph"]))
    )
    session.execute = AsyncMock(
        return_value=MagicMock(
            all=MagicMock(return_value=[("ecand_novagraph", "eco_ev_novagraph")])
        )
    )
    service = ExtractionRevisionService(
        session,
        MagicMock(),
        MagicMock(),
        MagicMock(),
    )
    candidate = payload(
        skills=[
            {
                "skill_id": "skill_novagraph",
                "name": "NovaGraph 任务编排",
                "required": True,
                "weight": 0.8,
                "confidence": 0.9,
                "evidence_ids": [],
                "ecosystem_evidence_ids": ["eco_ev_novagraph"],
                "ecosystem_skill_candidate_ids": ["ecand_novagraph"],
            }
        ]
    )
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]

    asyncio.run(
        service._validate_evidence_references(
            candidate,
            job_id="job_1",
        )
    )

    assert session.scalars.await_count == 1
    assert session.execute.await_count == 1


def test_evidence_validation_rejects_unverified_ecosystem_candidate() -> None:
    session = MagicMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[]))
    )
    service = ExtractionRevisionService(
        session,
        MagicMock(),
        MagicMock(),
        MagicMock(),
    )
    candidate = payload(
        skills=[
            {
                "skill_id": "skill_novagraph",
                "name": "NovaGraph 任务编排",
                "required": True,
                "weight": 0.8,
                "confidence": 0.9,
                "evidence_ids": [],
                "ecosystem_evidence_ids": ["eco_ev_novagraph"],
                "ecosystem_skill_candidate_ids": ["ecand_novagraph"],
            }
        ]
    )
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]

    with pytest.raises(ExtractionValidationError, match="不允许用于正式岗位"):
        asyncio.run(
            service._validate_evidence_references(
                candidate,
                job_id="job_1",
            )
        )


def test_diff_is_skill_aware_and_summary_is_deterministic() -> None:
    before = payload()
    after = payload(
        title="高级 Python 工程师",
        skills=[
            before["skills"][0],  # type: ignore[index]
            {
                "skill_id": "skill_docker",
                "name": "Docker",
                "required": True,
                "weight": 0.7,
                "confidence": 0.8,
                "evidence_ids": ["ev_2"],
            },
        ],
    )

    diff = build_diff(before, after)

    assert diff["changes"][0]["path"] == "/title"  # type: ignore[index]
    assert diff["skills"]["added"][0]["skill_id"] == "skill_docker"  # type: ignore[index]
    assert diff_summary(diff).startswith("岗位名称由")
    assert diff_summary(diff) == diff_summary(build_diff(before, after))


def test_diff_summary_compacts_resolved_evidence_without_dumping_payloads() -> None:
    before = payload(title="电商大数据开发工程师")
    before["responsibilities"] = [
        {
            "text": "参与电商数据工程的设计和研发",
            "confidence": 0.95,
            "evidence_ids": ["ev_1"],
            "evidence_texts": [],
        }
    ]
    after = deepcopy(before)
    after["title"] = "电商大数据开发工程师2"
    evidence_text = "工作职责与工作要求的完整原始岗位文本，不应出现在修订摘要中。"
    after["definition"]["evidence_texts"] = [evidence_text]  # type: ignore[index]
    after["responsibilities"][0]["evidence_texts"] = [evidence_text]  # type: ignore[index]
    after["skills"][0]["evidence_texts"] = [evidence_text]  # type: ignore[index]

    summary = diff_summary(build_diff(before, after))

    assert summary == (
        "更新岗位定义的证据；更新 1 项岗位职责的证据；"
        "岗位名称由“电商大数据开发工程师”修改为“电商大数据开发工程师2”；"
        "更新 1 项技能的证据。"
    )
    assert "evidence_texts" not in summary
    assert evidence_text not in summary


def test_upgrade_payload_does_not_mutate_legacy_shape() -> None:
    legacy = {
        "normalized_title": " Python 工程师 ",
        "field": "software_development",
        "level": {"code": "senior", "label": "高级"},
        "definition": "负责后端服务",
        "responsibilities": ["开发服务"],
        "application_scenarios": [],
        "skills": [
            {
                "skill_id": "skill_python",
                "name": "Python",
                "requirement_type": "required",
                "evidence_ids": ["ev_1"],
            }
        ],
    }

    upgraded = upgrade_payload(legacy, "1.0.0")

    assert legacy["normalized_title"] == " Python 工程师 "
    assert upgraded["title"] == "Python 工程师"
    assert upgraded["level"] == "senior"
    assert upgraded["definition"]["text"] == "负责后端服务"  # type: ignore[index]
    assert upgraded["skills"][0]["required"] is True  # type: ignore[index]


def test_human_noop_is_idempotent_and_does_not_emit_side_effects() -> None:
    session = MagicMock()
    session.flush = AsyncMock()
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(
        return_value=Job(
            job_id="job_1",
            job_number="JOB-000001",
            normalized_name="python_engineer",
            field="software_development",
            level="senior",
            status="published",
            current_version=1,
        )
    )
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_1",
            job_id="job_1",
            version=1,
            job_name="Python 工程师",
            definition="负责后端服务。",
            confidence=0.9,
            review_status="published",
        )
    )
    current = ExtractionRevision(
        revision_id="exrev_1",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=1,
        source="ai",
        created_at=datetime.now(UTC),
        payload=normalize_payload(payload()),
        payload_digest=payload_digest(payload()),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="初始抽取。",
    )
    repository.get_idempotency = AsyncMock(return_value=None)
    repository.get_current_revision = AsyncMock(return_value=current)
    repository.add_idempotency = MagicMock()
    repository.flush = AsyncMock()
    audit = MagicMock()
    outbox = MagicMock()
    service = ExtractionRevisionService(session, repository, audit, outbox)

    result = asyncio.run(
        service.create_human_revision(
            job_id="job_1",
            payload=payload(),
            expected_revision_no=1,
            idempotency_key="req-1",
            change_reason="重复提交",
            actor_id="user_1",
        )
    )

    assert result.changed is False
    assert result.current is current
    repository.add_revision.assert_not_called()
    repository.add_idempotency.assert_called_once()
    audit.record_extraction_revision.assert_not_called()
    outbox.enqueue_extraction_revision_changed.assert_not_called()


def test_idempotency_replay_returns_original_job_version_snapshot() -> None:
    session = MagicMock()
    original_revision = ExtractionRevision(
        revision_id="exrev_original",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=2,
        source="human",
        payload=normalize_payload(payload()),
        payload_digest=payload_digest(payload()),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="人工修改。",
    )
    session.scalar = AsyncMock(side_effect=[original_revision, original_revision])
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(
        return_value=Job(
            job_id="job_1",
            job_number="JOB-000001",
            normalized_name="python_engineer",
            field="software_development",
            level="senior",
            status="published",
            current_version=3,
        )
    )
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_latest",
            job_id="job_1",
            version=3,
            job_name="最新岗位",
            definition="最新定义",
            confidence=0.9,
            review_status="published",
        )
    )
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    request_digest = service._request_digest(
        normalize_payload(payload()),
        expected_revision_no=1,
        expected_revision_id=None,
        source="human",
        change_reason="人工修订",
        restored_from_revision_id=None,
    )
    repository.get_idempotency = AsyncMock(
        return_value=ExtractionRevisionIdempotency(
            request_id="exreq_original",
            job_id="job_1",
            idempotency_key="request-1",
            request_digest=request_digest,
            revision_id="exrev_original",
            changed=True,
            response={
                "changed": True,
                "revision_id": "exrev_original",
                "current_revision_id": "exrev_original",
                "revision_no": 2,
                "job_version_id": "jobv_original",
            },
        )
    )

    result = asyncio.run(
        service.create_human_revision(
            job_id="job_1",
            payload=payload(),
            expected_revision_no=1,
            idempotency_key="request-1",
            change_reason="人工修订",
            actor_id="user_1",
        )
    )

    assert result.revision is original_revision
    assert result.current is original_revision
    assert result.job_version_id == "jobv_original"


def test_idempotency_record_persists_job_version_snapshot() -> None:
    revision = ExtractionRevision(
        revision_id="exrev_2",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=2,
        source="human",
        payload=normalize_payload(payload()),
        payload_digest=payload_digest(payload()),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="人工修改。",
    )

    record = ExtractionRevisionService._idempotency_record(
        job_id="job_1",
        idempotency_key="request-1",
        request_digest="digest",
        result=ExtractionMutationResult(
            changed=True,
            current=revision,
            revision=revision,
            job_version_id="jobv_2",
        ),
    )

    assert record.response["job_version_id"] == "jobv_2"


def test_human_write_fails_closed_on_stale_if_match() -> None:
    repository = MagicMock()
    repository.get_job_for_update = AsyncMock(
        return_value=Job(
            job_id="job_1",
            job_number="JOB-000001",
            normalized_name="python_engineer",
            field="software_development",
            level="senior",
            status="published",
            current_version=1,
        )
    )
    repository.get_current_job_version = AsyncMock(return_value=None)
    repository.get_idempotency = AsyncMock(return_value=None)
    repository.get_current_revision = AsyncMock(
        return_value=MagicMock(revision_no=3, revision_id="exrev_3")
    )
    service = ExtractionRevisionService(
        MagicMock(), repository, MagicMock(), MagicMock()
    )

    with pytest.raises(ExtractionRevisionConflictError):
        asyncio.run(
            service.create_human_revision(
                job_id="job_1",
                payload=payload(title="新标题"),
                expected_revision_no=2,
                idempotency_key="req-1",
                change_reason="过期修改",
                actor_id="user_1",
            )
        )


def test_relational_projection_rejects_archived_catalog_skill() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
            status="published",
        )
    )
    session.scalars = AsyncMock(
        return_value=MagicMock(
            all=MagicMock(
                return_value=[
                    Skill(
                        skill_id="skill_python",
                        name="Python",
                        normalized_name="python",
                        category="software_development",
                        status="archived",
                    )
                ]
            )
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
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )

    with pytest.raises(ExtractionValidationError, match="技能已归档: skill_python"):
        asyncio.run(
            service._apply_relational_projection(
                job=job,
                payload=payload(),
                change_reason=None,
                source="ai",
            )
        )

    session.add.assert_not_called()
    session.execute.assert_not_awaited()
    repository.flush.assert_not_awaited()
    assert job.current_version == 1


def test_relational_projection_rejects_archived_occupation_field() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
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
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )

    with pytest.raises(ExtractionValidationError, match="职业领域不存在或未发布"):
        asyncio.run(
            service._apply_relational_projection(
                job=job,
                payload=payload(skills=[]),
                change_reason=None,
                source="ai",
            )
        )

    statement = session.scalar.await_args.args[0]
    assert ReviewStatus.PUBLISHED.value in statement.compile().params.values()
    assert statement._for_update_arg is not None
    session.add.assert_not_called()
    session.execute.assert_not_awaited()
    repository.flush.assert_not_awaited()
    assert job.current_version == 1


def test_revision_rejects_unknown_job_version_before_writing() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    repository = MagicMock()
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_1",
            job_id="job_1",
            version=1,
            job_name="Python 工程师",
            definition="负责后端服务。",
            confidence=0.9,
            review_status="published",
        )
    )
    repository.get_current_revision = AsyncMock(return_value=None)
    repository.add_revision = MagicMock()
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    candidate = payload(skills=[])
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]
    original_revision_no = job.extraction_revision_no

    with pytest.raises(ExtractionValidationError, match="关联的岗位版本不存在"):
        asyncio.run(
            service.create_ai_revision(
                job_id="job_1",
                payload=candidate,
                base_revision_id=None,
                run_id="run_1",
                source_revision_id="source_1",
                source_content_digest="digest_1",
                job_version_id="jobv_missing",
            )
        )

    repository.add_revision.assert_not_called()
    repository.flush.assert_not_awaited()
    assert job.current_extraction_revision_id is None
    assert job.extraction_revision_no == original_revision_no


def test_relational_projection_persists_complete_job_version_snapshot() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    source_row = JobVersionSource(
        job_version_id="jobv_1",
        raw_posting_id="raw_1",
        contribution_weight=None,
    )
    skill = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="draft",
    )
    session.scalars = AsyncMock(
        side_effect=[
            MagicMock(all=MagicMock(return_value=[skill])),
            MagicMock(all=MagicMock(return_value=[source_row])),
        ]
    )
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
            status="published",
        )
    )
    repository = MagicMock()
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_1",
            job_id="job_1",
            version=1,
            job_name="旧岗位名称",
            definition="旧定义",
            confidence=0.8,
            review_status="published",
        )
    )
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="old_job",
        field="software_development",
        level="intermediate",
        status="published",
        current_version=1,
    )
    candidate = payload()
    candidate["skills"][0]["evidence_ids"] = [  # type: ignore[index]
        "ev_2",
        "ev_1",
        "ev_1",
    ]
    candidate["responsibilities"] = [
        {"text": "开发服务", "confidence": 0.8, "evidence_ids": ["ev_1"]}
    ]
    candidate["application_scenarios"] = [
        {"text": "高并发平台", "confidence": 0.9, "evidence_ids": ["ev_2"]}
    ]

    job_version_id = asyncio.run(
        service._apply_relational_projection(
            job=job,
            payload=candidate,
            change_reason="人工修订",
            source="human",
        )
    )

    added = [call.args[0] for call in session.add.call_args_list]
    added.extend(list(session.add_all.call_args.args[0]))
    version = next(item for item in added if isinstance(item, JobVersion))
    source = next(item for item in added if isinstance(item, JobVersionSource))
    relation = next(item for item in added if isinstance(item, JobVersionSkill))
    evidences = [item for item in added if isinstance(item, JobSkillEvidence)]
    responsibility = next(item for item in added if isinstance(item, JobResponsibility))
    scenario = next(item for item in added if isinstance(item, JobScenario))
    assert job_version_id == version.job_version_id
    assert version.version == 2
    assert version.job_name == "Python 工程师"
    assert source.job_version_id == version.job_version_id
    assert source.raw_posting_id == "raw_1"
    assert relation.job_version_id == version.job_version_id
    assert relation.skill_id == "skill_python"
    assert [item.evidence_id for item in evidences] == ["ev_1", "ev_2"]
    assert responsibility.content == "开发服务"
    assert responsibility.sort_order == 0
    assert scenario.content == "高并发平台"
    assert scenario.sort_order == 0
    assert job.current_version == 2
    assert job.published_version == 2
    assert job.normalized_name == "python 工程师"
    assert job.level == "senior"
    assert skill.status == ReviewStatus.PUBLISHED.value
    session.execute.assert_awaited_once()
    repository.flush.assert_awaited()


def test_relational_projection_creates_missing_ai_skill() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
            status="published",
        )
    )
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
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
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=0,
    )

    asyncio.run(
        service._apply_relational_projection(
            job=job,
            payload=payload(),
            change_reason=None,
            source="ai",
        )
    )

    added = [call.args[0] for call in session.add.call_args_list]
    created_skill = next(item for item in added if isinstance(item, Skill))
    relation = next(item for item in added if isinstance(item, JobVersionSkill))
    assert created_skill.skill_id == "skill_python"
    assert created_skill.normalized_name == "python"
    assert created_skill.status == ReviewStatus.PUBLISHED.value
    assert relation.skill_id == created_skill.skill_id
    assert repository.flush.await_count == 2


def test_relational_projection_locks_catalog_skills_in_one_query() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
            status="published",
        )
    )
    skill_rows = [
        Skill(
            skill_id=f"skill_{index:02d}",
            name=f"Skill {index:02d}",
            normalized_name=f"skill {index:02d}",
            category="software_development",
            status="published",
        )
        for index in range(20)
    ]
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=skill_rows))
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
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=0,
    )
    candidate = payload(
        skills=[
            {
                "skill_id": skill.skill_id,
                "name": skill.name,
                "required": True,
                "weight": 0.9,
                "confidence": 0.9,
                "evidence_ids": [],
                "category": skill.category,
            }
            for skill in skill_rows
        ]
    )

    asyncio.run(
        service._apply_relational_projection(
            job=job,
            payload=candidate,
            change_reason=None,
            source="human",
        )
    )

    assert session.scalars.await_count == 1
    skill_query = session.scalars.await_args.args[0]
    assert skill_query._for_update_arg is not None
    relations = [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], JobVersionSkill)
    ]
    assert len(relations) == 20


def test_relational_projection_rejects_missing_human_skill_before_writing() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(
        return_value=OccupationField(
            code="software_development",
            display_name="软件开发",
            status="published",
        )
    )
    session.scalars = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
    repository = MagicMock()
    repository.get_current_job_version = AsyncMock()
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )

    with pytest.raises(ExtractionValidationError, match="技能不存在: skill_python"):
        asyncio.run(
            service._apply_relational_projection(
                job=job,
                payload=payload(),
                change_reason="人工修订",
                source="human",
            )
        )

    session.add.assert_not_called()
    session.execute.assert_not_awaited()
    repository.get_current_job_version.assert_not_awaited()
    repository.flush.assert_not_awaited()


def test_create_human_revision_persists_revision_projection_and_side_effects() -> None:
    session = MagicMock()
    repository = MagicMock()
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_1",
            job_id="job_1",
            version=1,
            job_name="旧岗位名称",
            definition="旧定义",
            confidence=0.8,
            review_status="published",
        )
    )
    current_payload = payload(title="旧岗位名称", skills=[])
    current_payload["definition"]["evidence_ids"] = []  # type: ignore[index]
    current = ExtractionRevision(
        revision_id="exrev_1",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=1,
        source="ai",
        payload=normalize_payload(current_payload),
        payload_digest=payload_digest(current_payload),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="初始抽取。",
        source_revision_id="source_1",
        source_content_digest="digest_1",
    )
    repository.get_idempotency = AsyncMock(return_value=None)
    repository.get_current_revision = AsyncMock(return_value=current)
    repository.get_latest_revision_no = AsyncMock(return_value=1)
    repository.add_revision = MagicMock()
    repository.add_idempotency = MagicMock()
    repository.upsert_graph_projection_state = AsyncMock()
    repository.flush = AsyncMock()
    audit = MagicMock()
    outbox = MagicMock()
    service = ExtractionRevisionService(session, repository, audit, outbox)
    service._apply_relational_projection = AsyncMock(return_value="jobv_2")
    candidate = payload(skills=[])
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]

    result = asyncio.run(
        service.create_human_revision(
            job_id="job_1",
            payload=candidate,
            expected_revision_no=1,
            idempotency_key="request-1",
            change_reason="人工修订",
            actor_id="user_1",
            request_id="trace-1",
        )
    )

    revision = repository.add_revision.call_args.args[0]
    assert result.changed is True
    assert result.current is revision
    assert result.revision is revision
    assert result.job_version_id == "jobv_2"
    assert revision.revision_no == 2
    assert revision.parent_revision_id == "exrev_1"
    assert revision.source_revision_id == "source_1"
    assert revision.source_content_digest == "digest_1"
    assert job.current_extraction_revision_id == revision.revision_id
    assert job.extraction_revision_no == 2
    repository.upsert_graph_projection_state.assert_awaited_once_with(
        job_id="job_1",
        revision_no=2,
        revision_id=revision.revision_id,
    )
    audit.record_extraction_revision.assert_called_once()
    outbox.enqueue_extraction_revision_changed.assert_called_once_with(
        job_id="job_1",
        revision_id=revision.revision_id,
        revision_no=2,
    )
    outbox.enqueue_job_published.assert_called_once_with(
        job_id="job_1",
        job_version_id="jobv_2",
    )
    outbox.enqueue_job_quality_scoring_requested.assert_called_once_with(
        job_id="job_1",
        job_version_id="jobv_2",
        revision_id=revision.revision_id,
    )
    idempotency = repository.add_idempotency.call_args.args[0]
    assert idempotency.response["job_version_id"] == "jobv_2"
    assert repository.flush.await_count == 2


def test_revision_allocation_uses_persisted_max_when_current_pointer_lags() -> None:
    session = MagicMock()
    repository = MagicMock()
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_current_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_1",
            job_id="job_1",
            version=1,
            job_name="旧岗位名称",
            definition="旧定义",
            confidence=0.8,
            review_status="published",
        )
    )
    current_payload = payload(title="旧岗位名称", skills=[])
    current_payload["definition"]["evidence_ids"] = []  # type: ignore[index]
    current = ExtractionRevision(
        revision_id="exrev_3",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=3,
        source="ai",
        payload=normalize_payload(current_payload),
        payload_digest=payload_digest(current_payload),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="AI 更新。",
    )
    repository.get_idempotency = AsyncMock(return_value=None)
    repository.get_current_revision = AsyncMock(return_value=current)
    repository.get_latest_revision_no = AsyncMock(return_value=4)
    repository.add_revision = MagicMock()
    repository.add_idempotency = MagicMock()
    repository.upsert_graph_projection_state = AsyncMock()
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    service._apply_relational_projection = AsyncMock(return_value="jobv_4")
    candidate = payload(title="新岗位名称", skills=[])
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]

    result = asyncio.run(
        service.create_human_revision(
            job_id="job_1",
            payload=candidate,
            expected_revision_no=3,
            idempotency_key="request-max-revision",
            change_reason="人工修订",
            actor_id="user_1",
        )
    )

    revision = repository.add_revision.call_args.args[0]
    assert result.changed is True
    assert revision.revision_no == 5
    assert revision.parent_revision_id == "exrev_3"
    repository.get_latest_revision_no.assert_awaited_once_with("job_1")


def test_revision_rolls_back_when_projection_validation_fails_after_flush() -> None:
    session = MagicMock()
    session.rollback = AsyncMock()
    repository = MagicMock()
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        normalized_name="python_engineer",
        field="software_development",
        level="senior",
        status="published",
        current_version=1,
    )
    repository.get_job_for_update = AsyncMock(return_value=job)
    repository.get_current_job_version = AsyncMock(return_value=None)
    current_payload = payload(title="旧岗位名称", skills=[])
    current_payload["definition"]["evidence_ids"] = []  # type: ignore[index]
    current = ExtractionRevision(
        revision_id="exrev_1",
        job_id="job_1",
        resource_type="job",
        resource_id="job_1",
        revision_no=1,
        source="ai",
        payload=normalize_payload(current_payload),
        payload_digest=payload_digest(current_payload),
        schema_version=CURRENT_EXTRACTION_SCHEMA_VERSION,
        normalizer_version="extraction-normalizer/1.0",
        diff_version="extraction-diff/1.0",
        diff_summary="初始抽取。",
    )
    repository.get_idempotency = AsyncMock(return_value=None)
    repository.get_current_revision = AsyncMock(return_value=current)
    repository.get_latest_revision_no = AsyncMock(return_value=1)
    repository.add_revision = MagicMock()
    repository.upsert_graph_projection_state = AsyncMock()
    repository.flush = AsyncMock()
    service = ExtractionRevisionService(
        session,
        repository,
        MagicMock(),
        MagicMock(),
    )
    service._apply_relational_projection = AsyncMock(
        side_effect=ExtractionValidationError("技能已归档: skill_python")
    )
    candidate = payload(title="新岗位名称", skills=[])
    candidate["definition"]["evidence_ids"] = []  # type: ignore[index]

    with pytest.raises(ExtractionValidationError, match="技能已归档"):
        asyncio.run(
            service.create_human_revision(
                job_id="job_1",
                payload=candidate,
                expected_revision_no=1,
                idempotency_key="request-validation-failure",
                change_reason="人工修订",
                actor_id="user_1",
            )
        )

    session.rollback.assert_awaited_once_with()
    repository.upsert_graph_projection_state.assert_not_awaited()

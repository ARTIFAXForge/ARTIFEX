"""Real MySQL 8.4 regression tests for the async task paths.

Run against an isolated database that has ``database/mysql/schema.sql`` and
``database/mysql/02_async_tasks.sql`` applied (no ``outbox_*`` tables) and
Kafka/Redis optional. Required environment:
``ARTIFEX_TEST_MYSQL_PORT`` (plus optional HOST/USER/PASSWORD/DB).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from artifex.agent.contracts import SupervisionMode
from artifex.agent.control import (
    AgentRuntimeReadiness,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
    SubmitAgentMessageCommand,
)
from artifex.agent.worker import AgentWorker, AttemptOutcome, AttemptOutcomeStatus
from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import Settings
from artifex.evaluation.job_quality import JobQualityEvaluationResult
from artifex.ingestion.job_quality_worker import JobQualityScoringWorker
from artifex.ingestion.resume_service import ResumeService
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.models import (
    CleanedJobPosting,
    DataSource,
    ExtractionRevision,
    ImportTask,
    ImportTaskItem,
    Job,
    JobQualityEvaluation,
    JobVersion,
    RawJobPosting,
)
from artifex.models.agent import (
    AgentRun,
    AgentSupervisionSession,
)
from artifex.models.enums import ReviewStatus
from artifex.models.import_task import ImportItemStatus, TaskStatus
from artifex.models.job import JobVersionSkill, JobVersionSource
from artifex.models.occupation_field import OccupationField
from artifex.models.resume import (
    Resume,
    ResumeFileDeletion,
    ResumeParseRun,
)
from artifex.models.skill import Skill
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.skill_resolution_worker import SkillResolutionWorker
from artifex.rag.evidence_projection_worker import EvidenceProjectionWorker
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.agent import (
    AgentControlRepository,
    AgentRunLeaseRepository,
)
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.resumes import ResumeRepository
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


pytestmark = pytest.mark.skipif(
    not os.environ.get("ARTIFEX_TEST_MYSQL_PORT"),
    reason="requires isolated MySQL 8.4 (ARTIFEX_TEST_MYSQL_PORT)",
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
STATIC_QUALITY = JobQualityEvaluationResult.model_validate(
    json.loads((FIXTURES / "jd_quality_evaluation.json").read_text(encoding="utf-8"))
)


def _settings(*, database: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        mysql_host=os.environ.get("ARTIFEX_TEST_MYSQL_HOST", "127.0.0.1"),
        mysql_port=int(os.environ["ARTIFEX_TEST_MYSQL_PORT"]),
        mysql_user=os.environ.get("ARTIFEX_TEST_MYSQL_USER", "root"),
        mysql_password=os.environ.get("ARTIFEX_TEST_MYSQL_PASSWORD", ""),
        mysql_db=database
        or os.environ.get("ARTIFEX_TEST_MYSQL_DB", "artifex_async_test"),
    )


def _database():
    settings = _settings()
    engine = create_postgres_engine(settings)
    return engine, create_postgres_session_factory(engine)


def _ws(prefix: str) -> str:
    return f"ws_{prefix}_{uuid4().hex[:10]}"


async def _cleanup(prefix: str) -> None:
    """Best-effort cleanup for a test workspace; isolated test DB only."""

    engine, factory = _database()
    try:
        async with factory() as session, session.begin():
            set_workspace_scope_bypass(session)
            await session.execute(
                text("DELETE FROM agent_run_events WHERE workspace_id LIKE :p"),
                {"p": f"{prefix}%"},
            )
            await session.execute(
                text("DELETE FROM agent_workspace_event_streams WHERE workspace_id LIKE :p"),
                {"p": f"{prefix}%"},
            )
            for table in (
                "agent_notifications",
                "agent_messages",
                "agent_run_control_receipts",
                "agent_supervision_sessions",
                "agent_run_leases",
                "agent_runs",
                "agent_sessions",
                "agent_action_decisions",
                "agent_action_requests",
                "agent_tool_invocations",
                "agent_tool_receipts",
                "job_content_relations",
                "job_content_corpus_members",
                "job_content_corpus_snapshots",
                "job_content_lexical_projections",
                "job_content_lexical_index_states",
                "job_embedding_projection_states",
                "job_status_observations",
                "job_status_refresh_states",
                "job_quality_evaluations",
                "generated_job_quality_evaluations",
                "extraction_revision_idempotency",
                "job_skill_evidences",
                "evidences",
                "extraction_runs",
                "extraction_revisions",
                "job_responsibilities",
                "job_scenarios",
                "job_version_skills",
                "job_version_sources",
                "job_versions",
                "jobs",
                "cleaned_job_postings",
                "raw_job_postings",
                "import_task_items",
                "import_tasks",
                "skill_aliases",
                "skills",
                "occupation_fields",
                "data_sources",
                "resume_run_skills",
                "resume_reviews",
                "resume_file_deletions",
                "resume_parse_runs",
                "resumes",
                "audit_logs",
            ):
                try:
                    await session.execute(
                        text(f"DELETE FROM {table} WHERE workspace_id LIKE :p"),
                        {"p": f"{prefix}%"},
                    )
                except Exception:
                    continue
    finally:
        await engine.dispose()


@pytest.mark.parametrize("written", [False, True])
def test_qdrant_replay_after_process_crash_does_not_skip_projection(written):
    async def exercise() -> None:
        engine, factory = _database()
        points: dict[tuple[str, str], str] = {}
        crashed = True

        async def project_job(*, workspace_id: str, job_id: str) -> bool:
            if crashed and not written:
                raise asyncio.CancelledError
            points[workspace_id, job_id] = "current"
            if crashed:
                raise asyncio.CancelledError
            return True

        group = f"test-{uuid4().hex}"
        settings = _settings()
        settings = settings.model_copy(update={"kafka_qdrant_consumer_group": group})
        worker = EvidenceProjectionWorker(
            factory,
            SimpleNamespace(),
            settings,
            catalog_projector=SimpleNamespace(project_job=project_job),
        )
        ws = _ws("replay")
        records = [
            SimpleNamespace(
                topic="test",
                partition=0,
                offset=i,
                value=json.dumps(
                    {
                        "table": "jobs",
                        "type": "UPDATE",
                        "id": i,
                        "data": [{"workspace_id": ws, "job_id": "job_1"}],
                    }
                ),
            )
            for i in range(2)
        ]

        async def cleanup() -> None:
            async with factory() as session, session.begin():
                await session.execute(
                    text("DELETE FROM cdc_consumed_events WHERE consumer_group=:g"),
                    {"g": group},
                )
                await session.execute(
                    text("DELETE FROM cdc_consumer_checkpoints WHERE consumer_group=:g"),
                    {"g": group},
                )

        try:
            with pytest.raises(asyncio.CancelledError):
                await worker.process_kafka_records(records)
            if written:
                assert points == {(ws, "job_1"): "current"}
            else:
                assert points == {}
            crashed = False
            report = await worker.process_kafka_records(records)
            assert report.jobs_projected == 1
            assert report.applied_events == 2
            assert report.skipped_duplicates == 0
            replay = await worker.process_kafka_records(records)
            assert replay.skipped_duplicates == 2
            assert replay.jobs_projected == 0
            async with factory() as session:
                row = (
                    await session.execute(
                        text(
                            "SELECT kafka_offset, processed_events FROM cdc_consumer_checkpoints "
                            "WHERE consumer_group=:g AND topic='test' AND partition_id=0"
                        ),
                        {"g": group},
                    )
                ).first()
                assert row is not None
                assert int(row[0]) == 1
                assert int(row[1]) == 2
        finally:
            await cleanup()
            await engine.dispose()

    asyncio.run(exercise())


class _FakeQualityEvaluator:
    model_name = "it-quality-model"
    prompt_version = "it-prompt/1"
    evaluator_version = "it-eval/1"

    def __init__(self, on_evaluate=None) -> None:
        self.on_evaluate = on_evaluate

    async def evaluate(self, context, extraction, **kwargs):
        if self.on_evaluate is not None:
            await self.on_evaluate()
        return SimpleNamespace(
            result=STATIC_QUALITY,
            llm_assessment=SimpleNamespace(model_dump=lambda **kw: {}),
            raw_response={},
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
        )


def _quality_worker_settings() -> SimpleNamespace:
    return SimpleNamespace(
        import_worker_poll_interval_seconds=0.05,
        extraction_lease_seconds=30.0,
        extraction_lease_renew_interval_seconds=10.0,
        llm_profile=lambda _scenario: SimpleNamespace(max_retries=1),
        job_quality_lexical_threshold=0.8,
        llm_concurrency=1,
    )


def _revision_payload(field: str, *, skill_id: str, title: str) -> dict:
    return {
        "title": title,
        "field": field,
        "level": "senior",
        "definition": {
            "text": "负责平台服务端研发与高并发接口设计。",
            "confidence": 0.9,
            "evidence_ids": [],
        },
        "responsibilities": [],
        "application_scenarios": [],
        "skills": [
            {
                "skill_id": skill_id,
                "name": "Python",
                "required": True,
                "weight": 0.9,
                "confidence": 0.9,
                "evidence_ids": [],
                "category": "software_development",
            }
        ],
        "overall_confidence": 0.9,
        "warnings": [],
    }


async def _seed_quality_fixture(factory, ws: str) -> tuple[str, str, str]:
    suffix = uuid4().hex[:8]
    field = f"field_{suffix}"
    skill_id = f"skill_{suffix}"
    job_id = f"job_{suffix}"
    raw_id = f"raw_{suffix}"
    cleaned_id = f"cleaned_{suffix}"
    source_id = f"src_{suffix}"
    cleaner = JobPostingCleaner()
    raw_text = "岗位职责：负责平台服务端研发与高并发接口设计。\n任职要求：熟悉 Python、MySQL 与 Kafka。"
    cleaning = cleaner.clean(title="后端开发工程师", raw_text=raw_text)
    now = datetime.now(UTC)
    async with factory() as session, session.begin():
        set_workspace_scope(session, ws)
        session.add(
            OccupationField(
                workspace_id=ws,
                code=field,
                display_name="测试领域",
                status=ReviewStatus.PUBLISHED.value,
            )
        )
        session.add(
            Skill(
                workspace_id=ws,
                skill_id=skill_id,
                name="Python",
                normalized_name=f"python {suffix}",
                category="software_development",
                status=ReviewStatus.PUBLISHED.value,
            )
        )
        session.add(
            DataSource(
                workspace_id=ws,
                source_id=source_id,
                name="IT Source",
                source_type="job_board",
                trust_level="medium",
            )
        )
        session.add(
            RawJobPosting(
                workspace_id=ws,
                raw_posting_id=raw_id,
                source_id=source_id,
                external_id=f"ext-{suffix}",
                title="后端开发工程师",
                raw_text=raw_text,
                content_hash="a" * 64,
                collected_at=now,
                published_at=now - timedelta(hours=2),
                processing_status="succeeded",
                source_url=f"https://example.test/jobs/{suffix}",
            )
        )
        session.add(
            CleanedJobPosting(
                workspace_id=ws,
                cleaned_posting_id=cleaned_id,
                raw_posting_id=raw_id,
                content_hash=cleaning.content_hash,
                dedup_status="canonical",
                cleaning_result=cleaning.to_dict(),
            )
        )
        session.add(
            Job(
                workspace_id=ws,
                job_id=job_id,
                job_number=f"JOB-{suffix}",
                identity_type="concept",
                normalized_name=f"初始岗位 {suffix}",
                field=field,
                level="senior",
                status=ReviewStatus.PUBLISHED.value,
                current_version=1,
                published_version=1,
            )
        )
        session.add(
            JobVersion(
                workspace_id=ws,
                job_version_id=f"jobv_{suffix}_1",
                job_id=job_id,
                version=1,
                job_name="初始岗位",
                definition="初始定义",
                confidence=0.9,
                review_status=ReviewStatus.PUBLISHED.value,
                published_at=now,
            )
        )
        session.add(
            JobVersionSource(
                workspace_id=ws,
                job_version_id=f"jobv_{suffix}_1",
                raw_posting_id=raw_id,
                contribution_weight=1,
            )
        )
    return field, skill_id, job_id


def test_job_quality_scoring_runs_from_human_revision_and_is_idempotent() -> None:
    ws = _ws("quality")

    async def exercise() -> None:
        engine, factory = _database()
        try:
            field, skill_id, job_id = await _seed_quality_fixture(factory, ws)
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = ExtractionRevisionService(
                    session,
                    ExtractionRepository(session),
                    AuditLogRepository(session),
                )
                result = await service.create_human_revision(
                    job_id=job_id,
                    payload=_revision_payload(
                        field, skill_id=skill_id, title="后端开发工程师"
                    ),
                    expected_revision_no=0,
                    idempotency_key=f"rev-{uuid4().hex}",
                    change_reason="初始修订",
                    actor_id="user_it",
                )
                revision_id = result.revision.revision_id
                job_version_id = result.job_version_id
            async with factory() as session:
                set_workspace_scope(session, ws)
                revision = await session.get(ExtractionRevision, revision_id)
                assert revision is not None
                assert revision.quality_status == "pending"

            worker = JobQualityScoringWorker(
                factory,
                _FakeQualityEvaluator(),  # type: ignore[arg-type]
                _quality_worker_settings(),  # type: ignore[arg-type]
                worker_id="it-quality-worker",
            )
            assert await worker.run_once() is True
            assert await worker.run_once() is False

            async with factory() as session:
                set_workspace_scope(session, ws)
                revision = await session.get(ExtractionRevision, revision_id)
                assert revision is not None
                assert revision.quality_status == "succeeded"
                assert revision.quality_owner is None
                evaluations = (
                    await session.scalars(
                        select(JobQualityEvaluation).where(
                            JobQualityEvaluation.workspace_id == ws
                        )
                    )
                ).all()
                assert len(evaluations) == 1
                assert evaluations[0].job_version_id == job_version_id
        finally:
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())


def test_job_quality_stale_revision_cannot_overwrite_newer_version() -> None:
    ws = _ws("quality_stale")

    async def exercise() -> None:
        engine, factory = _database()
        try:
            field, skill_id, job_id = await _seed_quality_fixture(factory, ws)
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = ExtractionRevisionService(
                    session,
                    ExtractionRepository(session),
                    AuditLogRepository(session),
                )
                stale = await service.create_human_revision(
                    job_id=job_id,
                    payload=_revision_payload(field, skill_id=skill_id, title="版本二"),
                    expected_revision_no=0,
                    idempotency_key=f"stale-{uuid4().hex}",
                    change_reason="版本二",
                    actor_id="user_it",
                )
                stale_revision_id = stale.revision.revision_id
                stale_version_id = stale.job_version_id

            async def publish_newer_version() -> None:
                async with factory() as session, session.begin():
                    set_workspace_scope(session, ws)
                    service = ExtractionRevisionService(
                        session,
                        ExtractionRepository(session),
                        AuditLogRepository(session),
                    )
                    await service.create_human_revision(
                        job_id=job_id,
                        payload=_revision_payload(
                            field, skill_id=skill_id, title="版本三"
                        ),
                        expected_revision_no=1,
                        idempotency_key=f"newer-{uuid4().hex}",
                        change_reason="版本三",
                        actor_id="user_it",
                    )

            stale_worker = JobQualityScoringWorker(
                factory,
                _FakeQualityEvaluator(publish_newer_version),  # type: ignore[arg-type]
                _quality_worker_settings(),  # type: ignore[arg-type]
                worker_id="it-quality-stale-worker",
            )
            await stale_worker.run_once()

            async with factory() as session:
                set_workspace_scope(session, ws)
                stale_revision = await session.get(
                    ExtractionRevision, stale_revision_id
                )
                assert stale_revision is not None
                # Stale result never got persisted for the older version.
                stale_evals = (
                    await session.scalars(
                        select(JobQualityEvaluation).where(
                            JobQualityEvaluation.workspace_id == ws,
                            JobQualityEvaluation.job_version_id == stale_version_id,
                        )
                    )
                ).all()
                assert stale_evals == []
                job = await session.get(Job, job_id)
                assert job is not None
                assert job.current_version == 3
                assert job.current_extraction_revision_id != stale_revision_id

            fresh_worker = JobQualityScoringWorker(
                factory,
                _FakeQualityEvaluator(),  # type: ignore[arg-type]
                _quality_worker_settings(),  # type: ignore[arg-type]
                worker_id="it-quality-fresh-worker",
            )
            assert await fresh_worker.run_once() is True
            async with factory() as session:
                set_workspace_scope(session, ws)
                current_revision = await session.get(
                    ExtractionRevision, job.current_extraction_revision_id
                )
                assert current_revision is not None
                assert current_revision.quality_status == "succeeded"
                evals = (
                    await session.scalars(
                        select(JobQualityEvaluation).where(
                            JobQualityEvaluation.workspace_id == ws
                        )
                    )
                ).all()
                assert len(evals) == 1
                assert evals[0].job_version_id != stale_version_id
        finally:
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())


def test_skill_resolution_state_machine_retry_continuation_and_merge() -> None:
    ws = _ws("skill")

    async def exercise() -> None:
        engine, factory = _database()
        try:
            suffix = uuid4().hex[:8]
            raw_id = f"raw_skill_{suffix}"
            task_id = f"task_skill_{suffix}"
            job_id = f"job_skill_{suffix}"
            version_id = f"jobv_skill_{suffix}"
            now = datetime.now(UTC)
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                session.add(
                    DataSource(
                        workspace_id=ws,
                        source_id=f"src_skill_{suffix}",
                        name="Skill Source",
                        source_type="job_board",
                        trust_level="medium",
                    )
                )
                session.add(
                    RawJobPosting(
                        workspace_id=ws,
                        raw_posting_id=raw_id,
                        source_id=f"src_skill_{suffix}",
                        external_id=f"ext-skill-{suffix}",
                        title="Excel 分析师",
                        raw_text="要求熟悉 Excel 和 Microsoft Excel。",
                        content_hash="b" * 64,
                        collected_at=now,
                        processing_status="succeeded",
                    )
                )
                session.add(
                    Skill(
                        workspace_id=ws,
                        skill_id=f"skill_excel_{suffix}",
                        name="Excel",
                        normalized_name="excel",
                        category="software_development",
                        status=ReviewStatus.PUBLISHED.value,
                    )
                )
                session.add(
                    Skill(
                        workspace_id=ws,
                        skill_id=f"skill_msexcel_{suffix}",
                        name="Microsoft Excel",
                        normalized_name="microsoft excel",
                        category="software_development",
                        status=ReviewStatus.PUBLISHED.value,
                    )
                )
                session.add(
                    Job(
                        workspace_id=ws,
                        job_id=job_id,
                        job_number=f"JOB-S-{suffix}",
                        identity_type="source_posting",
                        normalized_name=f"excel 分析师 {suffix}",
                        field="software_development",
                        level="senior",
                        status=ReviewStatus.PUBLISHED.value,
                        current_version=1,
                        published_version=1,
                    )
                )
                session.add(
                    JobVersion(
                        workspace_id=ws,
                        job_version_id=version_id,
                        job_id=job_id,
                        version=1,
                        job_name="Excel 分析师",
                        definition="数据分析",
                        confidence=0.9,
                        review_status=ReviewStatus.PUBLISHED.value,
                        published_at=now,
                    )
                )
                session.add(
                    JobVersionSource(
                        workspace_id=ws,
                        job_version_id=version_id,
                        raw_posting_id=raw_id,
                        contribution_weight=1,
                    )
                )
                session.add(
                    JobVersionSkill(
                        workspace_id=ws,
                        job_version_skill_id=f"jvs_a_{suffix}",
                        job_version_id=version_id,
                        skill_id=f"skill_excel_{suffix}",
                        requirement_type="required",
                        weight=1.0,
                        confidence=0.9,
                    )
                )
                session.add(
                    JobVersionSkill(
                        workspace_id=ws,
                        job_version_skill_id=f"jvs_b_{suffix}",
                        job_version_id=version_id,
                        skill_id=f"skill_msexcel_{suffix}",
                        requirement_type="required",
                        weight=1.0,
                        confidence=0.9,
                    )
                )
                session.add(
                    ImportTask(
                        workspace_id=ws,
                        task_id=task_id,
                        source_id=f"src_skill_{suffix}",
                        status=TaskStatus.RUNNING.value,
                        origin="manual",
                        review_status="not_required",
                        accepted_count=1,
                        processed_count=0,
                        failed_count=0,
                        rejected_count=0,
                    )
                )
                await session.flush()
                session.add(
                    ImportTaskItem(
                        workspace_id=ws,
                        task_id=task_id,
                        raw_posting_id=raw_id,
                        external_id=f"ext-skill-{suffix}",
                        status=ImportItemStatus.PROCESSING.value,
                        attempt_count=1,
                        locked_by="it-import",
                        locked_until=datetime.now(UTC) + timedelta(minutes=5),
                    )
                )

            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                repo = ImportTaskRepository(session)
                # Complete the only item through the real repository method.
                await repo.record_item_outcome(
                    item_id=(
                        await session.scalar(
                            select(ImportTaskItem.item_id).where(
                                ImportTaskItem.task_id == task_id
                            )
                        )
                    ),
                    raw_posting_id=raw_id,
                    worker_id="it-import",
                    attempt_count=1,
                    succeeded=True,
                    now=datetime.now(UTC),
                )
                assert await repo.refresh_task_progress(task_id) is True
            async with factory() as session:
                set_workspace_scope(session, ws)
                task = await session.get(ImportTask, task_id)
                assert task is not None
                assert task.status == "succeeded"
                assert task.resolution_status == "pending"
                assert task.resolution_due_at is not None

            worker_settings = SimpleNamespace(
                skill_resolution_poll_interval_seconds=0.05,
                skill_resolution_event_batch_size=10,
                skill_resolution_max_retries=2,
                skill_resolution_retry_base_seconds=0.01,
                skill_resolution_retry_max_seconds=0.05,
                skill_resolution_llm_max_continuation_pages=2,
                skill_resolution_semantic_mode="off",
                embedding_enabled=False,
            )
            import artifex.ontology.skill_resolution_worker as worker_module

            original_execute = worker_module.execute_resolution_run

            async def fail(*_args, **_kwargs):
                raise ConnectionError("temporary resolution failure")

            worker_module.execute_resolution_run = fail  # type: ignore[assignment]
            try:
                worker = SkillResolutionWorker(
                    factory,
                    worker_settings,  # type: ignore[arg-type]
                    SkillResolutionRunLock(engine),
                )
                assert await worker.run_once() is True
                async with factory() as session:
                    set_workspace_scope(session, ws)
                    task = await session.get(ImportTask, task_id)
                    assert task is not None
                    assert task.resolution_status == "pending"
                    assert task.resolution_retries == 1
                    assert "ConnectionError" in (task.resolution_error or "")
                    task.resolution_due_at = datetime.now(UTC) - timedelta(seconds=1)
                    await session.commit()

                budget_plan = SimpleNamespace(
                    metrics=SimpleNamespace(
                        skill_count=2,
                        focus_skill_count=2,
                        evaluated_pair_count=0,
                        candidate_pair_count=0,
                        merged_cluster_count=0,
                        merged_skill_count=0,
                        llm_eligible_pair_count=0,
                        llm_cached_pair_count=0,
                        llm_selected_pair_count=0,
                        llm_budget_skipped_pair_count=2,
                        llm_reviewed_pair_count=0,
                        llm_calls=0,
                        llm_input_tokens=0,
                        llm_output_tokens=0,
                        llm_failed_batch_count=0,
                        llm_batch_count=0,
                    )
                )

                async def budget_deferred(*_args, **_kwargs):
                    from artifex.ontology.skill_resolution_runner import (
                        SkillResolutionRunResult,
                    )

                    return SkillResolutionRunResult(plan=budget_plan, outcomes=())

                worker_module.execute_resolution_run = budget_deferred  # type: ignore[assignment]
                assert await worker.run_once() is True
                async with factory() as session:
                    set_workspace_scope(session, ws)
                    task = await session.get(ImportTask, task_id)
                    assert task is not None
                    assert task.resolution_status == "pending"
                    assert task.resolution_page == 2
                    task.resolution_due_at = datetime.now(UTC) - timedelta(seconds=1)
                    await session.commit()
            finally:
                worker_module.execute_resolution_run = original_execute  # type: ignore[assignment]

            success_worker = SkillResolutionWorker(
                factory,
                worker_settings,  # type: ignore[arg-type]
                SkillResolutionRunLock(engine),
            )
            assert await success_worker.run_once() is True
            async with factory() as session:
                set_workspace_scope(session, ws)
                task = await session.get(ImportTask, task_id)
                assert task is not None
                assert task.resolution_status == "succeeded"
                assert task.resolution_error is None
                merged = await session.get(Skill, f"skill_msexcel_{suffix}")
                target = await session.get(Skill, f"skill_excel_{suffix}")
                assert merged is not None and target is not None
                assert merged.status == ReviewStatus.ARCHIVED.value
                assert merged.merged_into_skill_id == target.skill_id
        finally:
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())


class _GraphRunner:
    def __init__(self, outcomes, *, on_attempt=None) -> None:
        self.outcomes = list(outcomes)
        self.claims = []
        self.on_attempt = on_attempt

    async def run_attempt(self, claim):
        self.claims.append(claim)
        if self.on_attempt is not None:
            await self.on_attempt(claim, len(self.claims))
        return self.outcomes[min(len(self.claims) - 1, len(self.outcomes) - 1)]


async def _publish_checkpoint(factory, claim) -> int | None:
    async with factory() as session, session.begin():
        set_workspace_scope(session, claim.workspace_id)
        repo = AgentRunLeaseRepository(session)
        return await repo.publish_checkpoint_head(
            workspace_id=claim.workspace_id,
            run_id=claim.run_id,
            worker_id=claim.worker_id,
            attempt_count=claim.attempt_count,
            checkpoint_namespace=f"run:{claim.run_id}:attempt:{claim.attempt_count}",
            checkpoint_id=f"cp_{claim.attempt_count}",
            expected_head_version=None,
        )


def test_agent_run_create_wait_input_user_confirmation_and_cancel() -> None:
    ws = _ws("agent")
    actor = "user_it_agent"

    async def exercise() -> None:
        engine, factory = _database()
        readiness = AgentRuntimeReadiness(
            worker_ready=True,
            checkpointer_ready=True,
            run_lease_ready=True,
        )
        try:
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                created = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        title="IT agent session",
                    )
                )
                session_id = created.session_id

            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                run = await service.create_run(
                    CreateAgentRunCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        session_id=session_id,
                        idempotency_key=f"run-{uuid4().hex}",
                        workflow_name="person_job_matching",
                        workflow_version="1",
                        purpose="IT verification",
                        mode=SupervisionMode.ASK_ME,
                        user_message="hello",
                    )
                )
                run_id = run.run_id

            pending_input = {
                "pending_input_id": "input_it_001",
                "pending_input_version": 1,
                "questions": [
                    {
                        "question_id": "target_job",
                        "prompt": "目标岗位是什么？",
                        "options": [],
                    }
                ],
            }

            async def on_attempt(claim, count):
                if count == 1:
                    version = await _publish_checkpoint(factory, claim)
                    assert version == 1

            waiting_runner = _GraphRunner(
                [
                    AttemptOutcome(
                        status=AttemptOutcomeStatus.WAITING,
                        pending_input=pending_input,
                        checkpoint_head_version=1,
                    ),
                    AttemptOutcome(status=AttemptOutcomeStatus.FAILED, error="done"),
                ],
                on_attempt=on_attempt,
            )
            worker = AgentWorker(
                factory,
                waiting_runner,
                worker_id="it-agent-worker",
                poll_interval=0.05,
                run_lease_duration=timedelta(seconds=10),
                heartbeat_interval=1,
            )
            await asyncio.sleep(0.03)
            assert await worker.recover_once() is True
            async with factory() as session:
                set_workspace_scope(session, ws)
                run = await session.get(AgentRun, run_id)
                assert run is not None
                assert run.status == "waiting_input"
                assert run.next_attempt_at is None
                supervision = await session.scalar(
                    select(AgentSupervisionSession).where(
                        AgentSupervisionSession.run_id == run_id
                    )
                )
                assert supervision is not None
                assert supervision.pending_input_id == "input_it_001"
                assert supervision.pending_input_version == 1
            # Waiting-input Run must not be claimed by a restarted worker.
            restarted = AgentWorker(
                factory,
                waiting_runner,
                worker_id="it-agent-restarted",
            )
            assert await restarted.recover_once() is False
            assert len(waiting_runner.claims) == 1

            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                resumed = await service.submit_message(
                    SubmitAgentMessageCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        run_id=run_id,
                        idempotency_key=f"answer-{uuid4().hex}",
                        pending_input_id="input_it_001",
                        pending_input_version=1,
                        expected_checkpoint_version=1,
                        answers={"target_job": "后端工程师"},
                    )
                )
                assert resumed.status.value == "queued"
            await asyncio.sleep(0.03)
            assert await worker.recover_once() is True
            assert len(waiting_runner.claims) == 2
            async with factory() as session:
                set_workspace_scope(session, ws)
                run = await session.get(AgentRun, run_id)
                assert run is not None
                assert run.status == "failed"

            # Cancel path: waiting_decision/cancelling must not be resumed.
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                run2 = await service.create_run(
                    CreateAgentRunCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        session_id=session_id,
                        idempotency_key=f"run2-{uuid4().hex}",
                        workflow_name="person_job_matching",
                        workflow_version="1",
                        purpose="IT cancel",
                        mode=SupervisionMode.ASK_ME,
                        user_message="cancel me",
                    )
                )
                run2_id = run2.run_id
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                cancelled = await service.cancel(
                    RunControlCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        run_id=run2_id,
                        idempotency_key=f"cancel-{uuid4().hex}",
                    )
                )
                assert cancelled.status.value == "cancelled"
            await asyncio.sleep(0.03)
            cancel_runner = _GraphRunner(
                [AttemptOutcome(status=AttemptOutcomeStatus.FAILED, error="unused")]
            )
            cancel_worker = AgentWorker(
                factory,
                cancel_runner,
                worker_id="it-agent-cancel-worker",
            )
            assert await cancel_worker.recover_once() is False
            assert cancel_runner.claims == []
        finally:
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())


def test_agent_concurrent_workers_claim_once_and_recover_expired_lease() -> None:
    ws = _ws("agent_conc")
    actor = "user_it_agent_conc"

    async def exercise() -> None:
        engine, factory = _database()
        readiness = AgentRuntimeReadiness(
            worker_ready=True,
            checkpointer_ready=True,
            run_lease_ready=True,
        )
        try:
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                created = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        title="concurrency",
                    )
                )
                run = await service.create_run(
                    CreateAgentRunCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        session_id=created.session_id,
                        idempotency_key=f"conc-{uuid4().hex}",
                        workflow_name="person_job_matching",
                        workflow_version="1",
                        purpose="concurrency",
                        mode=SupervisionMode.ASK_ME,
                        user_message="hello",
                    )
                )
                assert run.status.value == "queued"

            started = asyncio.Event()
            release = asyncio.Event()

            async def wait_release(_claim, _count):
                started.set()
                await release.wait()

            runner_a = _GraphRunner(
                [AttemptOutcome(status=AttemptOutcomeStatus.FAILED, error="done")],
                on_attempt=wait_release,
            )
            runner_b = _GraphRunner(
                [AttemptOutcome(status=AttemptOutcomeStatus.FAILED, error="done")]
            )
            worker_a = AgentWorker(
                factory,
                runner_a,
                worker_id="it-agent-a",
                run_lease_duration=timedelta(seconds=5),
                heartbeat_interval=1,
            )
            worker_b = AgentWorker(
                factory,
                runner_b,
                worker_id="it-agent-b",
                run_lease_duration=timedelta(seconds=5),
                heartbeat_interval=1,
            )
            await asyncio.sleep(0.03)
            task_a = asyncio.create_task(worker_a.recover_once())
            await asyncio.wait_for(started.wait(), timeout=2)
            assert await worker_b.recover_once() is False
            release.set()
            assert await task_a is True
            assert len(runner_a.claims) == 1
            assert runner_b.claims == []

            # Simulate a worker crash after claiming the second Run: leave an
            # expired lease and verify another worker recovers it.
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                service = RunControlService(
                    AgentControlRepository(session), readiness
                )
                run2 = await service.create_run(
                    CreateAgentRunCommand(
                        workspace_id=ws,
                        actor_type="user",
                        actor_id=actor,
                        session_id=created.session_id,
                        idempotency_key=f"crash-{uuid4().hex}",
                        workflow_name="person_job_matching",
                        workflow_version="1",
                        purpose="crash recovery",
                        mode=SupervisionMode.ASK_ME,
                        user_message="crash",
                    )
                )
                run2_id = run2.run_id
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                repo = AgentRunLeaseRepository(session)
                claim = await repo.claim_recoverable_run(
                    worker_id="dead-worker",
                    lease_duration=timedelta(seconds=10),
                    max_recoveries=5,
                )
                assert claim is not None
                assert claim.run_id == run2_id
                await session.execute(
                    text(
                        "UPDATE agent_run_leases SET locked_until = "
                        "DATE_SUB(NOW(6), INTERVAL 5 SECOND) WHERE run_id = :rid"
                    ),
                    {"rid": run2_id},
                )
            await asyncio.sleep(0.03)
            recovery_runner = _GraphRunner(
                [AttemptOutcome(status=AttemptOutcomeStatus.FAILED, error="recovered")]
            )
            recovery_worker = AgentWorker(
                factory,
                recovery_runner,
                worker_id="it-agent-recovery",
                run_lease_duration=timedelta(seconds=5),
                heartbeat_interval=1,
            )
            assert await recovery_worker.recover_once() is True
            assert len(recovery_runner.claims) == 1
            assert recovery_runner.claims[0].run_id == run2_id
            assert recovery_runner.claims[0].reclaimed is True
            async with factory() as session:
                set_workspace_scope(session, ws)
                recovered = await session.get(AgentRun, run2_id)
                assert recovered is not None
                assert recovered.status == "failed"
                assert recovered.recovery_count == 1
        finally:
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())


def test_agent_checkpoint_mysql_driver_setup_and_resource_ready() -> None:
    async def exercise() -> None:
        from artifex.agent.checkpoint_postgres import AgentCheckpointSaverResource
        from tools.setup_agent_checkpoints import setup_agent_checkpoint_schema

        settings = _settings()
        host = settings.mysql_host
        port = settings.mysql_port
        user = settings.mysql_user
        password = settings.mysql_password.get_secret_value()
        database = settings.mysql_db
        conninfo = f"mysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"
        readiness = await setup_agent_checkpoint_schema(
            conninfo,
            connect_timeout=10,
            probe_timeout=5,
            close_timeout=5,
        )
        assert readiness.ready is True
        resource = AgentCheckpointSaverResource(
            conninfo,
            min_size=1,
            max_size=2,
            connect_timeout=10,
            probe_timeout=5,
            close_timeout=5,
        )
        await resource.start()
        try:
            assert resource.ready is True
            saver = resource.create_saver()
            assert saver.__class__.__name__ == "AIOMySQLSaver"
            found = await saver.aget_tuple(
                {"configurable": {"thread_id": f"missing-{uuid4().hex}", "checkpoint_ns": ""}}
            )
            assert found is None
        finally:
            await resource.close()

    asyncio.run(exercise())


def test_resume_delete_rollback_cleanup_reference_and_invalid_key(tmp_path: Path) -> None:
    ws = _ws("resume")
    other_ws = _ws("resume_other")
    storage = ResumeFileStorage(tmp_path)

    async def exercise() -> None:
        engine, factory = _database()
        try:
            suffix = uuid4().hex[:8]
            resume_id = f"resume_it_{suffix}"
            parse_run_id = f"rprun_it_{suffix}"
            object_key = ResumeFileStorage.object_key(resume_id, "application/pdf")
            version_key = ResumeFileStorage.version_object_key(
                resume_id, 1, "application/pdf"
            )
            page_key = ResumeFileStorage.page_image_object_key(
                resume_id, parse_run_id, 1
            )
            for key in (object_key, version_key, page_key):
                await storage.save(key, b"resume-bytes")

            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                session.add(
                    Resume(
                        workspace_id=ws,
                        resume_id=resume_id,
                        original_file_name="candidate.pdf",
                        detected_content_type="application/pdf",
                        file_size=12,
                        file_sha256="c" * 64,
                        object_key=object_key,
                    )
                )
                await session.flush()
                session.add(
                    ResumeParseRun(
                        workspace_id=ws,
                        parse_run_id=parse_run_id,
                        resume_id=resume_id,
                        run_no=1,
                        status="pending",
                        source_object_key=version_key,
                        source_file_name="candidate.pdf",
                        source_content_type="application/pdf",
                        source_file_sha256="c" * 64,
                        source_file_size=12,
                        cleaning_result={"pages": [{"page_no": 1}]},
                        model_name="it-model",
                        parser_version="it-parser",
                        prompt_version="it-prompt",
                        schema_version="it-schema",
                        extractor_version="it-extractor",
                        extraction_fingerprint="d" * 64,
                    )
                )

            # Rollback keeps business row, deletion queue and file untouched.
            with pytest.raises(RuntimeError):
                async with factory() as session:
                    set_workspace_scope(session, ws)
                    service = ResumeService(
                        ResumeRepository(session),
                        session,
                        storage,
                        None,  # type: ignore[arg-type]
                        1024,
                    )
                    await service.delete(resume_id)
                    raise RuntimeError("rollback")
            async with factory() as session:
                set_workspace_scope(session, ws)
                assert await session.get(Resume, resume_id) is not None
                deletions = (
                    await session.scalars(
                        select(ResumeFileDeletion).where(
                            ResumeFileDeletion.workspace_id == ws
                        )
                    )
                ).all()
                assert deletions == []
            assert await storage.exists(object_key)
            assert await storage.exists(version_key)
            assert await storage.exists(page_key)

            # Commit records deletion ownership; the worker is the only
            # component allowed to remove files.
            async with factory() as session:
                set_workspace_scope(session, ws)
                service = ResumeService(
                    ResumeRepository(session),
                    session,
                    storage,
                    None,  # type: ignore[arg-type]
                    1024,
                )
                await service.delete(resume_id)
                await session.commit()
            assert await storage.exists(object_key)
            async with factory() as session:
                set_workspace_scope_bypass(session)
                deletions = (
                    await session.scalars(
                        select(ResumeFileDeletion).where(
                            ResumeFileDeletion.workspace_id == ws
                        )
                    )
                ).all()
                assert {item.object_key for item in deletions} == {
                    object_key,
                    version_key,
                    page_key,
                }
                assert await session.get(Resume, resume_id) is None

            worker = object.__new__(ResumeWorker)
            worker._session_factory = factory
            worker._file_storage = storage
            worker._lease_seconds = 30
            for _ in range(5):
                if not await worker._cleanup_next_file():
                    break
            assert not await storage.exists(object_key)
            assert not await storage.exists(version_key)
            assert not await storage.exists(page_key)

            # Missing file / duplicate delete record is safe.
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                session.add(
                    ResumeFileDeletion(
                        deletion_id=f"missing_{suffix}",
                        workspace_id=ws,
                        resume_id=resume_id,
                        object_key=object_key,
                    )
                )
                session.add(
                    ResumeFileDeletion(
                        deletion_id=f"duplicate_a_{suffix}",
                        workspace_id=ws,
                        resume_id=resume_id,
                        object_key=f"resumes/{resume_id}/dup.txt",
                    )
                )
                session.add(
                    ResumeFileDeletion(
                        deletion_id=f"duplicate_b_{suffix}",
                        workspace_id=ws,
                        resume_id=resume_id,
                        object_key=f"resumes/{resume_id}/dup.txt",
                    )
                )
            for _ in range(5):
                if not await worker._cleanup_next_file():
                    break
            async with factory() as session:
                set_workspace_scope_bypass(session)
                remaining = (
                    await session.scalars(
                        select(ResumeFileDeletion).where(
                            ResumeFileDeletion.workspace_id == ws
                        )
                    )
                ).all()
                assert remaining == []

            # A still-referenced key (resume re-created / retained in another
            # workspace with the same ID) must never be deleted.
            recreated_key = f"resumes/{resume_id}/source.pdf"
            await storage.save(recreated_key, b"new-resume")
            async with factory() as session, session.begin():
                set_workspace_scope(session, other_ws)
                session.add(
                    Resume(
                        workspace_id=other_ws,
                        resume_id=resume_id,
                        original_file_name="new.pdf",
                        detected_content_type="application/pdf",
                        file_size=10,
                        file_sha256="e" * 64,
                        object_key=recreated_key,
                    )
                )
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                session.add(
                    ResumeFileDeletion(
                        deletion_id=f"referenced_{suffix}",
                        workspace_id=ws,
                        resume_id=resume_id,
                        object_key=recreated_key,
                    )
                )
            assert await worker._cleanup_next_file() is True
            assert await storage.exists(recreated_key)
            async with factory() as session:
                set_workspace_scope_bypass(session)
                assert (
                    await session.get(ResumeFileDeletion, f"referenced_{suffix}")
                ) is None

            # Invalid ownership is rejected without touching the target file.
            victim_key = f"resumes/victim_{suffix}/source.pdf"
            await storage.save(victim_key, b"victim")
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                session.add(
                    ResumeFileDeletion(
                        deletion_id=f"invalid_{suffix}",
                        workspace_id=ws,
                        resume_id=resume_id,
                        object_key=victim_key,
                    )
                )
            assert await worker._cleanup_next_file() is True
            assert await storage.exists(victim_key)
            async with factory() as session:
                set_workspace_scope_bypass(session)
                assert (
                    await session.get(ResumeFileDeletion, f"invalid_{suffix}")
                ) is None
        finally:
            await engine.dispose()
            shutil.rmtree(tmp_path / "resumes", ignore_errors=True)
            await _cleanup(ws)
            await _cleanup(other_ws)

    asyncio.run(exercise())


def test_qdrant_dlq_fallback_persists_replayable_row_and_checkpoint_when_kafka_down() -> None:
    async def exercise() -> None:
        engine, factory = _database()
        ws = _ws("dlq")
        group = f"test-dlq-{uuid4().hex}"
        dlq_topic = "artifex.qdrant.indexer.DLQ"
        settings = _settings().model_copy(
            update={
                "kafka_qdrant_consumer_group": group,
                "kafka_qdrant_dlq_topic": dlq_topic,
                "evidence_projection_max_retries": 1,
                "evidence_projection_retry_base_seconds": 0.001,
                "evidence_projection_retry_max_seconds": 0.002,
            }
        )
        calls = 0

        async def failing_project_job(**_kwargs):
            nonlocal calls
            calls += 1
            raise RuntimeError("qdrant unavailable")

        class FailingProducer:
            async def send_and_wait(self, *_args, **_kwargs):
                raise ConnectionError("kafka dlq unavailable")

        worker = EvidenceProjectionWorker(
            factory,
            SimpleNamespace(),
            settings,
            catalog_projector=SimpleNamespace(project_job=failing_project_job),
            worker_id="it-dlq-worker",
        )
        records = [
            SimpleNamespace(
                topic="artifex.canal.binlog",
                partition=1,
                offset=40 + i,
                value=json.dumps(
                    {
                        "id": 900 + i,
                        "es": 1700000000000,
                        "database": "artifex",
                        "table": "jobs",
                        "type": "UPDATE",
                        "pkNames": ["job_id"],
                        "data": [
                            {
                                "workspace_id": ws,
                                "job_id": f"job_dlq_{i}",
                            }
                        ],
                    }
                ),
            )
            for i in range(2)
        ]
        try:
            report = await worker.process_kafka_records(
                records, dlq_producer=FailingProducer()  # type: ignore[arg-type]
            )
            assert report.dlq_routed == 2
            assert report.applied_events == 0
            assert report.jobs_projected == 0
            assert calls == 4  # 2 targets * (initial + 1 retry)
            async with factory() as session:
                dlq_rows = (
                    await session.execute(
                        text(
                            "SELECT dlq_id, event_id, status, payload FROM cdc_dlq_events "
                            "WHERE dlq_topic=:topic AND workspace_id=:ws"
                        ),
                        {"topic": dlq_topic, "ws": ws},
                    )
                ).all()
                assert len(dlq_rows) == 2
                assert {row[2] for row in dlq_rows} == {"pending_replay"}
                assert all(row[3] for row in dlq_rows)
                checkpoint = (
                    await session.execute(
                        text(
                            "SELECT kafka_offset, processed_events, last_event_id "
                            "FROM cdc_consumer_checkpoints WHERE consumer_group=:g "
                            "AND topic='artifex.canal.binlog' AND partition_id=1"
                        ),
                        {"g": group},
                    )
                ).first()
                assert checkpoint is not None
                assert int(checkpoint[0]) == 41
                assert int(checkpoint[1]) == 0
                assert checkpoint[2]
        finally:
            async with factory() as session, session.begin():
                await session.execute(
                    delete(__import__("artifex.models.base", fromlist=["Base"])) if False else text("DELETE FROM cdc_dlq_events WHERE dlq_topic=:t AND workspace_id=:w"),
                    {"t": dlq_topic, "w": ws},
                )
                await session.execute(
                    text("DELETE FROM cdc_consumer_checkpoints WHERE consumer_group=:g"),
                    {"g": group},
                )
                await session.execute(
                    text("DELETE FROM cdc_consumed_events WHERE consumer_group=:g"),
                    {"g": group},
                )
            await engine.dispose()
            await _cleanup(ws)

    asyncio.run(exercise())

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.resume_skills import unarchive_resume_skill
from artifex.api.routers.resumes import (
    get_resume,
    list_resumes,
    parse_resume,
    unarchive_resume,
)
from artifex.cleaning import DocumentConversion
from artifex.cleaning.resume import ResumeCleaningResult, ResumeCleaningService
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.core.query_limits import MAX_QUERY_TEXT_CHARS, QueryInputValidationError
from artifex.extraction.resume import (
    RESUME_EXTRACTOR_VERSION,
    ResumeExtractedSkill,
    ResumeExtractionError,
    ResumeExtractionOutcome,
    ResumeExtractionResult,
    ResumeExtractor,
    ResumeLLMExtractionResult,
    build_resume_extraction_fingerprint,
    calculate_experience_months,
)
from artifex.ingestion.resume_service import (
    InvalidResumeFileError,
    ResumeConflictError,
    ResumeDetailResult,
    ResumeFileTooLargeError,
    ResumeNotFoundError,
    ResumePageResult,
    ResumeService,
    ResumeSummaryResult,
)
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.main import create_app
from artifex.models import Base
from artifex.models.resume import (
    RESUME_PARSE_PROCESSING_STAGES,
    Resume,
    ResumeParseRun,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeRunSkill,
    ResumeSkill,
    transition_resume_parse_run,
)
from artifex.ontology.resume_skill import (
    ResumeSkillCandidate,
    ResumeSkillCatalogEntry,
    calculate_resume_skill_confidence,
    normalize_resume_skill_name,
    recall_resume_skill_candidates,
    resolution_status_for_confidence,
)
from artifex.ontology.resume_skill_service import (
    ResumeSkillService,
    ResumeSkillTransitionError,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.resumes import (
    _owns_claim,
    ResumeAutoSkillProposal,
    ResumeParseClaim,
    ResumeRepository,
    ResumeSummaryRow,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.postgres.post_commit import run_post_commit_callbacks
from tests.fakes import FakeStructuredLLMRuntime


def make_extractor() -> MagicMock:
    extractor = MagicMock(spec=ResumeExtractor)
    extractor.model_name = "test-model"
    extractor.runtime_provider = "test"
    extractor.endpoint_hostname = "test.local"
    extractor.output_strategy = "prompted_json"
    extractor.runtime_version = "test-runtime/1.0"
    extractor.graph_version = "test-graph/1.0"
    extractor.prompt_version = "1.0.0"
    extractor.schema_version = "1.0.0"
    extractor.extractor_version = "llm-resume-extractor/1.0.0"
    return extractor


def test_resume_repository_creates_auto_skills_in_one_batch() -> None:
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    set_workspace_scope(session, "ws_default")
    skill_rows = [
        ResumeSkill(
            resume_skill_id=f"rskill_{index:02d}",
            name=f"Skill {index:02d}",
            normalized_name=f"skill {index:02d}",
            category="other",
            source="resume_extraction_auto",
            is_active=True,
        )
        for index in range(20)
    ]
    session.execute = AsyncMock()
    session.scalars = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=skill_rows))
    )

    resolved = asyncio.run(
        ResumeRepository(session).get_or_create_auto_skills(
            tuple(
                ResumeAutoSkillProposal(
                    resume_skill_id=skill.resume_skill_id,
                    name=skill.name,
                    normalized_name=skill.normalized_name,
                    category=skill.category,
                )
                for skill in skill_rows
            )
        )
    )

    assert len(resolved) == 20
    assert session.execute.await_count == 1
    assert session.scalars.await_count == 1


def test_resume_claim_ownership_rejects_missing_or_stale_runs() -> None:
    run = ResumeParseRun(
        parse_run_id="rprun_ownership",
        resume_id="resume_ownership",
        run_no=1,
        status="running",
        attempt_count=2,
        model_name="test-model",
        parser_version="1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="1.0.0",
        extraction_fingerprint="a" * 64,
        warnings=[],
        locked_by="worker_current",
        locked_until=datetime.now(UTC),
    )

    assert _owns_claim(None, "worker_current", 2) is False
    assert _owns_claim(run, "worker_stale", 2) is False
    assert _owns_claim(run, "worker_current", 1) is False
    assert _owns_claim(run, "worker_current", 2) is True


def test_resume_claim_query_recovers_missing_or_expired_lease() -> None:
    query_result = MagicMock()
    query_result.first.return_value = None
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=query_result)

    claim = asyncio.run(
        ResumeRepository(session).claim_next(
            worker_id="worker_1",
            lease_seconds=60,
        )
    )

    assert claim is None
    statement = session.execute.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "resume_parse_runs.locked_until IS NULL" in sql
    assert "resume_parse_runs.locked_until <=" in sql


def test_resume_claim_moves_run_into_a_constraint_valid_processing_state() -> None:
    run = ResumeParseRun(
        workspace_id="ws_default",
        parse_run_id="rprun_001",
        resume_id="resume_001",
        run_no=1,
        status="pending",
        attempt_count=0,
        model_name="test-model",
        parser_version="1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="1.0.0",
        extraction_fingerprint="a" * 64,
        warnings=[],
    )
    resume = Resume(
        workspace_id="ws_default",
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="b" * 64,
        object_key="resumes/resume_001/source.txt",
    )
    query_result = MagicMock()
    query_result.first.return_value = (run, resume)
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=query_result)
    session.flush = AsyncMock()

    claim = asyncio.run(
        ResumeRepository(session).claim_next(
            worker_id="worker_001",
            lease_seconds=60,
        )
    )

    assert claim is not None
    assert run.status == ResumeParseStatus.RUNNING.value
    assert run.stage == ResumeParseStage.SOURCE_LOADING.value
    assert run.progress == Decimal("0.0500")
    assert run.completed_stages == [ResumeParseStage.QUEUED.value]
    assert run.state_version == 1
    session.flush.assert_awaited_once()


def test_resume_state_transition_rejects_inconsistent_success() -> None:
    run = ResumeParseRun()

    with pytest.raises(ValueError, match="must be completed"):
        transition_resume_parse_run(
            run,
            status=ResumeParseStatus.SUCCEEDED,
            stage=ResumeParseStage.PERSISTING,
            progress=Decimal("1"),
        )


def test_resume_list_query_filters_active_rows_and_latest_status() -> None:
    query_result = MagicMock()
    query_result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    session.execute = AsyncMock(return_value=query_result)

    rows, total = asyncio.run(
        ResumeRepository(session).list(
            page=2,
            page_size=10,
            keyword="Python",
            status=ResumeParseStatus.SUCCEEDED,
        )
    )

    assert rows == []
    assert total == 0
    sql = str(session.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert "resumes.deleted_at IS NULL" in sql
    assert "resumes.resume_id ILIKE" in sql
    assert "resumes.original_file_name ILIKE" in sql
    assert "resume_parse_runs.status" in sql


def test_resume_list_query_can_bind_exact_id_and_escape_wildcard_keywords() -> None:
    query_result = MagicMock()
    query_result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    session.execute = AsyncMock(return_value=query_result)

    asyncio.run(
        ResumeRepository(session).list(
            page=1,
            page_size=5,
            resume_id="resume_123",
            keyword="candidate%_",
            status=ResumeParseStatus.SUCCEEDED,
        )
    )

    compiled = session.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "resumes.resume_id =" in str(compiled)
    assert "%candidate\\%\\_%" in {str(value) for value in compiled.params.values()}


def make_settings(**overrides: object) -> Settings:
    values = {
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_llm_profile(**overrides: object) -> LLMProfileSettings:
    values: dict[str, object] = {
        "base_url": "https://llm.example.com/v1",
        "api_key": "secret-key",
        "model": "example-model",
        "timeout_seconds": 60.0,
        "max_retries": 0,
        "temperature": 0.0,
    }
    values.update(overrides)
    return LLMProfileSettings(**values)


def make_service(
    repository: MagicMock | None = None,
    storage: ResumeFileStorage | MagicMock | None = None,
) -> tuple[ResumeService, MagicMock, ResumeFileStorage | MagicMock, MagicMock]:
    repository = repository or MagicMock(spec=ResumeRepository)
    repository.flush = AsyncMock()
    if storage is None:
        storage = MagicMock(spec=ResumeFileStorage)
        storage.object_key.return_value = "resumes/resume_test/source.txt"
        storage.save = AsyncMock()
        storage.delete = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.rollback = AsyncMock()
    service = ResumeService(repository, session, storage, make_extractor(), 1024)
    return service, repository, storage, session


def test_resume_cleaner_builds_deterministic_evidence_segments() -> None:
    converter = MagicMock()
    cleaner = ResumeCleaningService(converter)

    first = asyncio.run(
        cleaner.clean(
            content="Python 后端开发\n\nFastAPI 项目".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    second = asyncio.run(
        cleaner.clean(
            content="Python 后端开发\n\nFastAPI 项目".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )

    assert first == second
    assert len(first.segments) == 2
    assert all(segment.segment_id.startswith("seg_") for segment in first.segments)
    assert first.content_hash
    assert [segment.position for segment in first.segments] == [0, 1]
    converter.convert.assert_not_called()


def test_resume_cleaner_recognizes_sections_and_preserves_order() -> None:
    cleaner = ResumeCleaningService(MagicMock())

    result = asyncio.run(
        cleaner.clean(
            content="专业技能：Python\n\nPython、PostgreSQL\n\n项目经历\n\n使用 FastAPI 开发服务".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )

    assert [segment.section for segment in result.segments] == [
        "skills",
        "skills",
        "project_experience",
        "project_experience",
    ]
    assert [segment.position for segment in result.segments] == list(range(4))


def test_resume_cleaner_preserves_ocr_section_boundaries() -> None:
    converter = MagicMock()
    converter.convert = AsyncMock(
        return_value=DocumentConversion(
            markdown=(
                "## 个人简介\n后端工程师\n\n"
                "## 技能\nPython FastAPI\n\n"
                "## 工作经历\nARTIFEX 后端开发"
            ),
            warning="rapidocr_conversion",
        )
    )
    cleaner = ResumeCleaningService(converter)

    result = asyncio.run(
        cleaner.clean(
            content=b"png-content",
            media_type="image/png",
            filename="candidate.png",
        )
    )

    assert [segment.section for segment in result.segments] == [
        "summary",
        "skills",
        "work_experience",
    ]
    assert result.warnings == ["rapidocr_conversion"]


def test_resume_cleaner_repairs_conservative_ocr_layout() -> None:
    converter = MagicMock()
    converter.convert = AsyncMock(
        return_value=DocumentConversion(
            markdown=(
                "实习经历\n\n"
                "参与企业智能问答系统研发，基于RAG架构优化知识检索流程。\n\n"
                "项目经历\n\n"
                "使用Qwen系列大模型完成简历信息抽取，实现字段结构化解\n\n"
                "析。\n\n"
                "技能能力\n\n"
                "□编程语言：Python、Java、C++。\n\n"
                "科研与竞赛\n\n"
                "口参与大模型应用相关科研项目。\n\n"
                "个人评价\n\n"
                "具备扎实的机器学习与深度学习基础，熟悉大语言模型\n\n"
                "训练到系统部署的完整AI工程流程。"
            ),
            warning="rapidocr_conversion",
        )
    )
    cleaner = ResumeCleaningService(converter)

    result = asyncio.run(
        cleaner.clean(
            content=b"pdf-content",
            media_type="application/pdf",
            filename="candidate.pdf",
        )
    )

    assert [(segment.section, segment.text) for segment in result.segments] == [
        ("work_experience", "实习经历"),
        (
            "work_experience",
            "参与企业智能问答系统研发，基于RAG架构优化知识检索流程。",
        ),
        ("project_experience", "项目经历"),
        (
            "project_experience",
            "使用Qwen系列大模型完成简历信息抽取，实现字段结构化解析。",
        ),
        ("skills", "技能能力"),
        ("skills", "- 编程语言：Python、Java、C++。"),
        ("other", "科研与竞赛"),
        ("other", "口参与大模型应用相关科研项目。"),
        ("summary", "个人评价"),
        (
            "summary",
            "具备扎实的机器学习与深度学习基础，熟悉大语言模型训练到系统部署的完整AI工程流程。",
        ),
    ]


def test_resume_skill_normalization_removes_spacing_without_using_job_dictionary() -> (
    None
):
    assert normalize_resume_skill_name(" Py Torch ") == "pytorch"
    assert normalize_resume_skill_name("C++") == "c++"


def test_resume_candidate_recall_uses_dictionary_alias_and_fuzzy_only_as_candidates() -> (
    None
):
    cleaner = ResumeCleaningService(MagicMock())
    cleaning = asyncio.run(
        cleaner.clean(
            content="技能\n\n使用 JS 和 Pythno 开发；使用 PyTorch 训练模型".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    catalog = [
        ResumeSkillCatalogEntry(
            "rskill_js", "JavaScript", "javascript", "language", (("JS", "js"),)
        ),
        ResumeSkillCatalogEntry("rskill_python", "Python", "python", "language"),
        ResumeSkillCatalogEntry("rskill_pytorch", "PyTorch", "pytorch", "framework"),
    ]

    candidates = recall_resume_skill_candidates(cleaning, catalog)

    assert [(item.candidate_skill_id, item.match_method) for item in candidates] == [
        ("rskill_js", "alias"),
        ("rskill_python", "fuzzy"),
        ("rskill_pytorch", "exact_name"),
    ]


def test_resume_candidate_recall_deduplicates_evidence_with_its_section() -> None:
    segment_id = "seg_0123456789abcdef"
    cleaning = ResumeCleaningResult(
        content_hash="a" * 64,
        segments=[
            {
                "segment_id": segment_id,
                "text": "Python",
                "section": "skills",
                "position": 0,
            },
            {
                "segment_id": segment_id,
                "text": "Python",
                "section": "work_experience",
                "position": 1,
            },
        ],
        warnings=[],
    )
    catalog = [ResumeSkillCatalogEntry("rskill_python", "Python", "python", "language")]

    candidate = recall_resume_skill_candidates(cleaning, catalog)[0]

    assert candidate.evidence_segment_ids == (segment_id,)
    assert candidate.evidence_sections == ("skills",)
    assert (
        calculate_resume_skill_confidence(
            candidate,
            mention_status="used",
            evidence_segment_ids=[segment_id],
            level=None,
        )
        > 0
    )


def test_resume_worker_continues_after_claim_and_processing_failures() -> None:
    worker = object.__new__(ResumeWorker)
    worker._stop_event = asyncio.Event()
    worker._poll_interval = 0
    claim = MagicMock()
    calls = 0

    async def claim_next():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database unavailable")
        return claim

    process_calls = 0

    async def process(_claim):
        nonlocal process_calls
        process_calls += 1
        if process_calls == 1:
            raise RuntimeError("failure save unavailable")
        worker.stop()

    worker._claim_next = claim_next
    worker._process = process

    asyncio.run(worker.run())

    assert calls == 3
    assert process_calls == 2


def test_resume_worker_cancels_extraction_after_lease_ownership_is_lost() -> None:
    async def exercise() -> None:
        worker = object.__new__(ResumeWorker)
        worker._worker_id = "worker_001"
        worker._lease_seconds = 0.03
        worker._llm_semaphore = asyncio.Semaphore(1)
        worker._file_storage = MagicMock()
        worker._file_storage.read = AsyncMock(return_value=b"resume")
        worker._cleaner = MagicMock()
        worker._cleaner.clean = AsyncMock(return_value=MagicMock())
        worker._recall_candidates = AsyncMock(return_value=[])
        worker._save_success = AsyncMock(return_value=False)
        worker._save_failure = AsyncMock()
        worker._release_claim = AsyncMock()
        extraction_started = asyncio.Event()
        extraction_cancelled = asyncio.Event()
        lease_checked = asyncio.Event()

        async def block_extraction(*_args: object) -> None:
            extraction_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                extraction_cancelled.set()
                raise

        worker._extractor = MagicMock()
        worker._extractor.extract = AsyncMock(side_effect=block_extraction)

        session = MagicMock(spec=AsyncSession)
        session_context = MagicMock()
        session_context.__aenter__ = AsyncMock(return_value=session)
        session_context.__aexit__ = AsyncMock(return_value=False)
        transaction_context = MagicMock()
        transaction_context.__aenter__ = AsyncMock(return_value=None)
        transaction_context.__aexit__ = AsyncMock(return_value=False)
        session.begin.return_value = transaction_context
        worker._session_factory = MagicMock(return_value=session_context)

        repository = MagicMock(spec=ResumeRepository)

        async def lose_claim(**_kwargs: object) -> bool:
            lease_checked.set()
            return False

        repository.renew_claim = AsyncMock(side_effect=lose_claim)
        claim = ResumeParseClaim(
            parse_run_id="rprun_001",
            resume_id="resume_001",
            attempt_count=1,
            object_key="resumes/resume_001/source.txt",
            file_name="resume.txt",
            media_type="text/plain",
        )

        with patch(
            "artifex.ingestion.resume_worker.ResumeRepository",
            return_value=repository,
        ):
            task = asyncio.create_task(worker._process(claim))
            await asyncio.wait_for(extraction_started.wait(), timeout=1)
            await asyncio.wait_for(lease_checked.wait(), timeout=1)

            await asyncio.wait_for(task, timeout=0.5)

        assert extraction_cancelled.is_set()
        worker._save_success.assert_not_awaited()
        worker._save_failure.assert_not_awaited()
        worker._release_claim.assert_not_awaited()

    asyncio.run(exercise())


def test_resume_worker_preserves_extraction_failure_details() -> None:
    worker = object.__new__(ResumeWorker)
    worker._worker_id = "worker_001"
    session = MagicMock(spec=AsyncSession)
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=False)
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=False)
    session.begin.return_value = transaction_context
    worker._session_factory = MagicMock(return_value=session_context)
    run = ResumeParseRun(
        parse_run_id="rprun_001",
        resume_id="resume_001",
        run_no=1,
        status="running",
        attempt_count=1,
        model_name="test-model",
        parser_version="1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="1.0.0",
        extraction_fingerprint="a" * 64,
        warnings=[],
        locked_by="worker_001",
        locked_until=datetime.now(UTC),
    )
    repository = MagicMock(spec=ResumeRepository)
    repository.lock_claim = AsyncMock(return_value=run)
    repository.flush = AsyncMock()
    claim = ResumeParseClaim(
        parse_run_id="rprun_001",
        resume_id="resume_001",
        attempt_count=1,
        object_key="resumes/resume_001/source.txt",
        file_name="resume.txt",
        media_type="text/plain",
    )
    error = ResumeExtractionError("LLM 简历抽取超时：完整调用超过 556 秒")

    with patch(
        "artifex.ingestion.resume_worker.ResumeRepository",
        return_value=repository,
    ):
        asyncio.run(worker._save_failure(claim, error))

    assert run.status == ResumeParseStatus.FAILED.value
    assert run.stage == ResumeParseStage.FAILED.value
    assert run.progress == Decimal("0")
    assert run.state_version == 1
    assert run.error_code == "RESUME_PARSE_FAILED"
    assert run.error_message == (
        "简历解析失败：ResumeExtractionError: LLM 简历抽取超时：完整调用超过 556 秒"
    )
    assert run.locked_by is None
    assert run.locked_until is None
    repository.flush.assert_awaited_once()


def test_resume_worker_auto_creates_out_of_catalog_skill() -> None:
    worker = object.__new__(ResumeWorker)
    worker._worker_id = "worker_001"
    worker._extractor = make_extractor()
    session = MagicMock(spec=AsyncSession)
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=False)
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=False)
    session.begin.return_value = transaction_context
    worker._session_factory = MagicMock(return_value=session_context)

    run = ResumeParseRun(
        parse_run_id="rprun_001",
        resume_id="resume_001",
        run_no=1,
        status="running",
        attempt_count=1,
        model_name="test-model",
        parser_version="1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="1.0.0",
        extraction_fingerprint="a" * 64,
        warnings=[],
        locked_by="worker_001",
        locked_until=datetime.now(UTC),
    )
    repository = MagicMock(spec=ResumeRepository)
    repository.lock_claim = AsyncMock(return_value=run)
    repository.delete_run_skills = AsyncMock()
    repository.resolve_canonical_skills = AsyncMock(
        return_value={"langgraph": SimpleNamespace(skill_id="skill_langgraph")}
    )
    repository.get_or_create_auto_skills = AsyncMock(
        return_value={
            "langgraph": ResumeSkill(
                resume_skill_id="rskill_langgraph",
                name="LangGraph",
                normalized_name="langgraph",
                category="data_ai",
                source="resume_extraction_auto",
                is_active=True,
            )
        }
    )
    repository.flush = AsyncMock()
    claim = ResumeParseClaim(
        parse_run_id="rprun_001",
        resume_id="resume_001",
        attempt_count=1,
        object_key="resumes/resume_001/source.txt",
        file_name="resume.txt",
        media_type="text/plain",
    )
    cleaning = ResumeCleaningResult(
        content_hash="b" * 64,
        segments=[
            {
                "segment_id": "seg_0123456789abcdef",
                "text": "使用 LangGraph",
                "section": "skills",
                "position": 0,
            }
        ],
        warnings=[],
    )
    outcome = ResumeExtractionOutcome(
        result=ResumeExtractionResult(
            schema_version="1.0.0",
            education=[],
            work_experience_years=0,
            work_experiences=[],
            project_experiences=[],
            skills=[
                ResumeExtractedSkill(
                    resume_skill_id=None,
                    name="LangGraph",
                    category="data_ai",
                    confidence=0.9,
                    evidence_segment_ids=["seg_0123456789abcdef"],
                    resolution_status="needs_review",
                    resolution_method=None,
                )
            ],
            overall_confidence=0.9,
            warnings=[],
        ),
        raw_response={},
        input_tokens=1,
        output_tokens=1,
        latency_ms=1,
    )

    with patch(
        "artifex.ingestion.resume_worker.ResumeRepository",
        return_value=repository,
    ):
        saved = asyncio.run(worker._save_success(claim, cleaning, outcome))

    assert saved is True
    assert run.status == ResumeParseStatus.SUCCEEDED.value
    assert run.stage == ResumeParseStage.COMPLETED.value
    assert run.progress == Decimal("1")
    assert run.completed_stages == list(RESUME_PARSE_PROCESSING_STAGES)
    assert run.state_version == 1
    repository.get_or_create_auto_skills.assert_awaited_once()
    proposals = repository.get_or_create_auto_skills.await_args.args[0]
    assert len(proposals) == 1
    assert proposals[0].normalized_name == "langgraph"
    row = repository.add_run_skills.call_args.args[0][0]
    assert row.review_candidate_id is None
    assert row.resume_skill_id == "rskill_langgraph"
    assert row.canonical_skill_id == "skill_langgraph"
    assert row.resolution_status == "resolved"
    assert row.resolution_method == "auto_created"
    assert run.parsed_result["skills"][0]["resume_skill_id"] == ("rskill_langgraph")
    assert run.parsed_result["skills"][0]["resolution_status"] == "resolved"
    assert run.parsed_result["skills"][0]["resolution_method"] == "auto_created"
    assert run.parsed_result["skills"][0]["canonical_skill_id"] == "skill_langgraph"
    assert run.parsed_result["evidence_profile"]["episodes"] == []
    repository.add_candidate_evidence.assert_awaited_once()
    evidence_run, episodes, claims = repository.add_candidate_evidence.call_args.args
    assert evidence_run.resume_parse_run_id == claim.parse_run_id
    assert evidence_run.status == "succeeded"
    assert episodes == []
    assert claims == []
    assert run.extraction_fingerprint == build_resume_extraction_fingerprint(
        content_hash=cleaning.content_hash,
        model_name=run.model_name,
        runtime_provider=worker._extractor.runtime_provider,
        endpoint_hostname=worker._extractor.endpoint_hostname,
        output_strategy=worker._extractor.output_strategy,
        runtime_version=worker._extractor.runtime_version,
        graph_version=worker._extractor.graph_version,
        prompt_version=run.prompt_version,
        schema_version=run.schema_version,
        extractor_version=run.extractor_version,
    )


def test_resume_llm_decisions_cannot_add_skills_or_foreign_evidence() -> None:
    candidate = ResumeSkillCandidate(
        candidate_skill_id="rskill_python",
        skill_name="Python",
        category="language",
        match_method="exact_name",
        match_score=1.0,
        evidence_segment_ids=("seg_0123456789abcdef",),
        evidence_sections=("skills",),
    )
    payload = {
        "schema_version": "1.0.0",
        "education": [],
        "work_experiences": [],
        "project_experiences": [],
        "skill_decisions": [
            {
                "candidate_skill_id": "rskill_unknown",
                "mention_status": "used",
                "evidence_segment_ids": ["seg_0123456789abcdef"],
            },
        ],
        "discovered_skills": [],
        "warnings": [],
    }

    try:
        ResumeLLMExtractionResult.model_validate(
            payload,
            context={"skill_candidates": {candidate.candidate_skill_id: candidate}},
        )
    except ValueError as error:
        assert "候选集合外" in str(error)
    else:
        raise AssertionError("expected candidate validation error")


def test_resume_confidence_uses_match_section_context_and_evidence() -> None:
    candidate = ResumeSkillCandidate(
        candidate_skill_id="rskill_python",
        skill_name="Python",
        category="language",
        match_method="exact_name",
        match_score=1.0,
        evidence_segment_ids=("seg_0123456789abcdef",),
        evidence_sections=("skills",),
    )

    confidence = calculate_resume_skill_confidence(
        candidate,
        mention_status="used",
        evidence_segment_ids=["seg_0123456789abcdef"],
        level="advanced",
    )

    assert confidence >= 0.90
    assert (
        resolution_status_for_confidence(confidence, mention_status="used")
        == "resolved"
    )
    assert (
        resolution_status_for_confidence(0.99, mention_status="negated") == "unresolved"
    )


def test_resume_experience_months_merges_overlapping_roles() -> None:
    experiences = [
        {"start_date": "2023-01", "end_date": "2023-12"},
        {"start_date": "2023-06", "end_date": "2024-03"},
        {"start_date": "2025-01", "end_date": "present"},
    ]

    months = calculate_experience_months(
        experiences,
        today=date(2025, 3, 1),
    )

    assert months == 18


def test_resume_extractor_confirms_only_candidate_and_fuses_rule_confidence() -> None:
    cleaner = ResumeCleaningService(MagicMock())
    cleaning = asyncio.run(
        cleaner.clean(
            content="工作经历\n\n2023-01 至 2023-12 使用 Python 开发服务".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    evidence_id = cleaning.segments[1].segment_id
    candidate = ResumeSkillCandidate(
        candidate_skill_id="rskill_python",
        skill_name="Python",
        category="language",
        match_method="exact_name",
        match_score=1.0,
        evidence_segment_ids=(evidence_id,),
        evidence_sections=("work_experience",),
    )
    runtime = FakeStructuredLLMRuntime(
        {
            "schema_version": "1.0.0",
            "education": [],
            "work_experiences": [
                {
                    "start_date": "2023-01",
                    "end_date": "2023-12",
                    "evidence_segment_ids": [evidence_id],
                }
            ],
            "project_experiences": [],
            "skill_decisions": [
                {
                    "candidate_skill_id": "rskill_python",
                    "mention_status": "used",
                    "level": "advanced",
                    "experience_months": 60,
                    "evidence_segment_ids": [evidence_id],
                }
            ],
            "discovered_skills": [],
            "warnings": [],
        }
    )
    extractor = ResumeExtractor(runtime, make_llm_profile())

    outcome = asyncio.run(extractor.extract(cleaning, [candidate]))

    assert len(outcome.result.skills) == 1
    skill = outcome.result.skills[0]
    assert skill.resume_skill_id == "rskill_python"
    assert skill.resolution_status == "resolved"
    assert skill.experience_months == 12
    assert outcome.result.work_experience_years == 1.0
    assert outcome.raw_response["kind"] == "response"
    assert outcome.input_tokens == 10
    assert outcome.output_tokens == 5
    assert runtime.calls[0]["output_type"] is ResumeLLMExtractionResult
    context = runtime.calls[0]["validation_context"]
    assert context["evidence_segment_ids"] == frozenset(
        segment.segment_id for segment in cleaning.segments
    )
    assert context["skill_candidates"] == {"rskill_python": candidate}


def test_resume_extractor_discovers_catalog_missing_skill_for_review() -> None:
    cleaner = ResumeCleaningService(MagicMock())
    cleaning = asyncio.run(
        cleaner.clean(
            content="项目经历\n\n使用 LangGraph 构建多智能体工作流".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    evidence_id = cleaning.segments[1].segment_id
    extractor = ResumeExtractor(
        FakeStructuredLLMRuntime(
            {
                "schema_version": "1.0.0",
                "education": [],
                "work_experiences": [],
                "project_experiences": [],
                "skill_decisions": [],
                "discovered_skills": [
                    {
                        "name": "LangGraph",
                        "category": "data_ai",
                        "mention_status": "used",
                        "level": None,
                        "experience_months": None,
                        "evidence_segment_ids": [evidence_id],
                    }
                ],
                "warnings": [],
            }
        ),
        make_llm_profile(),
    )

    outcome = asyncio.run(extractor.extract(cleaning, []))

    assert len(outcome.result.skills) == 1
    skill = outcome.result.skills[0]
    assert skill.resume_skill_id is None
    assert skill.name == "LangGraph"
    assert skill.category == "data_ai"
    assert skill.resolution_status == "needs_review"
    assert skill.resolution_method is None
    assert 0 < outcome.result.overall_confidence < 1


def test_resume_extractor_uses_zero_confidence_when_no_skill_is_extracted() -> None:
    cleaner = ResumeCleaningService(MagicMock())
    cleaning = asyncio.run(
        cleaner.clean(
            content="个人简介\n\n应届毕业生".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    extractor = ResumeExtractor(
        FakeStructuredLLMRuntime(
            {
                "schema_version": "1.0.0",
                "education": [],
                "work_experiences": [],
                "project_experiences": [],
                "skill_decisions": [],
                "discovered_skills": [],
                "warnings": [],
            }
        ),
        make_llm_profile(),
    )

    outcome = asyncio.run(extractor.extract(cleaning, []))

    assert outcome.result.skills == []
    assert outcome.result.overall_confidence == 0.0


def test_resume_extractor_version_invalidates_existing_fingerprint() -> None:
    inputs = {
        "content_hash": "a" * 64,
        "model_name": "test-model",
        "runtime_provider": "test",
        "endpoint_hostname": "test.local",
        "output_strategy": "prompted_json",
        "runtime_version": "test-runtime/1.0",
        "graph_version": "test-graph/1.0",
        "prompt_version": "1.0.0",
        "schema_version": "1.0.0",
    }

    assert RESUME_EXTRACTOR_VERSION == "llm-resume-experience-evidence/3.0.0"
    assert build_resume_extraction_fingerprint(
        **inputs,
        extractor_version=RESUME_EXTRACTOR_VERSION,
    ) != build_resume_extraction_fingerprint(
        **inputs,
        extractor_version="llm-resume-skill-discovery/2.1.0",
    )


def test_resume_runtime_identity_invalidates_existing_fingerprint() -> None:
    inputs = {
        "content_hash": "a" * 64,
        "model_name": "test-model",
        "runtime_provider": "openai",
        "endpoint_hostname": "api.openai.com",
        "output_strategy": "prompted_json",
        "runtime_version": "test-runtime/1.0",
        "graph_version": "test-graph/1.0",
        "prompt_version": "1.0.0",
        "schema_version": "1.0.0",
        "extractor_version": RESUME_EXTRACTOR_VERSION,
    }
    baseline = build_resume_extraction_fingerprint(**inputs)

    for field, changed_value in {
        "runtime_provider": "alibaba",
        "endpoint_hostname": "dashscope.aliyuncs.com",
        "output_strategy": "json_object",
        "runtime_version": "test-runtime/2.0",
        "graph_version": "test-graph/2.0",
    }.items():
        changed = {**inputs, field: changed_value}
        assert build_resume_extraction_fingerprint(**changed) != baseline


def test_resume_extractor_enforces_total_run_timeout() -> None:
    cleaner = ResumeCleaningService(MagicMock())
    cleaning = asyncio.run(
        cleaner.clean(
            content="个人简介\n\n应届毕业生".encode(),
            media_type="text/plain",
            filename="resume.txt",
        )
    )
    runtime = FakeStructuredLLMRuntime()
    extractor = ResumeExtractor(
        runtime,
        make_llm_profile(timeout_seconds=0.01, max_retries=1),
    )
    assert extractor._timeout_seconds == pytest.approx(0.03)

    async def run_forever(**_kwargs: object) -> None:
        await asyncio.sleep(60)

    runtime.run = run_forever  # type: ignore[method-assign]

    try:
        asyncio.run(extractor.extract(cleaning, []))
    except ResumeExtractionError as error:
        assert str(error) == "LLM 简历抽取超时：完整调用超过 0.03 秒"
    else:
        raise AssertionError("expected total resume extraction timeout")


def test_resume_extractor_reserves_retry_backoff_budget() -> None:
    extractor = ResumeExtractor(
        FakeStructuredLLMRuntime(),
        make_llm_profile(timeout_seconds=60, max_retries=2),
    )

    assert extractor._timeout_seconds == 196


def test_service_accepts_valid_text_resume_and_creates_pending_run() -> None:
    service, repository, storage, _ = make_service()

    result = asyncio.run(
        service.create(
            file_name="candidate.txt",
            declared_content_type="text/plain",
            content="Python 后端开发".encode(),
        )
    )

    assert result.parse_status == "pending"
    assert result.resume_id.startswith("resume_")
    storage.save.assert_awaited_once()
    resume = repository.add_resume.call_args.args[0]
    run = repository.add_parse_run.call_args.args[0]
    assert resume.file_sha256
    assert resume.object_key == "resumes/resume_test/source.txt"
    assert run.resume_id == resume.resume_id
    assert run.status == "pending"
    assert run.stage == ResumeParseStage.QUEUED.value
    assert run.progress == Decimal("0")
    assert run.completed_stages == []
    assert run.state_version == 0
    assert run.skill_review_mode == "auto"
    extractor = service._extractor
    assert run.extraction_fingerprint == build_resume_extraction_fingerprint(
        content_hash=resume.file_sha256,
        model_name=extractor.model_name,
        runtime_provider=extractor.runtime_provider,
        endpoint_hostname=extractor.endpoint_hostname,
        output_strategy=extractor.output_strategy,
        runtime_version=extractor.runtime_version,
        graph_version=extractor.graph_version,
        prompt_version=extractor.prompt_version,
        schema_version=extractor.schema_version,
        extractor_version=extractor.extractor_version,
    )
    repository.flush.assert_awaited_once_with()


@pytest.mark.parametrize(
    ("database_error", "expected_error"),
    [
        (RuntimeError("database unavailable"), RuntimeError),
        (
            IntegrityError("INSERT", {}, Exception("duplicate")),
            ResumeConflictError,
        ),
    ],
)
def test_service_removes_saved_resume_when_database_write_fails(
    database_error: BaseException,
    expected_error: type[BaseException],
) -> None:
    service, repository, storage, session = make_service()
    repository.flush = AsyncMock(side_effect=database_error)

    with pytest.raises(expected_error):
        asyncio.run(
            service.create(
                file_name="candidate.txt",
                declared_content_type="text/plain",
                content=b"Python backend",
            )
        )

    session.rollback.assert_awaited_once_with()
    storage.delete.assert_awaited_once_with("resumes/resume_test/source.txt")


def test_service_accepts_images_with_real_storage(tmp_path: Path) -> None:
    storage = ResumeFileStorage(tmp_path)
    service, repository, _, _ = make_service(storage=storage)
    cases = (
        ("candidate.jpg", b"\xff\xd8\xffjpeg", "image/jpeg", ".jpg"),
        ("candidate.png", b"\x89PNG\r\n\x1a\npng", "image/png", ".png"),
        ("candidate.tif", b"II*\x00little", "image/tiff", ".tiff"),
        ("candidate.tiff", b"MM\x00*big", "image/tiff", ".tiff"),
        ("candidate.webp", b"RIFFsizeWEBPdata", "image/webp", ".webp"),
    )

    for file_name, content, media_type, suffix in cases:
        result = asyncio.run(
            service.create(
                file_name=file_name,
                declared_content_type=media_type,
                content=content,
            )
        )

        assert result.parse_status == "pending"
        resume = repository.add_resume.call_args.args[0]
        assert resume.detected_content_type == media_type
        assert resume.object_key.endswith(f"/source{suffix}")
        assert (tmp_path / resume.object_key).read_bytes() == content


def test_service_rejects_oversized_resume_before_storage_write() -> None:
    service, _, storage, _ = make_service()

    try:
        asyncio.run(
            service.create(
                file_name="candidate.txt",
                declared_content_type="text/plain",
                content=b"x" * 1025,
            )
        )
    except ResumeFileTooLargeError:
        pass
    else:
        raise AssertionError("expected ResumeFileTooLargeError")

    storage.save.assert_not_awaited()


def test_service_rejects_docx_with_zip_bomb_compression_ratio() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        archive.writestr("word/document.xml", "x" * (2 * 1024 * 1024))
    content = buffer.getvalue()
    service, _, storage, _ = make_service()
    service.max_file_size_bytes = len(content) + 1

    with pytest.raises(InvalidResumeFileError, match="压缩比"):
        asyncio.run(
            service.create(
                file_name="candidate.docx",
                declared_content_type=(
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
                content=content,
            )
        )

    storage.save.assert_not_awaited()


def test_service_accepts_bounded_docx_archive() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        archive.writestr("word/document.xml", "<document>Python</document>")
    content = buffer.getvalue()
    service, repository, storage, _ = make_service()

    result = asyncio.run(
        service.create(
            file_name="candidate.docx",
            declared_content_type=None,
            content=content,
        )
    )

    assert result.parse_status == "pending"
    assert repository.add_resume.call_args.args[0].detected_content_type.endswith(
        "wordprocessingml.document"
    )
    storage.save.assert_awaited_once()


def test_service_rejects_docx_with_unsafe_archive_path() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        archive.writestr("word/document.xml", "<document />")
        archive.writestr("../outside.xml", "unsafe")
    content = buffer.getvalue()
    service, _, storage, _ = make_service()

    with pytest.raises(InvalidResumeFileError, match="路径"):
        asyncio.run(
            service.create(
                file_name="candidate.docx",
                declared_content_type=None,
                content=content,
            )
        )

    storage.save.assert_not_awaited()


def test_service_gets_enriched_independent_resume_skill() -> None:
    now = datetime.now(UTC)
    repository = MagicMock(spec=ResumeRepository)
    repository.get_active = AsyncMock(
        return_value=Resume(
            resume_id="resume_001",
            original_file_name="candidate.txt",
            detected_content_type="text/plain",
            file_size=10,
            file_sha256="a" * 64,
            object_key="resumes/resume_001/source.txt",
        )
    )
    repository.get_latest_run = AsyncMock(
        return_value=ResumeParseRun(
            parse_run_id="rprun_001",
            resume_id="resume_001",
            run_no=1,
            status="succeeded",
            attempt_count=1,
            skill_review_mode="auto",
            model_name="test-model",
            parser_version="resume-cleaner/1.0.0",
            prompt_version="1.0.0",
            schema_version="1.0.0",
            extractor_version="llm-resume-extractor/1.0.0",
            extraction_fingerprint="b" * 64,
            cleaning_result={
                "segments": [
                    {"segment_id": "seg_0123456789abcdef", "text": "使用 Python"}
                ]
            },
            parsed_result={
                "schema_version": "1.0.0",
                "education": [],
                "work_experience_years": 1.0,
                "work_experiences": [],
                "project_experiences": [],
                "skills": [],
                "overall_confidence": 0.9,
                "warnings": [],
            },
            warnings=[],
            created_at=now,
            updated_at=now,
        )
    )
    repository.list_run_skills = AsyncMock(
        return_value=[
            ResumeRunSkill(
                resume_run_skill_id="rrskill_001",
                parse_run_id="rprun_001",
                source_skill_index=0,
                resume_skill_id="rskill_python",
                extracted_name="Python",
                normalized_name="python",
                extracted_category="programming_language",
                level="intermediate",
                experience_months=12,
                confidence=Decimal("0.9"),
                evidence_segment_ids=["seg_0123456789abcdef"],
                resolution_status="resolved",
                resolution_method="exact_name",
            )
        ]
    )
    repository.list_mappings = AsyncMock(return_value=[])
    service, _, _, _ = make_service(repository=repository)

    result = asyncio.run(service.get("resume_001"))

    skill = result.candidate_profile["skills"][0]
    assert skill["resume_skill_id"] == "rskill_python"
    assert skill["evidence_text"] == "使用 Python"
    assert skill["mapped_job_skills"] == []


def test_parse_endpoint_maps_file_size_error_to_contract_envelope() -> None:
    service = MagicMock(spec=ResumeService)
    service.max_file_size_bytes = 10
    service.create = AsyncMock(side_effect=ResumeFileTooLargeError())
    upload = UploadFile(filename="resume.txt", file=BytesIO(b"too large"))

    response = asyncio.run(parse_resume(service=service, file=upload))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 413
    assert json.loads(response.body)["error"]["code"] == "FILE_TOO_LARGE"


def test_get_endpoint_returns_nullable_pending_profile() -> None:
    service = MagicMock(spec=ResumeService)
    service.get = AsyncMock(
        return_value=ResumeDetailResult(
            resume_id="resume_001",
            file_name="resume.txt",
            parse_status="pending",
            candidate_profile=None,
            warnings=[],
            failure=None,
        )
    )

    result = asyncio.run(get_resume("resume_001", service))

    assert result["data"]["candidate_profile"] is None
    assert result["data"]["parse_status"] == "pending"
    assert "skill_review_mode" not in result["data"]


def test_resume_service_lists_summaries_with_filters() -> None:
    repository = MagicMock(spec=ResumeRepository)
    repository.list = AsyncMock(
        return_value=(
            [
                ResumeSummaryRow(
                    resume_id="resume_001",
                    file_name="candidate.pdf",
                    parse_status="succeeded",
                    created_at=datetime(2026, 8, 3, tzinfo=UTC),
                    updated_at=datetime(2026, 8, 4, tzinfo=UTC),
                )
            ],
            1,
        )
    )
    service, _, _, _ = make_service(repository=repository)

    result = asyncio.run(
        service.list(
            page=2,
            page_size=10,
            keyword="candidate",
            status=ResumeParseStatus.SUCCEEDED,
        )
    )

    assert result == ResumePageResult(
        items=[
            ResumeSummaryResult(
                resume_id="resume_001",
                file_name="candidate.pdf",
                parse_status="succeeded",
                created_at=datetime(2026, 8, 3, tzinfo=UTC),
                updated_at=datetime(2026, 8, 4, tzinfo=UTC),
            )
        ],
        page=2,
        page_size=10,
        total=1,
        has_next=False,
    )
    assert result.items[0].resume_id == "resume_001"
    repository.list.assert_awaited_once_with(
        page=2,
        page_size=10,
        keyword="candidate",
        status=ResumeParseStatus.SUCCEEDED,
    )


def test_resume_list_rejects_oversized_keyword_before_repository() -> None:
    repository = MagicMock(spec=ResumeRepository)
    repository.list = AsyncMock()
    service, _, _, _ = make_service(repository=repository)

    with pytest.raises(QueryInputValidationError, match="keyword"):
        asyncio.run(
            service.list(
                page=1,
                page_size=20,
                keyword="k" * (MAX_QUERY_TEXT_CHARS + 1),
            )
        )

    repository.list.assert_not_awaited()


def test_list_endpoint_returns_paginated_resume_summaries() -> None:
    service = MagicMock(spec=ResumeService)
    service.list = AsyncMock(
        return_value=ResumePageResult(
            items=[
                ResumeSummaryResult(
                    resume_id="resume_001",
                    file_name="candidate.pdf",
                    parse_status="succeeded",
                    created_at=datetime(2026, 8, 3, tzinfo=UTC),
                    updated_at=datetime(2026, 8, 4, tzinfo=UTC),
                )
            ],
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_resumes(
            service=service,
            page=1,
            page_size=20,
            keyword="candidate",
            status_filter=ResumeParseStatus.SUCCEEDED,
        )
    )

    assert result["data"]["items"][0]["resume_id"] == "resume_001"
    assert result["data"]["items"][0]["parse_status"] == "succeeded"
    service.list.assert_awaited_once_with(
        page=1,
        page_size=20,
        keyword="candidate",
        status=ResumeParseStatus.SUCCEEDED,
    )


def test_resume_service_unarchives_resume_and_clears_purge_schedule() -> None:
    service, repository, _, _ = make_service()
    resume = Resume(
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_001/source.txt",
        deleted_at=datetime.now(UTC),
        purge_after=datetime.now(UTC),
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.get_latest_run = AsyncMock(return_value=None)

    result = asyncio.run(service.unarchive(resume.resume_id))

    assert result.status == "active"
    assert resume.deleted_at is None
    assert resume.purge_after is None
    repository.get_latest_run.assert_awaited_once_with(
        resume.resume_id,
        for_update=True,
    )
    repository.flush.assert_awaited_once_with()


def test_resume_unarchive_requeues_cancelled_parse_run() -> None:
    service, repository, _, _ = make_service()
    resume = Resume(
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_001/source.txt",
        deleted_at=datetime.now(UTC),
    )
    run = ResumeParseRun(
        parse_run_id="rprun_001",
        resume_id=resume.resume_id,
        run_no=1,
        status="cancelled",
        attempt_count=2,
        skill_review_mode="auto",
        cleaning_result={"segments": []},
        cleaned_content_hash="c" * 64,
        model_name="test-model",
        parser_version="resume-cleaner/1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
        extraction_fingerprint="b" * 64,
        parsed_result={"skills": []},
        overall_confidence=Decimal("0.8"),
        warnings=["stale"],
        input_tokens=10,
        output_tokens=5,
        latency_ms=20,
        error_code="CANCELLED",
        error_message="archived",
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.get_latest_run = AsyncMock(return_value=run)
    repository.delete_run_skills = AsyncMock()

    result = asyncio.run(service.unarchive(resume.resume_id))

    assert result.status == "active"
    assert run.status == "pending"
    assert run.stage == ResumeParseStage.QUEUED.value
    assert run.progress == Decimal("0")
    assert run.completed_stages == []
    assert run.state_version == 1
    assert run.attempt_count == 2
    assert run.cleaning_result is None
    assert run.cleaned_content_hash is None
    assert run.parsed_result is None
    assert run.overall_confidence is None
    assert run.warnings == []
    assert run.input_tokens is None
    assert run.output_tokens is None
    assert run.latency_ms is None
    assert run.error_code is None
    assert run.error_message is None
    assert run.locked_by is None
    assert run.locked_until is None
    assert run.started_at is None
    assert run.finished_at is None
    repository.get_latest_run.assert_awaited_once_with(
        resume.resume_id,
        for_update=True,
    )
    repository.delete_run_skills.assert_awaited_once_with(run.parse_run_id)


@pytest.mark.parametrize("parse_status", ["pending", "running"])
def test_resume_archive_completes_cancelled_parse_run(parse_status: str) -> None:
    service, repository, _, _ = make_service()
    resume = Resume(
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_001/source.txt",
    )
    run = ResumeParseRun(
        parse_run_id="rprun_001",
        resume_id=resume.resume_id,
        run_no=1,
        status=parse_status,
        attempt_count=1,
        skill_review_mode="auto",
        model_name="test-model",
        parser_version="resume-cleaner/1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
        extraction_fingerprint="b" * 64,
        warnings=[],
        locked_by="worker_001" if parse_status == "running" else None,
        locked_until=datetime.now(UTC) if parse_status == "running" else None,
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.get_latest_run = AsyncMock(return_value=run)

    result = asyncio.run(service.archive(resume.resume_id))

    assert result.status == "archived"
    assert run.status == "cancelled"
    assert run.stage == ResumeParseStage.CANCELLED.value
    assert run.progress == Decimal("0")
    assert run.state_version == 1
    assert run.finished_at is not None
    assert run.locked_by is None
    assert run.locked_until is None
    assert resume.deleted_at == run.finished_at
    repository.get_latest_run.assert_awaited_once_with(
        resume.resume_id,
        for_update=True,
    )
    repository.flush.assert_awaited_once_with()


def test_resume_delete_locks_active_record_before_removing_file() -> None:
    service, repository, storage, session = make_service()
    resume = Resume(
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_001/source.txt",
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.hard_delete = AsyncMock()

    asyncio.run(service.delete(resume.resume_id))

    repository.get_for_update.assert_awaited_once_with(resume.resume_id)
    repository.hard_delete.assert_awaited_once_with(resume)
    storage.delete.assert_not_awaited()

    asyncio.run(run_post_commit_callbacks(session))

    storage.delete.assert_awaited_once_with(resume.object_key)


def test_resume_service_unarchive_is_idempotent_for_active_resume() -> None:
    service, repository, _, _ = make_service()
    resume = Resume(
        resume_id="resume_001",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_001/source.txt",
    )
    repository.get_for_update = AsyncMock(return_value=resume)

    result = asyncio.run(service.unarchive(resume.resume_id))

    assert result.status == "active"
    repository.get_latest_run.assert_not_called()
    repository.flush.assert_not_awaited()


def test_unarchive_resume_endpoint_maps_missing_resume() -> None:
    service = MagicMock(spec=ResumeService)
    service.unarchive = AsyncMock(side_effect=ResumeNotFoundError("resume_missing"))

    response = asyncio.run(unarchive_resume("resume_missing", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == "RESUME_NOT_FOUND"


def test_resume_skill_service_unarchives_skill() -> None:
    repository = MagicMock(spec=ResumeRepository)
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    skill = ResumeSkill(
        resume_skill_id="rskill_python",
        name="Python",
        normalized_name="python",
        category="programming_language",
        source="resume_extraction_auto",
        is_active=False,
    )
    repository.get_resume_skill_for_update = AsyncMock(return_value=skill)

    result = asyncio.run(
        ResumeSkillService(repository, session).unarchive(skill.resume_skill_id)
    )

    assert result.status == "active"
    assert skill.is_active is True
    session.flush.assert_awaited_once_with()


def test_resume_skill_service_rejects_unarchiving_merged_source() -> None:
    repository = MagicMock(spec=ResumeRepository)
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    skill = ResumeSkill(
        resume_skill_id="rskill_source",
        name="Source",
        normalized_name="source",
        category="programming_language",
        source="resume_extraction_auto",
        is_active=False,
        merged_into_skill_id="rskill_target",
    )
    repository.get_resume_skill_for_update = AsyncMock(return_value=skill)

    with pytest.raises(ResumeSkillTransitionError, match="合并的来源技能"):
        asyncio.run(
            ResumeSkillService(repository, session).unarchive(skill.resume_skill_id)
        )

    session.flush.assert_not_awaited()


def test_unarchive_resume_skill_endpoint_maps_transition_conflict() -> None:
    service = MagicMock(spec=ResumeSkillService)
    service.unarchive = AsyncMock(
        side_effect=ResumeSkillTransitionError("已合并的来源技能不能取消归档")
    )

    response = asyncio.run(unarchive_resume_skill("rskill_source", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert (
        json.loads(response.body)["error"]["code"] == "RESUME_SKILL_INVALID_TRANSITION"
    )


def test_openapi_declares_async_resume_contract() -> None:
    schema = create_app().openapi()
    list_operation = schema["paths"]["/api/v1/resumes"]["get"]
    parse = schema["paths"]["/api/v1/resumes/parse"]["post"]
    get = schema["paths"]["/api/v1/resumes/{resume_id}"]["get"]

    assert list_operation["operationId"] == "listResumes"
    assert list_operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ResumeListResponse"}
    assert {parameter["name"] for parameter in list_operation["parameters"]} == {
        "page",
        "page_size",
        "keyword",
        "status",
    }
    assert "202" in parse["responses"]
    assert "200" not in parse["responses"]
    assert parse["responses"]["202"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ResumeParseAcceptedResponse"
    }
    assert get["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ResumeParseResponse"
    }
    multipart = parse["requestBody"]["content"]["multipart/form-data"]["schema"]
    multipart_schema = schema["components"]["schemas"][
        multipart["$ref"].rsplit("/", 1)[-1]
    ]
    assert set(multipart_schema["properties"]) == {"file"}


def test_resume_models_are_registered_on_shared_metadata() -> None:
    assert {
        "resumes",
        "resume_parse_runs",
        "resume_skills",
        "resume_skill_aliases",
        "resume_skill_relations",
        "resume_skill_review_candidates",
        "resume_run_skills",
        "resume_job_skill_mappings",
    } <= set(Base.metadata.tables)

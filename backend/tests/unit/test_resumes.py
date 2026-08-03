import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
import json
from unittest.mock import AsyncMock, MagicMock

from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.resumes import get_resume, parse_resume
from artifex.cleaning.resume import ResumeCleaningService
from artifex.extraction.resume import ResumeExtractor
from artifex.extraction.resume import ResumeExtractionResult
from artifex.ingestion.resume_service import (
    ResumeDetailResult,
    ResumeFileTooLargeError,
    ResumeService,
)
from artifex.main import create_app
from artifex.models import Base
from artifex.models.resume import Resume, ResumeParseRun, ResumeRunSkill
from artifex.ontology.resume_skill import normalize_resume_skill_name
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.resumes import ResumeRepository


def make_extractor() -> MagicMock:
    extractor = MagicMock(spec=ResumeExtractor)
    extractor.model_name = "test-model"
    extractor.prompt_version = "1.0.0"
    extractor.schema_version = "1.0.0"
    extractor.extractor_version = "llm-resume-extractor/1.0.0"
    return extractor


def make_service(
    repository: MagicMock | None = None,
    storage: MagicMock | None = None,
) -> tuple[ResumeService, MagicMock, MagicMock, MagicMock]:
    repository = repository or MagicMock(spec=ResumeRepository)
    repository.flush = AsyncMock()
    storage = storage or MagicMock(spec=ResumeFileStorage)
    storage.object_key.return_value = "resumes/resume_test/source.txt"
    storage.save = AsyncMock()
    storage.delete = AsyncMock()
    session = MagicMock(spec=AsyncSession)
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
    converter.convert.assert_not_called()


def test_resume_skill_normalization_removes_spacing_without_using_job_dictionary() -> None:
    assert normalize_resume_skill_name(" Py Torch ") == "pytorch"
    assert normalize_resume_skill_name("C++") == "c++"


def test_resume_extraction_rejects_duplicate_normalized_skill_names() -> None:
    payload = {
        "schema_version": "1.0.0",
        "education": [],
        "work_experience_years": 0,
        "work_experiences": [],
        "project_experiences": [],
        "skills": [
            {
                "name": "Py Torch",
                "confidence": 0.9,
                "evidence_segment_ids": ["seg_0123456789abcdef"],
            },
            {
                "name": "PyTorch",
                "confidence": 0.8,
                "evidence_segment_ids": ["seg_0123456789abcdef"],
            },
        ],
        "overall_confidence": 0.8,
        "warnings": [],
    }

    try:
        ResumeExtractionResult.model_validate(payload)
    except ValueError as error:
        assert "重复" in str(error)
    else:
        raise AssertionError("expected duplicate skill validation error")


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
    assert len(run.extraction_fingerprint) == 64
    repository.flush.assert_awaited_once_with()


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


def test_openapi_declares_async_resume_contract() -> None:
    schema = create_app().openapi()
    parse = schema["paths"]["/api/v1/resumes/parse"]["post"]
    get = schema["paths"]["/api/v1/resumes/{resume_id}"]["get"]

    assert "202" in parse["responses"]
    assert "200" not in parse["responses"]
    assert parse["responses"]["202"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ResumeParseAcceptedResponse"
    }
    assert get["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ResumeParseResponse"
    }


def test_resume_models_are_registered_on_shared_metadata() -> None:
    assert {
        "resumes",
        "resume_parse_runs",
        "resume_skills",
        "resume_skill_aliases",
        "resume_run_skills",
        "resume_job_skill_mappings",
    } <= set(Base.metadata.tables)

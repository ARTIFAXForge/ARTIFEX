from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
from jsonschema import Draft202012Validator
from openai import AsyncOpenAI
import pytest
from pydantic_ai.models.test import TestModel

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import Settings
from artifex.extraction import (
    JobExtractionError,
    JobExtractionOutcome,
    JobExtractionResult,
    JobPostingExtractor,
)
from artifex.ingestion.import_worker import ImportWorker
from artifex.llm import create_llm_model
from artifex.models.extraction import ExtractionStatus
from artifex.models.job import JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.occupation_field import OccupationField
from artifex.ontology import FieldCatalogEntry
from artifex.models.import_task import (
    ImportTask,
    ImportTaskItem,
    RawJobPosting,
    TaskStatus,
)
from artifex.models.skill import Skill
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import (
    ImportTaskRepository,
    ImportWorkItem,
)
from artifex.storage.postgres.job_skills import JobSkillRepository
from artifex.storage.postgres.outbox import OutboxRepository


ROOT = Path(__file__).resolve().parents[3]


def make_settings(**overrides: object) -> Settings:
    values = {
        "llm_base_url": "https://llm.example.com/v1",
        "llm_api_key": "secret-key",
        "llm_model": "example-model",
        "llm_max_retries": 0,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_cleaning_result() -> dict[str, object]:
    return (
        JobPostingCleaner()
        .clean(
            title="高级机器学习工程师",
            raw_text="负责机器学习模型研发。\n要求熟练使用 Python。",
        )
        .to_dict()
    )


def make_extraction_data(
    *,
    title_segment_id: str,
    body_segment_ids: list[str],
) -> dict[str, object]:
    first_body = body_segment_ids[0]
    skill_body = body_segment_ids[-1]
    return {
        "schema_version": "1.2.0",
        "normalized_title": "高级机器学习工程师",
        "normalized_title_confidence": 0.98,
        "normalized_title_evidence_segment_ids": [title_segment_id],
        "field": "artificial_intelligence",
        "field_confidence": 0.96,
        "field_evidence_segment_ids": [first_body],
        "level": "senior",
        "level_confidence": 0.91,
        "level_evidence_segment_ids": [title_segment_id],
        "definition": {
            "text": "负责机器学习模型研发。",
            "confidence": 0.94,
            "evidence_segment_ids": [first_body],
        },
        "responsibilities": [
            {
                "text": "研发机器学习模型。",
                "confidence": 0.97,
                "evidence_segment_ids": [first_body],
            }
        ],
        "skills": [
            {
                "name": "Python",
                "category": "programming_language",
                "requirement_type": "required",
                "weight": 0.95,
                "confidence": 0.99,
                "evidence_segment_ids": [skill_body],
            }
        ],
        "application_scenarios": [],
        "overall_confidence": 0.93,
        "warnings": [],
    }


def extraction_result_for(
    cleaning_result: dict[str, object],
) -> JobExtractionResult:
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    return JobExtractionResult.model_validate(
        make_extraction_data(
            title_segment_id=segment_ids[0],
            body_segment_ids=segment_ids[1:],
        ),
        context={
            "evidence_segment_ids": set(segment_ids),
            "published_field_codes": {"artificial_intelligence"},
        },
    )


def test_extractor_returns_contract_valid_result_and_usage() -> None:
    cleaning_result = make_cleaning_result()
    expected = extraction_result_for(cleaning_result)
    extractor = JobPostingExtractor(
        TestModel(custom_output_args=expected.model_dump(mode="json")),
        make_settings(),
    )

    fields = (FieldCatalogEntry("artificial_intelligence", "人工智能", None),)
    outcome = asyncio.run(extractor.extract(cleaning_result, fields=fields))

    schema = Draft202012Validator(
        json.loads(
            (ROOT / "contracts/data/job-extraction.schema.json").read_text(
                encoding="utf-8"
            )
        )
    )
    assert not list(schema.iter_errors(outcome.result.model_dump(mode="json")))
    assert outcome.input_tokens > 0
    assert outcome.output_tokens > 0
    assert outcome.latency_ms >= 0
    assert outcome.raw_response["kind"] == "response"


def test_extractor_can_disable_provider_thinking() -> None:
    extractor = JobPostingExtractor(
        TestModel(),
        make_settings(llm_thinking_enabled=False),
    )

    assert extractor._agent.model_settings == {
        "temperature": 0.0,
        "extra_body": {"thinking": {"type": "disabled"}},
    }


def test_extractor_uses_dashscope_thinking_parameter() -> None:
    extractor = JobPostingExtractor(
        TestModel(),
        make_settings(
            llm_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            llm_thinking_enabled=False,
        ),
    )

    assert extractor._agent.model_settings == {
        "temperature": 0.0,
        "extra_body": {"enable_thinking": False},
    }


@pytest.mark.parametrize(
    ("model_name", "uses_json_object_mode"),
    [
        ("qwen3.5-plus", True),
        ("qwen-plus", False),
    ],
)
def test_qwen_extractor_uses_prompted_json_output(
    monkeypatch: pytest.MonkeyPatch,
    model_name: str,
    uses_json_object_mode: bool,
) -> None:
    cleaning_result = make_cleaning_result()
    expected = extraction_result_for(cleaning_result)
    request_payload: dict[str, object] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-qwen-test",
                "object": "chat.completion",
                "created": 1,
                "model": model_name,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": expected.model_dump_json(),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 80,
                    "total_tokens": 200,
                },
            },
        )

    async def run_scenario() -> JobExtractionOutcome:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handle_request))
        qwen_client = AsyncOpenAI(
            api_key="secret-key",
            base_url=("https://dashscope.aliyuncs.com/compatible-mode/v1"),
            http_client=http_client,
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=qwen_client),
        )
        settings = make_settings(
            llm_base_url=("https://dashscope.aliyuncs.com/compatible-mode/v1"),
            llm_model=model_name,
            llm_thinking_enabled=False,
        )
        model, client = create_llm_model(settings)
        try:
            extractor = JobPostingExtractor(model, settings)
            return await extractor.extract(
                cleaning_result,
                fields=(
                    FieldCatalogEntry(
                        "artificial_intelligence",
                        "人工智能",
                        None,
                    ),
                ),
            )
        finally:
            await client.close()

    outcome = asyncio.run(run_scenario())

    assert outcome.result == expected
    assert outcome.input_tokens == 120
    assert outcome.output_tokens == 80
    if uses_json_object_mode:
        assert request_payload["response_format"] == {"type": "json_object"}
    else:
        assert "response_format" not in request_payload
    assert request_payload["enable_thinking"] is False
    assert "tools" not in request_payload
    assert "tool_choice" not in request_payload
    messages = request_payload["messages"]
    assert isinstance(messages, list)
    assert any(
        "Always respond with a JSON object" in str(message.get("content", ""))
        for message in messages
        if isinstance(message, dict)
    )


@pytest.mark.parametrize(
    (
        "base_url",
        "model_name",
        "expected_request_values",
        "absent_request_keys",
    ),
    [
        (
            "https://api.moonshot.ai/v1",
            "kimi-k2.6",
            {
                "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled"},
            },
            ("temperature",),
        ),
        (
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.2",
            {
                "response_format": {"type": "json_object"},
                "thinking": {
                    "type": "disabled",
                    "clear_thinking": False,
                },
            },
            ("temperature",),
        ),
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning": {"effort": "none"},
            },
            (),
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning_effort": "none",
            },
            (),
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-32B",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "enable_thinking": False,
            },
            (),
        ),
        (
            "https://api.together.ai/v1",
            "moonshotai/Kimi-K2.6",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning": {"enabled": False},
            },
            (),
        ),
        (
            "https://api.fireworks.ai/inference/v1",
            "accounts/fireworks/models/qwen3-235b-a22b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled"},
            },
            (),
        ),
    ],
)
def test_additional_backends_complete_prompted_extraction(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
    model_name: str,
    expected_request_values: dict[str, object],
    absent_request_keys: tuple[str, ...],
) -> None:
    cleaning_result = make_cleaning_result()
    expected = extraction_result_for(cleaning_result)
    request_payload: dict[str, object] = {}
    request_urls: list[str] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_urls.append(str(request.url))
        request_payload.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-backend-test",
                "object": "chat.completion",
                "created": 1,
                "model": model_name,
                "provider": "test-provider",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": expected.model_dump_json(),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 80,
                    "total_tokens": 200,
                },
            },
        )

    async def run_scenario() -> JobExtractionOutcome:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handle_request))
        backend_client = AsyncOpenAI(
            api_key="secret-key",
            base_url=base_url,
            http_client=http_client,
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=backend_client),
        )
        settings = make_settings(
            llm_base_url=base_url,
            llm_model=model_name,
            llm_thinking_enabled=False,
        )
        model, client = create_llm_model(settings)
        try:
            extractor = JobPostingExtractor(model, settings)
            return await extractor.extract(
                cleaning_result,
                fields=(
                    FieldCatalogEntry(
                        "artificial_intelligence",
                        "人工智能",
                        None,
                    ),
                ),
            )
        finally:
            await client.close()

    outcome = asyncio.run(run_scenario())

    assert outcome.result == expected
    assert outcome.input_tokens == 120
    assert outcome.output_tokens == 80
    assert request_urls == [f"{base_url.rstrip('/')}/chat/completions"]
    for key, value in expected_request_values.items():
        assert request_payload[key] == value
    for key in absent_request_keys:
        assert key not in request_payload
    assert "tools" not in request_payload
    assert "tool_choice" not in request_payload
    messages = request_payload["messages"]
    assert isinstance(messages, list)
    assert any(
        "Always respond with a JSON object" in str(message.get("content", ""))
        for message in messages
        if isinstance(message, dict)
    )


def test_extractor_rejects_unknown_evidence_segment() -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    body_ids = [str(segment["segment_id"]) for segment in segments[1:]]
    invalid = make_extraction_data(
        title_segment_id="seg_missing",
        body_segment_ids=body_ids,
    )
    extractor = JobPostingExtractor(
        TestModel(custom_output_args=invalid),
        make_settings(),
    )

    with pytest.raises(JobExtractionError) as error:
        asyncio.run(
            extractor.extract(
                cleaning_result,
                fields=(
                    FieldCatalogEntry("artificial_intelligence", "人工智能", None),
                ),
            )
        )

    assert "LLM 岗位抽取失败" in str(error.value)


def test_extractor_accepts_runtime_published_field() -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    data["field"] = "cyber_security"
    extractor = JobPostingExtractor(
        TestModel(custom_output_args=data),
        make_settings(),
    )

    outcome = asyncio.run(
        extractor.extract(
            cleaning_result,
            fields=(FieldCatalogEntry("cyber_security", "网络安全", None),),
        )
    )

    assert outcome.result.field == "cyber_security"


def test_extractor_rejects_field_outside_runtime_catalog() -> None:
    cleaning_result = make_cleaning_result()
    expected = extraction_result_for(cleaning_result)
    extractor = JobPostingExtractor(
        TestModel(custom_output_args=expected.model_dump(mode="json")),
        make_settings(),
    )

    with pytest.raises(JobExtractionError, match="LLM 岗位抽取失败"):
        asyncio.run(
            extractor.extract(
                cleaning_result,
                fields=(FieldCatalogEntry("cyber_security", "网络安全", None),),
            )
        )

    with pytest.raises(ValueError, match="不在已发布领域目录"):
        JobExtractionResult.model_validate(
            expected.model_dump(mode="json"),
            context={
                "evidence_segment_ids": expected.evidence_segment_ids(),
                "published_field_codes": {"cyber_security"},
            },
        )


def test_extractor_rejects_empty_field_catalog_before_model_call() -> None:
    extractor = JobPostingExtractor(TestModel(), make_settings())

    with pytest.raises(JobExtractionError, match="没有可用于岗位抽取"):
        asyncio.run(extractor.extract(make_cleaning_result(), fields=()))


def test_extractor_enforces_total_run_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extractor = JobPostingExtractor(
        TestModel(),
        make_settings(
            llm_timeout_seconds=0.01,
            llm_max_retries=1,
        ),
    )

    async def run_forever(*args: object, **kwargs: object) -> None:
        del args, kwargs
        await asyncio.sleep(60)

    monkeypatch.setattr(extractor._agent, "run", run_forever)

    with pytest.raises(
        JobExtractionError,
        match=r"LLM 岗位抽取超时：完整调用超过 0\.02 秒",
    ):
        asyncio.run(
            extractor.extract(
                make_cleaning_result(),
                fields=(
                    FieldCatalogEntry(
                        "artificial_intelligence",
                        "人工智能",
                        None,
                    ),
                ),
            )
        )


def test_extraction_result_rejects_duplicate_normalized_skills() -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    skills = data["skills"]
    assert isinstance(skills, list)
    duplicate = dict(skills[0])
    duplicate["name"] = "Ｐｙｔｈｏｎ"
    duplicate["requirement_type"] = "preferred"
    skills.append(duplicate)

    with pytest.raises(ValueError, match="重复的规范化技能名称"):
        JobExtractionResult.model_validate(
            data,
            context={
                "evidence_segment_ids": set(segment_ids),
                "published_field_codes": {"artificial_intelligence"},
            },
        )


class FakeSession:
    def __init__(self) -> None:
        self.commit = AsyncMock()
        self.execute = AsyncMock()

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


class FakeSessionFactory:
    def __init__(self, session: FakeSession) -> None:
        self._session = session

    def __call__(self) -> FakeSession:
        return self._session


def make_worker_components(
    outcome: JobExtractionOutcome | Exception,
) -> tuple[
    ImportWorker,
    MagicMock,
    MagicMock,
    MagicMock,
    MagicMock,
    ImportWorkItem,
    FakeSession,
]:
    cleaning_result = make_cleaning_result()
    item = ImportWorkItem(
        item_id=1,
        raw_posting_id="raw_job_001",
        source_id="src_label_studio",
        external_id="ls-p7-task-27032",
        cleaned_posting_id="cleaned_job_001",
        cleaning_result=cleaning_result,
    )
    import_repository = MagicMock(spec=ImportTaskRepository)
    import_repository.claim_next_task = AsyncMock(return_value="task_import_001")
    import_repository.release_task_claim = AsyncMock(return_value=True)
    import_repository.list_processable_items = AsyncMock(return_value=[item])
    import_repository.mark_item_processing = AsyncMock()
    import_repository.record_item_outcome = AsyncMock()
    import_repository.record_processing_failure = AsyncMock(return_value=True)
    import_repository.refresh_task_progress = AsyncMock(return_value=True)
    extraction_repository = MagicMock(spec=ExtractionRepository)
    extraction_repository.lock_fingerprint = AsyncMock()
    extraction_repository.find_succeeded_by_fingerprint = AsyncMock(return_value=None)
    extraction_repository.attach_mock(AsyncMock(), "flush")
    job_skill_repository = MagicMock(spec=JobSkillRepository)
    job_skill_repository.create_extracted_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_001",
            job_id="job_001",
            version=1,
            job_name="高级机器学习工程师",
            definition="负责机器学习模型研发。",
            confidence=0.93,
            review_status="draft",
        )
    )
    job_skill_repository.ensure_skill = AsyncMock(
        return_value=Skill(
            skill_id="skill_python",
            name="Python",
            normalized_name="python",
            category="programming_language",
            status="draft",
        )
    )
    job_skill_repository.attach_mock(AsyncMock(), "flush")
    field_repository = MagicMock(spec=OccupationFieldRepository)
    field_repository.list_published = AsyncMock(
        return_value=(
            OccupationField(
                code="artificial_intelligence",
                display_name="人工智能",
                description=None,
                status="published",
            ),
        )
    )
    outbox_repository = MagicMock(spec=OutboxRepository)
    skill_resolution_notifier = MagicMock()
    extractor = MagicMock(spec=JobPostingExtractor)
    extractor.model_name = "example-model"
    extractor.prompt_version = "1.2.0"
    extractor.schema_version = "1.2.0"
    extractor.extractor_version = "llm-job-extractor/1.2.0"
    if isinstance(outcome, Exception):
        extractor.extract = AsyncMock(side_effect=outcome)
    else:
        extractor.extract = AsyncMock(return_value=outcome)

    session = FakeSession()
    worker = ImportWorker(
        FakeSessionFactory(session),  # type: ignore[arg-type]
        extractor,
        make_settings(),
        import_repository_factory=lambda _session: import_repository,
        extraction_repository_factory=lambda _session: extraction_repository,
        job_skill_repository_factory=lambda _session: job_skill_repository,
        occupation_field_repository_factory=lambda _session: field_repository,
        outbox_repository_factory=lambda _session: outbox_repository,
        skill_resolution_notifier=skill_resolution_notifier,
    )
    return (
        worker,
        import_repository,
        extraction_repository,
        job_skill_repository,
        extractor,
        item,
        session,
    )


def test_import_worker_persists_extraction_and_unique_evidences() -> None:
    cleaning_result = make_cleaning_result()
    result = extraction_result_for(cleaning_result)
    outcome = JobExtractionOutcome(
        result=result,
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        import_repository,
        extraction_repository,
        job_skill_repository,
        extractor,
        item,
        session,
    ) = make_worker_components(outcome)

    processed = asyncio.run(worker.run_once())

    assert processed is True
    field_repository = worker._occupation_field_repository_factory(session)
    field_repository.list_published.assert_awaited_once_with()
    extractor.extract.assert_awaited_once()
    assert extractor.extract.await_args.args == (item.cleaning_result,)
    fields = extractor.extract.await_args.kwargs["fields"]
    assert fields == (FieldCatalogEntry("artificial_intelligence", "人工智能", None),)
    run = extraction_repository.add_run.call_args.args[0]
    assert run.status == ExtractionStatus.SUCCEEDED.value
    assert run.parsed_result == result.model_dump(mode="json")
    assert extraction_repository.flush.await_count == 2
    assert [call[0] for call in extraction_repository.method_calls] == [
        "lock_fingerprint",
        "find_succeeded_by_fingerprint",
        "add_run",
        "flush",
        "add_evidences",
        "flush",
    ]
    evidences = extraction_repository.add_evidences.call_args.args[0]
    expected_segment_ids = result.evidence_segment_ids()
    assert {evidence.segment_id for evidence in evidences} == expected_segment_ids
    assert len(evidences) == len(expected_segment_ids)
    assert max(float(evidence.confidence) for evidence in evidences) == 0.99
    job_skill_repository.create_extracted_job_version.assert_awaited_once()
    job_args = job_skill_repository.create_extracted_job_version.await_args.kwargs
    identity_value = (
        f"{item.source_id}\x1f{item.external_id}".encode("utf-8")
    )
    assert job_args["job_id"] == (
        f"job_{sha256(identity_value).hexdigest()[:32]}"
    )
    job_skill_repository.ensure_skill.assert_awaited_once()
    skill_args = job_skill_repository.ensure_skill.await_args.kwargs
    assert skill_args["name"] == "Python"
    assert skill_args["normalized_name"] == "python"
    assert skill_args["category"] == "programming_language"
    relations = job_skill_repository.add_job_version_skills.call_args.args[0]
    assert len(relations) == 1
    assert isinstance(relations[0], JobVersionSkill)
    assert relations[0].skill_id == "skill_python"
    assert relations[0].requirement_type == "required"
    links = job_skill_repository.add_job_skill_evidences.call_args.args[0]
    assert len(links) == 1
    assert isinstance(links[0], JobSkillEvidence)
    skill_segment_id = result.skills[0].evidence_segment_ids[0]
    evidence_by_segment = {
        evidence.segment_id: evidence.evidence_id for evidence in evidences
    }
    assert links[0].evidence_id == evidence_by_segment[skill_segment_id]
    assert job_skill_repository.flush.await_count == 3
    import_repository.record_item_outcome.assert_awaited_once_with(
        item_id=item.item_id,
        raw_posting_id=item.raw_posting_id,
        succeeded=True,
    )
    assert import_repository.refresh_task_progress.await_count == 1
    assert session.commit.await_count == 3


@pytest.mark.parametrize("failure_site", ["items", "fields"])
def test_import_worker_releases_exact_claim_when_preflight_fails(
    failure_site: str,
) -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        session,
    ) = make_worker_components(JobExtractionError("unused"))
    field_repository = worker._occupation_field_repository_factory(session)
    if failure_site == "items":
        import_repository.list_processable_items.side_effect = RuntimeError(
            "cleaned data unavailable"
        )
    else:
        field_repository.list_published.side_effect = RuntimeError(
            "field catalog unavailable"
        )

    with pytest.raises(RuntimeError, match="unavailable"):
        asyncio.run(worker.run_once())

    claimed_at = import_repository.claim_next_task.await_args.kwargs["now"]
    import_repository.release_task_claim.assert_awaited_once()
    release_call = import_repository.release_task_claim.await_args
    assert release_call.args == ("task_import_001",)
    assert release_call.kwargs["claimed_at"] == claimed_at
    assert release_call.kwargs["now"] >= claimed_at
    assert session.commit.await_count == 2
    extractor.extract.assert_not_awaited()


def test_import_worker_completes_empty_task_without_loading_field_catalog() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        session,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    field_repository = worker._occupation_field_repository_factory(session)
    field_repository.list_published.side_effect = RuntimeError(
        "field catalog unavailable"
    )

    processed = asyncio.run(worker.run_once())

    assert processed is True
    field_repository.list_published.assert_not_awaited()
    import_repository.refresh_task_progress.assert_awaited_once_with("task_import_001")
    outbox_repository = worker._outbox_repository_factory(session)
    outbox_repository.enqueue_skill_resolution_requested.assert_called_once_with(
        "task_import_001"
    )
    worker._skill_resolution_notifier.assert_called_once_with()
    import_repository.release_task_claim.assert_not_awaited()
    extractor.extract.assert_not_awaited()
    assert session.commit.await_count == 2


def test_import_worker_does_not_enqueue_resolution_for_nonterminal_refresh() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        session,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    import_repository.refresh_task_progress.return_value = False

    processed = asyncio.run(worker.run_once())

    assert processed is True
    outbox_repository = worker._outbox_repository_factory(session)
    outbox_repository.enqueue_skill_resolution_requested.assert_not_called()
    worker._skill_resolution_notifier.assert_not_called()


def test_import_worker_notifies_only_after_terminal_event_commit() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        session,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    session.commit.side_effect = [None, RuntimeError("commit failed")]

    with pytest.raises(RuntimeError, match="commit failed"):
        asyncio.run(worker.run_once())

    outbox_repository = worker._outbox_repository_factory(session)
    outbox_repository.enqueue_skill_resolution_requested.assert_called_once_with(
        "task_import_001"
    )
    worker._skill_resolution_notifier.assert_not_called()


def test_import_worker_processes_items_with_bounded_parallelism(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcome = JobExtractionError("unused")
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        _session,
    ) = make_worker_components(outcome)
    worker._concurrency = 2
    work_items = [
        ImportWorkItem(
            item_id=index,
            raw_posting_id=f"raw_job_{index:03d}",
            source_id="src_label_studio",
            external_id=f"ls-p7-task-{index}",
            cleaned_posting_id=f"cleaned_job_{index:03d}",
            cleaning_result=item.cleaning_result,
        )
        for index in range(1, 4)
    ]
    import_repository.list_processable_items.return_value = work_items

    async def run_scenario() -> tuple[int, list[int], AsyncMock]:
        active_count = 0
        max_active_count = 0
        started_item_ids: list[int] = []
        first_wave_started = asyncio.Event()
        release = asyncio.Event()

        async def process_item(
            *,
            task_id: str,
            item: ImportWorkItem,
            fields: tuple[FieldCatalogEntry, ...],
        ) -> None:
            nonlocal active_count, max_active_count
            assert task_id == "task_import_001"
            assert fields[0].code == "artificial_intelligence"
            active_count += 1
            max_active_count = max(max_active_count, active_count)
            started_item_ids.append(item.item_id)
            if active_count == 2:
                first_wave_started.set()
            try:
                await release.wait()
            finally:
                active_count -= 1

        process_mock = AsyncMock(side_effect=process_item)
        monkeypatch.setattr(worker, "_process_item", process_mock)
        run_task = asyncio.create_task(worker.run_once())

        await asyncio.wait_for(first_wave_started.wait(), timeout=1)
        assert active_count == 2
        assert len(started_item_ids) == 2
        assert not run_task.done()

        release.set()
        assert await run_task is True
        return max_active_count, started_item_ids, process_mock

    max_active_count, started_item_ids, process_mock = asyncio.run(run_scenario())

    assert max_active_count == 2
    assert started_item_ids == [1, 2, 3]
    assert process_mock.await_count == 3


def test_import_worker_collapses_skills_resolved_to_same_dictionary_entry() -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    skills = data["skills"]
    assert isinstance(skills, list)
    alias = dict(skills[0])
    alias["name"] = "CPython"
    alias["requirement_type"] = "preferred"
    alias["weight"] = 1.0
    alias["confidence"] = 0.8
    skills.append(alias)
    result = JobExtractionResult.model_validate(
        data,
        context={
            "evidence_segment_ids": set(segment_ids),
            "published_field_codes": {"artificial_intelligence"},
        },
    )
    outcome = JobExtractionOutcome(
        result=result,
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        _import_repository,
        _extraction_repository,
        job_skill_repository,
        _extractor,
        _item,
        _session,
    ) = make_worker_components(outcome)

    processed = asyncio.run(worker.run_once())

    assert processed is True
    assert job_skill_repository.ensure_skill.await_count == 2
    relations = job_skill_repository.add_job_version_skills.call_args.args[0]
    assert len(relations) == 1
    assert relations[0].requirement_type == "required"
    assert float(relations[0].weight) == 1.0
    assert float(relations[0].confidence) == 0.99
    links = job_skill_repository.add_job_skill_evidences.call_args.args[0]
    assert len(links) == 1


def test_import_worker_records_per_item_extraction_failure() -> None:
    error = JobExtractionError("LLM 岗位抽取失败：temporary error")
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session,
    ) = make_worker_components(error)

    processed = asyncio.run(worker.run_once())

    assert processed is True
    run = extraction_repository.add_run.call_args.args[0]
    assert run.status == ExtractionStatus.FAILED.value
    assert run.error_message == str(error)
    extraction_repository.flush.assert_not_awaited()
    extraction_repository.add_evidences.assert_not_called()
    assert [call[0] for call in extraction_repository.method_calls] == [
        "lock_fingerprint",
        "find_succeeded_by_fingerprint",
        "add_run",
    ]
    import_repository.record_item_outcome.assert_awaited_once_with(
        item_id=item.item_id,
        raw_posting_id=item.raw_posting_id,
        succeeded=False,
        error_code="LLM_EXTRACTION_FAILED",
        error_message=str(error),
    )
    assert session.commit.await_count == 3


def test_import_worker_recovers_when_success_persistence_fails() -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session,
    ) = make_worker_components(outcome)
    extraction_repository.flush.side_effect = RuntimeError("database write failed")

    processed = asyncio.run(worker.run_once())

    assert processed is True
    import_repository.record_item_outcome.assert_not_awaited()
    import_repository.record_processing_failure.assert_awaited_once()
    recovery = import_repository.record_processing_failure.await_args.kwargs
    assert recovery["item_id"] == item.item_id
    assert recovery["raw_posting_id"] == item.raw_posting_id
    assert recovery["error_code"] == "EXTRACTION_PROCESSING_FAILED"
    assert "RuntimeError: database write failed" in recovery["error_message"]
    import_repository.refresh_task_progress.assert_awaited_once()
    assert session.commit.await_count == 3


def test_import_worker_recovers_when_job_skill_persistence_fails() -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        import_repository,
        _extraction_repository,
        job_skill_repository,
        _extractor,
        item,
        session,
    ) = make_worker_components(outcome)
    job_skill_repository.flush.side_effect = RuntimeError(
        "job skill evidence write failed"
    )

    processed = asyncio.run(worker.run_once())

    assert processed is True
    import_repository.record_item_outcome.assert_not_awaited()
    import_repository.record_processing_failure.assert_awaited_once()
    recovery = import_repository.record_processing_failure.await_args.kwargs
    assert recovery["item_id"] == item.item_id
    assert "job skill evidence write failed" in recovery["error_message"]
    assert session.commit.await_count == 3


def test_import_worker_recovers_when_evidence_build_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session,
    ) = make_worker_components(outcome)
    monkeypatch.setattr(
        "artifex.ingestion.import_worker._build_evidences",
        MagicMock(side_effect=ValueError("unknown evidence segment")),
    )

    processed = asyncio.run(worker.run_once())

    assert processed is True
    extraction_repository.add_run.assert_not_called()
    import_repository.record_processing_failure.assert_awaited_once()
    recovery = import_repository.record_processing_failure.await_args.kwargs
    assert recovery["item_id"] == item.item_id
    assert recovery["error_code"] == "EXTRACTION_PROCESSING_FAILED"
    assert "ValueError: unknown evidence segment" in recovery["error_message"]
    import_repository.refresh_task_progress.assert_awaited_once()
    assert session.commit.await_count == 3


def test_import_worker_recovers_when_failure_persistence_fails() -> None:
    extraction_error = JobExtractionError("LLM 岗位抽取失败：temporary error")
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session,
    ) = make_worker_components(extraction_error)
    extraction_repository.add_run.side_effect = RuntimeError("database write failed")

    processed = asyncio.run(worker.run_once())

    assert processed is True
    import_repository.record_item_outcome.assert_not_awaited()
    import_repository.record_processing_failure.assert_awaited_once()
    recovery = import_repository.record_processing_failure.await_args.kwargs
    assert recovery["item_id"] == item.item_id
    assert recovery["raw_posting_id"] == item.raw_posting_id
    assert recovery["error_code"] == "EXTRACTION_PROCESSING_FAILED"
    assert "RuntimeError: database write failed" in recovery["error_message"]
    import_repository.refresh_task_progress.assert_awaited_once()
    assert session.commit.await_count == 3


def test_import_worker_propagates_when_terminal_recovery_fails() -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        _session,
    ) = make_worker_components(outcome)
    extraction_repository.flush.side_effect = RuntimeError("primary write failed")
    import_repository.record_processing_failure.side_effect = RuntimeError(
        "recovery write failed"
    )

    with pytest.raises(RuntimeError, match="recovery write failed"):
        asyncio.run(worker.run_once())

    import_repository.record_processing_failure.assert_awaited_once()
    import_repository.refresh_task_progress.assert_not_awaited()


@pytest.mark.parametrize("active_status", ["accepted", "processing"])
def test_repository_records_failure_for_active_item(active_status: str) -> None:
    session = MagicMock()
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status=active_status,
    )
    raw_posting = RawJobPosting(
        raw_posting_id="raw_job_001",
        source_id="src_test_001",
        external_id="job_001",
        title="测试岗位",
        raw_text="测试岗位描述",
        content_hash="a" * 64,
        processing_status=TaskStatus.RUNNING.value,
    )
    session.get = AsyncMock(side_effect=[item, raw_posting])

    changed = asyncio.run(
        ImportTaskRepository(session).record_processing_failure(
            item_id=item.item_id,
            raw_posting_id=raw_posting.raw_posting_id,
            error_code="EXTRACTION_PROCESSING_FAILED",
            error_message="岗位抽取处理异常",
        )
    )

    assert changed is True
    assert item.status == "failed"
    assert item.error_code == "EXTRACTION_PROCESSING_FAILED"
    assert item.error_message == "岗位抽取处理异常"
    assert raw_posting.processing_status == TaskStatus.FAILED.value


def test_repository_preserves_existing_terminal_item_during_recovery() -> None:
    session = MagicMock()
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status="succeeded",
    )
    raw_posting = RawJobPosting(
        raw_posting_id="raw_job_001",
        source_id="src_test_001",
        external_id="job_001",
        title="测试岗位",
        raw_text="测试岗位描述",
        content_hash="a" * 64,
        processing_status=TaskStatus.SUCCEEDED.value,
    )
    session.get = AsyncMock(side_effect=[item, raw_posting])

    changed = asyncio.run(
        ImportTaskRepository(session).record_processing_failure(
            item_id=item.item_id,
            raw_posting_id=raw_posting.raw_posting_id,
            error_code="EXTRACTION_PROCESSING_FAILED",
            error_message="岗位抽取处理异常",
        )
    )

    assert changed is False
    assert item.status == "succeeded"
    assert item.error_code is None
    assert item.error_message is None
    assert raw_posting.processing_status == TaskStatus.SUCCEEDED.value


def make_import_task(**overrides: object) -> ImportTask:
    now = datetime.now(UTC)
    values = {
        "task_id": "task_import_001",
        "source_id": "src_test_001",
        "status": TaskStatus.RUNNING.value,
        "accepted_count": 2,
        "rejected_count": 0,
        "processed_count": 0,
        "failed_count": 0,
        "progress": Decimal("0"),
        "message": "正在执行 LLM 岗位结构化抽取",
        "started_at": now,
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return ImportTask(**values)


def test_repository_claims_pending_task_with_skip_locked() -> None:
    session = MagicMock()
    task = make_import_task(
        status=TaskStatus.PENDING.value,
        started_at=None,
    )
    session.scalar = AsyncMock(return_value=task)
    locked_items = MagicMock()
    locked_items.all.return_value = []
    session.scalars = AsyncMock(return_value=locked_items)
    now = datetime.now(UTC)

    task_id = asyncio.run(
        ImportTaskRepository(session).claim_next_task(
            stale_before=now,
            now=now,
        )
    )

    assert task_id == task.task_id
    assert task.status == TaskStatus.RUNNING.value
    assert task.started_at == now
    assert task.updated_at == now
    query = session.scalar.await_args.args[0]
    assert query._for_update_arg.skip_locked is True
    query_text = str(query)
    assert "EXISTS" in query_text
    assert "import_task_items.updated_at <" in query_text
    assert "processing" in query.compile().params.values()

    requeue_query = session.scalars.await_args.args[0]
    assert requeue_query._for_update_arg is not None
    assert task.task_id in requeue_query.compile().params.values()


def test_repository_releases_only_matching_running_claim() -> None:
    claimed_at = datetime(2026, 7, 20, 10, tzinfo=UTC)
    released_at = datetime(2026, 7, 20, 10, 0, 1, tzinfo=UTC)
    session = MagicMock()
    task = make_import_task(updated_at=claimed_at)
    session.scalar = AsyncMock(return_value=task)

    released = asyncio.run(
        ImportTaskRepository(session).release_task_claim(
            task.task_id,
            claimed_at=claimed_at,
            now=released_at,
        )
    )

    assert released is True
    assert task.status == TaskStatus.PENDING.value
    assert task.message == "Worker 前置检查失败，已释放任务等待重试"
    assert task.finished_at is None
    assert task.updated_at == released_at
    query = session.scalar.await_args.args[0]
    assert query._for_update_arg is not None
    params = query.compile().params.values()
    assert task.task_id in params
    assert TaskStatus.RUNNING.value in params
    assert claimed_at in params


def test_repository_does_not_release_claim_after_ownership_changes() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    claimed_at = datetime(2026, 7, 20, 10, tzinfo=UTC)

    released = asyncio.run(
        ImportTaskRepository(session).release_task_claim(
            "task_import_001",
            claimed_at=claimed_at,
            now=claimed_at,
        )
    )

    assert released is False


def test_repository_requeues_stale_processing_items() -> None:
    session = MagicMock()
    old_updated_at = datetime(2026, 7, 19, tzinfo=UTC)
    now = datetime(2026, 7, 19, 1, tzinfo=UTC)
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status="processing",
        error_code="OLD_ERROR",
        error_message="旧错误",
        updated_at=old_updated_at,
    )
    locked_items = MagicMock()
    locked_items.all.return_value = [item]
    session.scalars = AsyncMock(return_value=locked_items)

    count = asyncio.run(
        ImportTaskRepository(session).requeue_stale_processing_items(
            item.task_id,
            stale_before=now,
            now=now,
        )
    )

    assert count == 1
    assert item.status == "accepted"
    assert item.error_code is None
    assert item.error_message is None
    assert item.updated_at == now
    query = session.scalars.await_args.args[0]
    assert query._for_update_arg is not None
    params = query.compile().params.values()
    assert item.task_id in params
    assert "processing" in params
    assert now in params


def test_repository_lists_only_accepted_items_for_processing() -> None:
    session = MagicMock()
    rows = MagicMock()
    row = MagicMock(
        item_id=1,
        raw_posting_id="raw_job_001",
        source_id="src_label_studio",
        external_id="ls-p7-task-27032",
        cleaned_posting_id="cleaned_job_001",
        content_hash="a" * 64,
        cleaning_result={"schema_version": "1.0.0"},
    )
    rows.all.return_value = [row]
    session.execute = AsyncMock(return_value=rows)

    work_items = asyncio.run(
        ImportTaskRepository(session).list_processable_items("task_import_001")
    )

    assert work_items == [
        ImportWorkItem(
            item_id=1,
            raw_posting_id="raw_job_001",
            source_id="src_label_studio",
            external_id="ls-p7-task-27032",
            cleaned_posting_id="cleaned_job_001",
            content_hash="a" * 64,
            cleaning_result={"schema_version": "1.0.0"},
        )
    ]
    query = session.execute.await_args.args[0]
    params = query.compile().params.values()
    assert "accepted" in params
    assert "processing" not in params


def test_import_task_item_has_recovery_lookup_index() -> None:
    index_names = {index.name for index in ImportTaskItem.__table__.indexes}

    assert "ix_import_task_items_task_status_updated_at" in index_names


def test_repository_completes_partially_successful_task() -> None:
    session = MagicMock()
    task = make_import_task()
    session.scalar = AsyncMock(side_effect=[task, 2, 1])
    now = datetime.now(UTC)

    became_terminal = asyncio.run(
        ImportTaskRepository(session).refresh_task_progress(
            task.task_id,
            now=now,
        )
    )

    assert became_terminal is True
    assert task.status == TaskStatus.SUCCEEDED.value
    assert task.progress == Decimal("1")
    assert task.processed_count == 2
    assert task.failed_count == 1
    assert task.finished_at == now
    assert task.message == "岗位数据导入完成，1 条抽取失败"
    task_query = session.scalar.await_args_list[0].args[0]
    assert task_query._for_update_arg is not None


def test_repository_filters_resolution_requests_to_terminal_tasks() -> None:
    session = MagicMock()
    rows = MagicMock()
    rows.all.return_value = ["task_succeeded", "task_failed"]
    session.scalars = AsyncMock(return_value=rows)

    task_ids = asyncio.run(
        ImportTaskRepository(session).terminal_task_ids(
            ["task_running", "task_succeeded", "task_failed"]
        )
    )

    assert task_ids == {"task_succeeded", "task_failed"}
    statement = session.scalars.await_args.args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "import_tasks.status IN" in compiled
    assert all(
        f"'{status}'" in compiled for status in ("succeeded", "failed", "cancelled")
    )


def test_repository_reports_no_transition_while_task_is_running() -> None:
    session = MagicMock()
    task = make_import_task(accepted_count=3)
    session.scalar = AsyncMock(side_effect=[task, 1, 0])

    became_terminal = asyncio.run(
        ImportTaskRepository(session).refresh_task_progress(task.task_id)
    )

    assert became_terminal is False
    assert task.status == TaskStatus.RUNNING.value
    assert task.progress == Decimal(1) / Decimal(3)
    assert task.finished_at is None


def test_repository_marks_task_failed_when_every_extraction_fails() -> None:
    session = MagicMock()
    task = make_import_task()
    session.scalar = AsyncMock(side_effect=[task, 2, 2])

    became_terminal = asyncio.run(
        ImportTaskRepository(session).refresh_task_progress(task.task_id)
    )

    assert became_terminal is True
    assert task.status == TaskStatus.FAILED.value
    assert task.progress == Decimal("1")
    assert task.message == "岗位数据 LLM 抽取全部失败"


@pytest.mark.parametrize(
    "status",
    [
        TaskStatus.SUCCEEDED.value,
        TaskStatus.FAILED.value,
        TaskStatus.CANCELLED.value,
    ],
)
def test_repository_does_not_retrigger_or_rewrite_terminal_task(
    status: str,
) -> None:
    session = MagicMock()
    finished_at = datetime(2026, 8, 1, tzinfo=UTC)
    task = make_import_task(status=status, finished_at=finished_at)
    session.scalar = AsyncMock(return_value=task)

    became_terminal = asyncio.run(
        ImportTaskRepository(session).refresh_task_progress(
            task.task_id,
            now=datetime(2026, 8, 2, tzinfo=UTC),
        )
    )

    assert became_terminal is False
    assert task.status == status
    assert task.finished_at == finished_at
    assert session.scalar.await_count == 1

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
from jsonschema import Draft202012Validator
from openai import AsyncOpenAI
import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.extraction import (
    EXTRACTOR_VERSION,
    NORMALIZER_VERSION,
    JobExtractionError,
    JobExtractionOutcome,
    JobExtractionResult,
    JobPostingExtractor,
    build_extraction_fingerprint,
    canonicalize_extracted_skill_name,
)
from artifex.extraction.limits import (
    MAX_EXTRACTION_EVIDENCE_REFERENCES,
    MAX_EXTRACTION_SKILLS,
)
from artifex.evaluation import JobQualityEvaluationError, JobQualityEvaluator
from artifex.ingestion.import_worker import ImportWorker
from artifex.llm import create_llm_runtime
from artifex.models.extraction import ExtractionRun, ExtractionStatus
from artifex.models.data_source import DataSource
from artifex.models.enums import RequirementType
from artifex.models.job import JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.occupation_field import OccupationField
from artifex.ontology import FieldCatalogEntry
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportReviewStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
    RawJobPosting,
    TaskStatus,
)
from artifex.models.skill import Skill
from artifex.ontology.job_service import JobService
from artifex.storage.postgres.extractions import (
    ExtractionRepository,
    GraphProjectionStateClaim,
)
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import (
    ClaimedImportWorkItem,
    ImportTaskClaim,
    ImportTaskRepository,
    ImportWorkItem,
)
from artifex.storage.postgres.job_skills import JobSkillRepository, SkillProposal
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_comprehensive_quality import (
    JobComprehensiveQualityRepository,
    LexicalCandidateRecall,
    LexicalIndexSnapshot,
)
from artifex.storage.postgres.job_status import JobStatusRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.qdrant import JobContentEmbeddingError
from tests.fakes import FakeStructuredLLMRuntime


ROOT = Path(__file__).resolve().parents[3]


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
        "thinking_enabled": None,
        "reasoning_effort": None,
    }
    values.update(overrides)
    return LLMProfileSettings(**values)


def make_cleaning_result() -> dict[str, object]:
    return (
        JobPostingCleaner()
        .clean(
            title="高级机器学习工程师",
            raw_text="负责机器学习模型研发。\n要求熟练使用 Python。",
        )
        .to_dict()
    )


def make_content_quality_assessment() -> dict[str, object]:
    return {
        "content": {
            "b1_core_content_completeness": 75,
            "b2_responsibility_specificity": 80,
            "b3_requirement_specificity": 80,
            "b4_internal_consistency": 100,
            "b5_information_density": 100,
            "b6_extractability": 100,
            "b7_evidence_friendliness": 80,
        },
        "findings": [],
    }


def make_extraction_quality_assessment(
    result: JobExtractionResult,
) -> dict[str, object]:
    responsibility_claims = tuple(
        f"responsibility:{index:03d}" for index in range(len(result.responsibilities))
    )
    skill_claims = tuple(f"skill:{index:03d}" for index in range(len(result.skills)))
    scenario_claims = tuple(
        f"scenario:{index:03d}" for index in range(len(result.application_scenarios))
    )
    normalization_claims = {
        "normalized_title",
        "field",
        "level",
        *skill_claims,
    }
    claim_ids = (
        "normalized_title",
        "field",
        "level",
        "definition",
        *responsibility_claims,
        *skill_claims,
        *scenario_claims,
    )
    return {
        "semantic_support": {claim_id: "supported" for claim_id in claim_ids},
        "relation_strength": {claim_id: "correct" for claim_id in skill_claims},
        "entity_normalization": {
            claim_id: "correct" for claim_id in normalization_claims
        },
    }


def make_extraction_data(
    *,
    title_segment_id: str,
    body_segment_ids: list[str],
) -> dict[str, object]:
    first_body = body_segment_ids[0]
    skill_body = body_segment_ids[-1]
    return {
        "schema_version": "1.3.0",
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
                "category": "software_development",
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


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        (
            "skills",
            [
                {
                    "name": f"Skill {index}",
                    "category": "software_development",
                    "requirement_type": "required",
                    "weight": 0.8,
                    "confidence": 0.8,
                    "evidence_segment_ids": ["seg_body"],
                }
                for index in range(MAX_EXTRACTION_SKILLS + 1)
            ],
        ),
        (
            "definition",
            {
                "text": "负责平台建设",
                "confidence": 0.9,
                "evidence_segment_ids": [
                    f"seg_{index}"
                    for index in range(MAX_EXTRACTION_EVIDENCE_REFERENCES + 1)
                ],
            },
        ),
    ],
)
def test_job_extraction_contract_rejects_oversized_model_outputs(
    field_name: str,
    value: object,
) -> None:
    candidate = make_extraction_data(
        title_segment_id="seg_title",
        body_segment_ids=["seg_body"],
    )
    candidate[field_name] = value

    with pytest.raises(ValueError, match="too_long"):
        JobExtractionResult.model_validate(candidate)


def test_extractor_returns_contract_valid_result_and_usage() -> None:
    cleaning_result = make_cleaning_result()
    expected = extraction_result_for(cleaning_result)
    runtime = FakeStructuredLLMRuntime(expected.model_dump(mode="json"))
    extractor = JobPostingExtractor(
        runtime,
        make_llm_profile(),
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
    assert runtime.calls[0]["output_type"] is JobExtractionResult
    assert runtime.calls[0]["retries"] == 0
    assert "唯一技能表" in runtime.calls[0]["regeneration_instructions"]
    assert runtime.calls[0]["validation_context"] == {
        "evidence_segment_ids": frozenset(expected.evidence_segment_ids()),
        "published_field_codes": frozenset({"artificial_intelligence"}),
    }


def test_extractor_version_invalidates_existing_fingerprint() -> None:
    inputs = {
        "content_hash": "a" * 64,
        "model_name": "test-model",
        "runtime_provider": "test",
        "endpoint_hostname": "test.local",
        "output_strategy": "prompted_json",
        "runtime_version": "test-runtime/1.0",
        "graph_version": "test-graph/1.0",
        "prompt_version": "1.0.0",
        "schema_version": "1.3.0",
        "normalizer_version": "extraction-normalizer/1.2",
    }

    assert EXTRACTOR_VERSION == "llm-job-extractor/1.6.0"
    assert build_extraction_fingerprint(
        **inputs,
        extractor_version=EXTRACTOR_VERSION,
    ) != build_extraction_fingerprint(
        **inputs,
        extractor_version="llm-job-extractor/1.3.1",
    )


def test_runtime_identity_invalidates_existing_fingerprint() -> None:
    inputs = {
        "content_hash": "a" * 64,
        "model_name": "test-model",
        "runtime_provider": "openai",
        "endpoint_hostname": "api.openai.com",
        "route_config_version": "job-extraction-openai-v1",
        "output_strategy": "prompted_json",
        "runtime_version": "test-runtime/1.0",
        "graph_version": "test-graph/1.0",
        "prompt_version": "1.0.0",
        "schema_version": "1.3.0",
        "normalizer_version": "extraction-normalizer/1.2",
        "extractor_version": EXTRACTOR_VERSION,
    }
    baseline = build_extraction_fingerprint(**inputs)

    for field, changed_value in {
        "runtime_provider": "alibaba",
        "endpoint_hostname": "dashscope.aliyuncs.com",
        "route_config_version": "job-extraction-openai-v2",
        "output_strategy": "json_object",
        "runtime_version": "test-runtime/2.0",
        "graph_version": "test-graph/2.0",
        "normalizer_version": "extraction-normalizer/2.0",
    }.items():
        changed = {**inputs, field: changed_value}
        assert build_extraction_fingerprint(**changed) != baseline


def test_extractor_can_disable_provider_thinking() -> None:
    extractor = JobPostingExtractor(
        FakeStructuredLLMRuntime(),
        make_llm_profile(thinking_enabled=False),
    )

    assert extractor._model_settings == {
        "temperature": 0.0,
        "max_tokens": 4096,
        "extra_body": {"thinking": {"type": "disabled"}},
    }


def test_extractor_uses_dashscope_thinking_parameter() -> None:
    extractor = JobPostingExtractor(
        FakeStructuredLLMRuntime(),
        make_llm_profile(
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            thinking_enabled=False,
        ),
    )

    assert extractor._model_settings == {
        "temperature": 0.0,
        "max_tokens": 4096,
        "extra_body": {"enable_thinking": False},
    }


def test_extractor_preserves_lower_profile_output_limit() -> None:
    extractor = JobPostingExtractor(
        FakeStructuredLLMRuntime(),
        make_llm_profile(
            request_max_output_tokens=2048,
            max_output_tokens=16384,
        ),
    )

    assert extractor._model_settings["max_tokens"] == 2048


@pytest.mark.parametrize(
    ("base_url", "model_name", "uses_json_object_mode"),
    [
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen3.5-plus",
            True,
        ),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
            False,
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3.5-35B-A3B",
            True,
        ),
    ],
)
def test_qwen_extractor_uses_prompted_json_output(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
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
            base_url=base_url,
            http_client=http_client,
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=qwen_client),
        )
        profile = make_llm_profile(
            base_url=base_url,
            model=model_name,
            thinking_enabled=False,
        )
        runtime = create_llm_runtime(profile)
        try:
            extractor = JobPostingExtractor(runtime, profile)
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
            await runtime.close()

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
    if base_url.startswith("https://api.siliconflow.cn"):
        assert messages[0]["role"] == "system"
        assert sum(message.get("role") == "system" for message in messages) == 1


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
        profile = make_llm_profile(
            base_url=base_url,
            model=model_name,
            thinking_enabled=False,
        )
        runtime = create_llm_runtime(profile)
        try:
            extractor = JobPostingExtractor(runtime, profile)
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
            await runtime.close()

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
        FakeStructuredLLMRuntime(invalid),
        make_llm_profile(),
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
        FakeStructuredLLMRuntime(data),
        make_llm_profile(),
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
        FakeStructuredLLMRuntime(expected.model_dump(mode="json")),
        make_llm_profile(),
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
    runtime = FakeStructuredLLMRuntime()
    extractor = JobPostingExtractor(runtime, make_llm_profile())

    with pytest.raises(JobExtractionError, match="没有可用于岗位抽取"):
        asyncio.run(extractor.extract(make_cleaning_result(), fields=()))
    assert runtime.calls == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("上进心强", "进取心"),
        ("有上进心", "进取心"),
        ("有进取心", "进取心"),
        ("进取心很强", "进取心"),
        ("学习能力强", "学习能力"),
        ("具备较强的学习能力", "学习能力"),
        ("较强学习能力", "学习能力"),
        ("执行力突出", "执行力"),
        ("强化学习", "强化学习"),
        ("Python数据分析", "Python数据分析"),
        ("增强", "增强"),
        ("能力强", "能力强"),
        ("有氧能力", "有氧能力"),
        ("Python编程", "Python"),
        ("C/C++编程", "C/C++"),
        ("PMP认证", "PMP"),
        ("5Why分析", "5Why"),
        ("机械工程专业知识", "机械工程"),
        ("人工智能知识", "人工智能"),
        ("Machine Learning知识", "Machine Learning"),
        ("面向对象编程", "面向对象编程"),
        ("行业知识", "行业知识"),
    ],
)
def test_canonicalize_extracted_skill_name(
    name: str,
    expected: str,
) -> None:
    assert canonicalize_extracted_skill_name(name) == expected


def test_extractor_canonicalizes_and_merges_initial_skill_mentions() -> None:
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
    template = dict(skills[0])
    skills[:] = [
        {
            **template,
            "name": "学习能力强",
            "category": "interpersonal",
            "requirement_type": "required",
            "weight": 0.8,
            "confidence": 0.9,
            "evidence_segment_ids": [segment_ids[1]],
        },
        {
            **template,
            "name": "学习能力",
            "category": "interpersonal",
            "requirement_type": "preferred",
            "weight": 0.95,
            "confidence": 0.8,
            "evidence_segment_ids": [segment_ids[-1]],
        },
        {
            **template,
            "name": "上进心强",
            "category": "interpersonal",
            "evidence_segment_ids": [segment_ids[-1]],
        },
        {
            **template,
            "name": "进取心",
            "category": "interpersonal",
            "requirement_type": "preferred",
            "weight": 0.7,
            "confidence": 0.8,
            "evidence_segment_ids": [segment_ids[1]],
        },
        {
            **template,
            "name": "强化学习",
            "category": "data_ai",
            "evidence_segment_ids": [segment_ids[1]],
        },
    ]
    extractor = JobPostingExtractor(
        FakeStructuredLLMRuntime(data),
        make_llm_profile(),
    )

    outcome = asyncio.run(
        extractor.extract(
            cleaning_result,
            fields=(FieldCatalogEntry("artificial_intelligence", "人工智能", None),),
        )
    )

    assert [skill.name for skill in outcome.result.skills] == [
        "学习能力",
        "进取心",
        "强化学习",
    ]
    learning = outcome.result.skills[0]
    assert learning.requirement_type == "required"
    assert learning.weight == 0.95
    assert learning.confidence == 0.9
    assert learning.evidence_segment_ids == [segment_ids[1], segment_ids[-1]]
    initiative = outcome.result.skills[1]
    assert initiative.requirement_type == "required"
    assert initiative.weight == 0.95
    assert initiative.confidence == 0.99
    assert initiative.evidence_segment_ids == [segment_ids[-1], segment_ids[1]]


def test_extractor_repairs_conflicting_canonical_skills_with_real_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    invalid_data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    skills = invalid_data["skills"]
    assert isinstance(skills, list)
    template = dict(skills[0])
    skills[:] = [
        {
            **template,
            "name": "学习能力强",
            "category": "interpersonal",
            "evidence_segment_ids": [segment_ids[1]],
        },
        {
            **template,
            "name": "学习能力",
            "category": "data_ai",
            "evidence_segment_ids": [segment_ids[-1]],
        },
    ]
    valid_data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    responses = iter((invalid_data, valid_data))
    request_payloads: list[dict[str, object]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-extraction-repair",
                "object": "chat.completion",
                "created": 1,
                "model": "example-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(next(responses), ensure_ascii=False),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 4,
                    "total_tokens": 16,
                },
            },
        )

    async def run_scenario() -> JobExtractionOutcome:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        profile = make_llm_profile(max_retries=1, seed=42)
        runtime = create_llm_runtime(profile)
        try:
            return await JobPostingExtractor(runtime, profile).extract(
                cleaning_result,
                fields=(
                    FieldCatalogEntry("artificial_intelligence", "人工智能", None),
                ),
            )
        finally:
            await runtime.close()

    outcome = asyncio.run(run_scenario())

    assert outcome.result.normalized_title == valid_data["normalized_title"]
    assert len(request_payloads) == 2
    assert [payload["temperature"] for payload in request_payloads] == [0.0, 0.0]
    assert [payload["seed"] for payload in request_payloads] == [42, 42]
    regeneration_messages = request_payloads[1]["messages"]
    assert isinstance(regeneration_messages, list)
    assert [message["role"] for message in regeneration_messages] == [
        "system",
        "user",
        "user",
    ]
    assert all(message["role"] != "assistant" for message in regeneration_messages)
    regeneration_prompt = regeneration_messages[-1]["content"]
    assert "Discard the previous response completely" in regeneration_prompt
    assert "同名技能 category" in regeneration_prompt
    assert outcome.raw_response["retry"]["mode"] == "regenerate"
    assert outcome.raw_response["retry"]["strategy"] == (
        "fresh_context_same_decoding_settings"
    )


@pytest.mark.parametrize(
    "duplicate_kind",
    [
        "skill",
        "evidence",
    ],
)
def test_extractor_repairs_safe_duplicate_contract_values_without_retry(
    monkeypatch: pytest.MonkeyPatch,
    duplicate_kind: str,
) -> None:
    cleaning_result = make_cleaning_result()
    segments = cleaning_result["segments"]
    assert isinstance(segments, list)
    segment_ids = [str(segment["segment_id"]) for segment in segments]
    invalid_data = make_extraction_data(
        title_segment_id=segment_ids[0],
        body_segment_ids=segment_ids[1:],
    )
    skills = invalid_data["skills"]
    assert isinstance(skills, list)
    first_skill = skills[0]
    assert isinstance(first_skill, dict)
    if duplicate_kind == "skill":
        duplicate = dict(first_skill)
        duplicate["name"] = "Ｐｙｔｈｏｎ"
        duplicate["requirement_type"] = "preferred"
        skills.append(duplicate)
    else:
        evidence_ids = first_skill["evidence_segment_ids"]
        assert isinstance(evidence_ids, list)
        first_skill["evidence_segment_ids"] = [evidence_ids[0], evidence_ids[0]]

    request_payloads: list[dict[str, object]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-extraction-regenerate",
                "object": "chat.completion",
                "created": 1,
                "model": "example-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(invalid_data, ensure_ascii=False),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 4,
                    "total_tokens": 16,
                },
            },
        )

    async def run_scenario() -> JobExtractionOutcome:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        profile = make_llm_profile(max_retries=1, seed=42)
        runtime = create_llm_runtime(profile)
        try:
            return await JobPostingExtractor(runtime, profile).extract(
                cleaning_result,
                fields=(
                    FieldCatalogEntry("artificial_intelligence", "人工智能", None),
                ),
            )
        finally:
            await runtime.close()

    outcome = asyncio.run(run_scenario())

    assert outcome.result.normalized_title == invalid_data["normalized_title"]
    assert len(request_payloads) == 1
    assert request_payloads[0]["temperature"] == 0.0
    assert request_payloads[0]["seed"] == 42
    assert len(outcome.result.skills) == 1
    assert outcome.result.skills[0].requirement_type == RequirementType.REQUIRED
    assert len(outcome.result.skills[0].evidence_segment_ids) == 1
    assert "retry" not in outcome.raw_response


def test_extractor_enforces_total_run_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extractor = JobPostingExtractor(
        FakeStructuredLLMRuntime(),
        make_llm_profile(
            timeout_seconds=0.01,
            max_retries=1,
        ),
    )

    async def run_forever(*args: object, **kwargs: object) -> None:
        del args, kwargs
        await asyncio.sleep(60)

    monkeypatch.setattr(extractor._runtime, "run", run_forever)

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


def test_extraction_result_merges_safe_duplicate_normalized_skills() -> None:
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
    first = skills[0]
    assert isinstance(first, dict)
    first["requirement_type"] = "preferred"
    first["weight"] = 0.7
    first["confidence"] = 0.8
    duplicate = dict(first)
    duplicate["name"] = "Ｐｙｔｈｏｎ"
    duplicate["requirement_type"] = "required"
    duplicate["weight"] = 0.95
    duplicate["confidence"] = 0.85
    duplicate["evidence_segment_ids"] = [segment_ids[1], segment_ids[1]]
    skills.append(duplicate)

    result = JobExtractionResult.model_validate(
        data,
        context={
            "evidence_segment_ids": set(segment_ids),
            "published_field_codes": {"artificial_intelligence"},
        },
    )

    assert len(result.skills) == 1
    assert result.skills[0].name == "Python"
    assert result.skills[0].requirement_type == RequirementType.REQUIRED
    assert result.skills[0].weight == 0.95
    assert result.skills[0].confidence == 0.85
    assert result.skills[0].evidence_segment_ids == [
        segment_ids[-1],
        segment_ids[1],
    ]


def test_extraction_result_rejects_duplicate_skill_category_conflict() -> None:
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
    duplicate["category"] = "data_ai"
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
    def __init__(self, factory: FakeSessionFactory) -> None:
        self.factory = factory
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.execute = AsyncMock()
        self.flush = AsyncMock()
        self.connection = AsyncMock()
        self.is_open = False
        self.is_closed = False

    async def __aenter__(self) -> FakeSession:
        self.is_open = True
        self.factory.peak_active_count = max(
            self.factory.peak_active_count,
            self.factory.active_count,
        )
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.is_open = False
        self.is_closed = True
        return None


class FakeSessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []
        self.peak_active_count = 0
        self.commit_side_effects: dict[int, BaseException] = {}

    def __call__(self) -> FakeSession:
        session_index = len(self.sessions)
        session = FakeSession(self)
        if side_effect := self.commit_side_effects.get(session_index):
            session.commit.side_effect = side_effect
        self.sessions.append(session)
        return session

    @property
    def active_count(self) -> int:
        return sum(session.is_open for session in self.sessions)

    @property
    def commit_count(self) -> int:
        return sum(session.commit.await_count for session in self.sessions)


def make_worker_components(
    outcome: JobExtractionOutcome | Exception,
) -> tuple[
    ImportWorker,
    MagicMock,
    MagicMock,
    MagicMock,
    MagicMock,
    ImportWorkItem,
    FakeSessionFactory,
]:
    cleaning_result = make_cleaning_result()
    raw_text = "负责机器学习模型研发。\n要求熟练使用 Python。"
    item = ImportWorkItem(
        item_id=1,
        raw_posting_id="raw_job_001",
        source_id="src_label_studio",
        external_id="ls-p7-task-27032",
        cleaned_posting_id="cleaned_job_001",
        cleaning_result=cleaning_result,
        content_hash=str(cleaning_result["content_hash"]),
    )
    import_repository = MagicMock(spec=ImportTaskRepository)
    import_repository.claim_next_task = AsyncMock(
        return_value=ImportTaskClaim(
            task_id="task_import_001",
            attempt_count=1,
            reclaimed=False,
        )
    )
    import_repository.release_task_claim = AsyncMock(return_value=True)
    import_repository.renew_task_lease = AsyncMock(return_value=True)
    import_repository.list_processable_items = AsyncMock(return_value=[item])
    claimed_item = ClaimedImportWorkItem(
        item_id=item.item_id,
        task_id="task_import_001",
        raw_posting_id=item.raw_posting_id,
        source_id=item.source_id,
        external_id=item.external_id,
        cleaned_posting_id=item.cleaned_posting_id,
        cleaning_result=item.cleaning_result,
        content_hash=item.content_hash,
        worker_id="test-worker",
        attempt_count=1,
        reclaimed=False,
        title="高级机器学习工程师",
        company="示例科技",
        location="上海",
        raw_text=raw_text,
        source_url="https://jobs.example.com/001",
        raw_content_hash=sha256(raw_text.encode("utf-8")).hexdigest(),
        published_at=datetime(2026, 8, 20, tzinfo=UTC),
        collected_at=datetime(2026, 8, 21, tzinfo=UTC),
        source_name="测试招聘平台",
        source_type="job_board",
        dedup_status="canonical",
    )
    import_repository.claim_item = AsyncMock(return_value=claimed_item)
    import_repository.renew_item_lease = AsyncMock(return_value=True)
    import_repository.lock_active_item_claim = AsyncMock(return_value=True)
    import_repository.release_item_claim = AsyncMock(return_value=True)
    import_repository.record_item_outcome = AsyncMock(return_value=True)
    import_repository.record_processing_failure = AsyncMock(return_value=True)
    import_repository.refresh_task_progress = AsyncMock(return_value=True)
    extraction_repository = MagicMock(spec=ExtractionRepository)
    extraction_repository.lock_fingerprint = AsyncMock()
    extraction_repository.find_succeeded_by_fingerprint = AsyncMock(return_value=None)
    extraction_repository.attach_mock(AsyncMock(), "flush")
    extraction_repository.factory_sessions = []
    quality_repository = MagicMock(spec=JobQualityEvaluationRepository)
    quality_repository.find_evaluation = AsyncMock(return_value=None)
    comprehensive_repository = MagicMock(spec=JobComprehensiveQualityRepository)
    lexical_index = LexicalIndexSnapshot(
        index_revision=1,
        record_count=1,
        minimum_source_time=claimed_item.published_at,
        maximum_source_time=claimed_item.collected_at,
    )
    comprehensive_repository.ensure_lexical_projection = AsyncMock(
        return_value=lexical_index
    )
    comprehensive_repository.recall_lexical_candidates = AsyncMock(
        return_value=LexicalCandidateRecall(candidates=(), index=lexical_index)
    )
    comprehensive_repository.list_corpus_records_by_ids = AsyncMock(
        return_value=()
    )
    comprehensive_repository.get_latest_status_observation = AsyncMock(
        return_value=None
    )

    comprehensive_repository.add_content_relations = AsyncMock(return_value=0)
    comprehensive_repository.upsert_embedding_projection_states = AsyncMock()
    status_repository = MagicMock(spec=JobStatusRepository)
    status_repository.get_latest_observation = AsyncMock(return_value=None)
    status_repository.upsert_refresh_state = AsyncMock()
    job_service = MagicMock(spec=JobService)
    job_service.create_extracted_job_version = AsyncMock(
        return_value=JobVersion(
            job_version_id="jobv_001",
            job_id="job_001",
            version=1,
            job_name="高级机器学习工程师",
            definition="负责机器学习模型研发。",
            confidence=0.93,
            review_status="published",
        )
    )
    job_skill_repository = MagicMock(spec=JobSkillRepository)
    resolved_skill = Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status="published",
    )

    async def ensure_skills(
        proposals: Sequence[SkillProposal],
    ) -> dict[str, Skill]:
        return {proposal.normalized_name: resolved_skill for proposal in proposals}

    job_skill_repository.ensure_skills = AsyncMock(side_effect=ensure_skills)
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
    extractor.runtime_provider = "test"
    extractor.endpoint_hostname = "test.local"
    extractor.route_config_version = "test-route/1.0"
    extractor.output_strategy = "prompted_json"
    extractor.runtime_version = "test-runtime/1.0"
    extractor.graph_version = "test-graph/1.0"
    extractor.prompt_version = "1.3.2"
    extractor.schema_version = "1.3.0"
    extractor.extractor_version = "llm-job-extractor/1.3.2"
    session_factory = FakeSessionFactory()

    async def extract_without_database_session(
        *_args: object,
        **_kwargs: object,
    ) -> JobExtractionOutcome:
        assert session_factory.active_count == 0
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    extractor.extract = AsyncMock(side_effect=extract_without_database_session)
    quality_evaluator = JobQualityEvaluator(
        FakeStructuredLLMRuntime(
            responses=[
                make_content_quality_assessment(),
                make_extraction_quality_assessment(
                    outcome.result
                    if isinstance(outcome, JobExtractionOutcome)
                    else extraction_result_for(cleaning_result)
                ),
                make_content_quality_assessment(),
                make_extraction_quality_assessment(
                    outcome.result
                    if isinstance(outcome, JobExtractionOutcome)
                    else extraction_result_for(cleaning_result)
                ),
            ],
            model_name="agent-quality-model",
        ),
        make_llm_profile(),
    )

    def extraction_repository_factory(session: FakeSession) -> MagicMock:
        extraction_repository.factory_sessions.append(session)
        return extraction_repository

    worker = ImportWorker(
        session_factory,  # type: ignore[arg-type]
        extractor,
        make_settings(),
        quality_evaluator=quality_evaluator,
        import_repository_factory=lambda _session: import_repository,
        extraction_repository_factory=extraction_repository_factory,
        job_skill_repository_factory=lambda _session: job_skill_repository,
        job_service_factory=lambda _session: job_service,
        occupation_field_repository_factory=lambda _session: field_repository,
        outbox_repository_factory=lambda _session: outbox_repository,
        quality_evaluation_repository_factory=lambda _session: quality_repository,
        comprehensive_quality_repository_factory=(
            lambda _session: comprehensive_repository
        ),
        status_repository_factory=lambda _session: status_repository,
        skill_resolution_notifier=skill_resolution_notifier,
        worker_id="test-worker",
    )
    return (
        worker,
        import_repository,
        extraction_repository,
        job_skill_repository,
        extractor,
        item,
        session_factory,
    )


def test_import_worker_fingerprint_separates_runtime_identity() -> None:
    (
        worker,
        _import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        item,
        _session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    baseline = worker._fingerprint(item)

    for attribute, changed_value in {
        "runtime_provider": "alibaba",
        "endpoint_hostname": "dashscope.aliyuncs.com",
        "route_config_version": "test-route/2.0",
        "output_strategy": "json_object",
        "runtime_version": "test-runtime/2.0",
        "graph_version": "test-graph/2.0",
    }.items():
        original = getattr(extractor, attribute)
        setattr(extractor, attribute, changed_value)
        assert worker._fingerprint(item) != baseline
        setattr(extractor, attribute, original)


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
        session_factory,
    ) = make_worker_components(outcome)

    processed = asyncio.run(worker.run_once())

    assert processed is True
    field_repository = worker._occupation_field_repository_factory(session_factory)
    field_repository.list_published.assert_awaited_once_with()
    extractor.extract.assert_awaited_once()
    assert extractor.extract.await_args.args == (item.cleaning_result,)
    fields = extractor.extract.await_args.kwargs["fields"]
    assert fields == (FieldCatalogEntry("artificial_intelligence", "人工智能", None),)
    run = extraction_repository.add_run.call_args.args[0]
    assert run.status == ExtractionStatus.SUCCEEDED.value
    assert run.normalizer_version == NORMALIZER_VERSION
    assert run.parsed_result == result.model_dump(mode="json")
    assert extraction_repository.flush.await_count == 2
    assert [call[0] for call in extraction_repository.method_calls] == [
        "find_succeeded_by_fingerprint",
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
    quality_repository = worker._quality_evaluation_repository_factory(session_factory)
    quality = quality_repository.add.call_args.args[0]
    assert isinstance(quality, JobQualityEvaluation)
    assert quality.extraction_id == run.extraction_id
    assert quality.job_version_id == "jobv_001"
    assert quality.rubric_version == "jd_comprehensive_rubric_v3.0"
    assert quality.score_scope == "as_of_comprehensive"
    assert float(quality.jd_snapshot_quality_score) > 0
    assert quality.score_status == "scored"
    assert quality.jd_overall_score is not None
    assert quality.evaluation_result["missing_dimensions"] == ["content_independence"]
    assert "static_evaluation_id" not in quality.evaluation_result
    assert quality.model_name == "agent-quality-model"
    comprehensive_repository = worker._comprehensive_quality_repository_factory(
        session_factory
    )
    comprehensive_repository.ensure_corpus_and_relations.assert_awaited_once()
    corpus = comprehensive_repository.ensure_corpus_and_relations.await_args.kwargs[
        "corpus"
    ]
    assert corpus.snapshot_id == quality.corpus_snapshot_id
    assert "evaluation_id" not in corpus.filter_definition
    assert "score_as_of" not in corpus.filter_definition
    assert len(corpus.records) == 1
    status_repository = worker._status_repository_factory(session_factory)
    status_repository.upsert_refresh_state.assert_awaited_once()
    enrollment = status_repository.upsert_refresh_state.await_args.kwargs["enrollment"]
    assert enrollment.refreshability == "eligible"
    assert enrollment.normalized_source_url == "https://jobs.example.com/001"
    job_service = worker._job_service_factory(session_factory)
    job_service.create_extracted_job_version.assert_awaited_once()
    job_args = job_service.create_extracted_job_version.await_args.kwargs
    identity_value = f"{item.source_id}\x1f{item.external_id}".encode("utf-8")
    assert job_args["job_id"] == (f"job_{sha256(identity_value).hexdigest()[:32]}")
    job_skill_repository.ensure_skills.assert_awaited_once()
    skill_proposals = job_skill_repository.ensure_skills.await_args.args[0]
    assert len(skill_proposals) == 1
    assert skill_proposals[0].name == "Python"
    assert skill_proposals[0].normalized_name == "python"
    assert skill_proposals[0].category == "software_development"
    expected_skill_identity = "ws_default\x1fpython".encode("utf-8")
    assert skill_proposals[0].proposed_skill_id == (
        f"skill_{sha256(expected_skill_identity).hexdigest()[:32]}"
    )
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
        worker_id="test-worker",
        attempt_count=1,
        succeeded=True,
        now=import_repository.record_item_outcome.await_args.kwargs["now"],
    )
    assert import_repository.refresh_task_progress.await_count == 2
    assert session_factory.commit_count == 6
    assert all(session.is_closed for session in session_factory.sessions)
    repository_sessions = extraction_repository.factory_sessions
    assert len(repository_sessions) == 2
    assert repository_sessions[0] is not repository_sessions[1]
    assert repository_sessions[0].is_closed is True
    assert repository_sessions[1].is_closed is True


def test_discovery_import_uses_listing_status_and_disables_page_refresh() -> None:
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
        _job_skill_repository,
        _extractor,
        _item,
        session_factory,
    ) = make_worker_components(outcome)
    import_repository.claim_item.return_value = replace(
        import_repository.claim_item.return_value,
        import_origin="discovery",
        candidate_id="candidate_001",
        discovery_run_id="crawl_001",
    )
    status_repository = worker._status_repository_factory(session_factory)
    status_repository.get_latest_observation.return_value = SimpleNamespace(
        observation_id="jobobs_discovery_001",
        observed_status="active",
        observed_at=datetime.now(UTC) - timedelta(minutes=1),
        confidence=Decimal("1"),
    )

    assert asyncio.run(worker.run_once()) is True

    quality_repository = worker._quality_evaluation_repository_factory(session_factory)
    quality = quality_repository.add.call_args.args[0]
    assert quality.evaluation_result["status"]["observed_status"] == "active"
    assert quality.evaluation_result["status"]["current_active_count_eligible"]
    enrollment = status_repository.upsert_refresh_state.await_args.kwargs["enrollment"]
    assert enrollment.refreshability == "disabled"
    assert enrollment.status == "suspended"
    assert enrollment.next_refresh_at is None
    assert enrollment.disabled_reason == "DISCOVERY_LISTING_MONITORED"


def test_import_worker_degrades_embedding_failure_after_closing_read_session() -> None:
    cleaning_result = make_cleaning_result()
    extraction = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    (
        worker,
        _import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        session_factory,
    ) = make_worker_components(extraction)
    embedding_index = MagicMock()
    embedding_index.model_name = "embedding-test-v1"
    embedding_index.dimension = 3

    async def fail_without_database_session(**_kwargs: object) -> None:
        assert session_factory.active_count == 0
        raise JobContentEmbeddingError("qdrant unavailable")

    embedding_index.recall = AsyncMock(side_effect=fail_without_database_session)
    worker._embedding_index = embedding_index

    assert asyncio.run(worker.run_once()) is True

    quality_repository = worker._quality_evaluation_repository_factory(session_factory)
    quality = quality_repository.add.call_args.args[0]
    assert (
        quality.evaluation_result["content_provenance"]["candidate_recall_mode"]
        == "lexical_only"
    )
    assert (
        "Embedding 或 Qdrant 不可用，本次已降级为 lexical_only"
        in (quality.evaluation_result["limitations"])
    )


def test_import_worker_repeated_execution_reuses_one_successful_result() -> None:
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
        job_skill_repository,
        extractor,
        _item,
        _session_factory,
    ) = make_worker_components(outcome)

    async def find_after_first_save(_fingerprint: str) -> ExtractionRun | None:
        if not extraction_repository.add_run.called:
            return None
        return extraction_repository.add_run.call_args.args[0]

    extraction_repository.find_succeeded_by_fingerprint.side_effect = (
        find_after_first_save
    )
    quality_repository = worker._quality_evaluation_repository_factory(_session_factory)

    async def find_quality_after_first_save(
        **_kwargs: object,
    ) -> JobQualityEvaluation | None:
        if not quality_repository.add.called:
            return None
        return quality_repository.add.call_args.args[0]

    quality_repository.find_evaluation.side_effect = find_quality_after_first_save

    async def run_twice() -> None:
        assert await worker.run_once() is True
        assert await worker.run_once() is True

    asyncio.run(run_twice())

    assert extractor.extract.await_count == 1
    assert extraction_repository.add_run.call_count == 1
    assert quality_repository.add.call_count == 1
    assert import_repository.record_item_outcome.await_count == 2
    assert job_skill_repository.add_job_version_source.await_count == 2


def test_import_worker_reuses_extraction_when_quality_version_changes() -> None:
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
        extractor,
        _item,
        session_factory,
    ) = make_worker_components(outcome)

    async def find_extraction_after_first_save(
        _fingerprint: str,
    ) -> ExtractionRun | None:
        if not extraction_repository.add_run.called:
            return None
        return extraction_repository.add_run.call_args.args[0]

    extraction_repository.find_succeeded_by_fingerprint.side_effect = (
        find_extraction_after_first_save
    )
    quality_repository = worker._quality_evaluation_repository_factory(session_factory)

    async def find_matching_quality(
        **versions: object,
    ) -> JobQualityEvaluation | None:
        if not quality_repository.add.called:
            return None
        latest = quality_repository.add.call_args.args[0]
        if all(getattr(latest, key) == value for key, value in versions.items()):
            return latest
        return None

    quality_repository.find_evaluation.side_effect = find_matching_quality

    async def run_with_quality_upgrade() -> None:
        assert await worker.run_once() is True
        worker._quality_evaluator.prompt_version = "1.5.0"
        assert await worker.run_once() is True

    asyncio.run(run_with_quality_upgrade())

    assert extractor.extract.await_count == 1
    assert extraction_repository.add_run.call_count == 1
    assert quality_repository.add.call_count == 2
    assert import_repository.record_item_outcome.await_count == 2
    assert quality_repository.add.call_args.args[0].prompt_version == "1.5.0"


def test_import_worker_skips_duplicate_quality_created_during_llm_call() -> None:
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
        job_skill_repository,
        extractor,
        _item,
        session_factory,
    ) = make_worker_components(outcome)
    competing_run = MagicMock(spec=ExtractionRun)
    competing_run.extraction_id = "ext_competing"
    competing_run.job_version_id = "jobv_competing"
    extraction_repository.find_succeeded_by_fingerprint.side_effect = [
        None,
        competing_run,
    ]
    quality_repository = worker._quality_evaluation_repository_factory(session_factory)
    quality_repository.find_evaluation.return_value = JobQualityEvaluation(
        evaluation_id="jdeval_competing",
        evaluation_result={},
    )
    comprehensive_repository = worker._comprehensive_quality_repository_factory(
        session_factory
    )
    assert asyncio.run(worker.run_once()) is True

    extractor.extract.assert_awaited_once()
    quality_repository.find_evaluation.assert_awaited_once_with(
        raw_posting_id="raw_job_001",
        extraction_id="ext_competing",
        rubric_version="jd_comprehensive_rubric_v3.0",
        model_name="agent-quality-model",
        prompt_version="1.4.0",
        evaluator_version="jd-quality-evaluator/1.2.0",
        score_policy_version="jd-overall-policy-v4",
    )
    quality_repository.add.assert_not_called()
    status_repository = worker._status_repository_factory(session_factory)
    status_repository.upsert_refresh_state.assert_awaited_once()
    comprehensive_repository.ensure_corpus_and_relations.assert_not_awaited()
    extraction_repository.add_run.assert_not_called()
    job_skill_repository.add_job_version_source.assert_awaited_once_with(
        job_version_id="jobv_competing",
        raw_posting_id="raw_job_001",
        contribution_weight=1,
    )
    assert import_repository.record_item_outcome.await_count == 1


def test_import_worker_does_not_save_after_item_lease_is_lost() -> None:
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
        job_skill_repository,
        extractor,
        _item,
        _session_factory,
    ) = make_worker_components(outcome)
    import_repository.lock_active_item_claim.return_value = False

    assert asyncio.run(worker.run_once()) is True

    extractor.extract.assert_awaited_once()
    extraction_repository.add_run.assert_not_called()
    extraction_repository.add_evidences.assert_not_called()
    worker._job_service_factory(
        _session_factory
    ).create_extracted_job_version.assert_not_awaited()
    import_repository.record_item_outcome.assert_not_awaited()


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
        session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    field_repository = worker._occupation_field_repository_factory(session_factory)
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

    import_repository.release_task_claim.assert_awaited_once()
    release_call = import_repository.release_task_claim.await_args
    assert release_call.args == ("task_import_001",)
    assert release_call.kwargs["worker_id"] == "test-worker"
    assert release_call.kwargs["attempt_count"] == 1
    assert session_factory.commit_count == 2
    extractor.extract.assert_not_awaited()


def test_import_worker_completes_empty_task_without_loading_field_catalog() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    field_repository = worker._occupation_field_repository_factory(session_factory)
    field_repository.list_published.side_effect = RuntimeError(
        "field catalog unavailable"
    )

    processed = asyncio.run(worker.run_once())

    assert processed is True
    field_repository.list_published.assert_not_awaited()
    import_repository.refresh_task_progress.assert_awaited_once_with("task_import_001")
    outbox_repository = worker._outbox_repository_factory(session_factory)
    outbox_repository.enqueue_skill_resolution_requested.assert_called_once_with(
        "task_import_001"
    )
    worker._skill_resolution_notifier.assert_called_once_with()
    import_repository.release_task_claim.assert_not_awaited()
    extractor.extract.assert_not_awaited()
    assert session_factory.commit_count == 2


def test_import_worker_does_not_enqueue_resolution_for_nonterminal_refresh() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    import_repository.refresh_task_progress.return_value = False

    processed = asyncio.run(worker.run_once())

    assert processed is True
    outbox_repository = worker._outbox_repository_factory(session_factory)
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
        session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    import_repository.list_processable_items.return_value = []
    session_factory.commit_side_effects[2] = RuntimeError("commit failed")

    with pytest.raises(RuntimeError, match="commit failed"):
        asyncio.run(worker.run_once())

    outbox_repository = worker._outbox_repository_factory(session_factory)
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


def test_import_worker_refreshes_progress_before_batch_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (
        worker,
        _import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        _session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    worker._concurrency = 2
    work_items = [
        replace(
            item,
            item_id=item_id,
            raw_posting_id=f"raw_job_{item_id:03d}",
            external_id=f"job-{item_id}",
            cleaned_posting_id=f"cleaned_job_{item_id:03d}",
        )
        for item_id in (1, 2)
    ]
    worker._import_repository_factory(
        _session_factory
    ).list_processable_items.return_value = work_items

    second_item_started = asyncio.Event()
    release_second_item = asyncio.Event()
    first_refresh_done = asyncio.Event()
    refresh_count = 0

    async def process_item(
        *,
        task_id: str,
        item: ImportWorkItem,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> bool:
        assert task_id == "task_import_001"
        assert fields[0].code == "artificial_intelligence"
        if item.item_id == 2:
            second_item_started.set()
            await release_second_item.wait()
        return True

    async def refresh_task(task_id: str) -> None:
        nonlocal refresh_count
        assert task_id == "task_import_001"
        refresh_count += 1
        if refresh_count == 1:
            first_refresh_done.set()

    monkeypatch.setattr(worker, "_process_item", process_item)
    monkeypatch.setattr(worker, "_refresh_task", refresh_task)

    async def run_scenario() -> None:
        run_task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(second_item_started.wait(), timeout=1)
        await asyncio.wait_for(first_refresh_done.wait(), timeout=1)
        assert refresh_count == 1
        assert not run_task.done()
        release_second_item.set()
        assert await run_task is True

    asyncio.run(run_scenario())

    # One refresh per completed item plus the final safety refresh.
    assert refresh_count == 3


def test_import_worker_cancellation_releases_item_and_task_leases() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        session_factory,
    ) = make_worker_components(JobExtractionError("unused"))

    async def run_scenario() -> None:
        started = asyncio.Event()
        never_finishes = asyncio.Event()

        async def block_in_llm(*_args: object, **_kwargs: object) -> None:
            assert session_factory.active_count == 0
            started.set()
            await never_finishes.wait()

        extractor.extract.side_effect = block_in_llm
        worker_task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(started.wait(), timeout=1)
        worker_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker_task

    asyncio.run(run_scenario())

    import_repository.release_item_claim.assert_awaited_once()
    import_repository.release_task_claim.assert_awaited_once()
    import_repository.record_item_outcome.assert_not_awaited()
    assert all(session.is_closed for session in session_factory.sessions)


def test_import_worker_cancels_batch_after_task_lease_is_lost() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        _session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    worker._lease_renew_interval = 0.005
    import_repository.renew_task_lease = AsyncMock(return_value=False)

    async def run_scenario() -> None:
        processing_started = asyncio.Event()
        processing_cancelled = asyncio.Event()

        async def block_item(**_kwargs: object) -> None:
            processing_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                processing_cancelled.set()
                raise

        worker._process_item = AsyncMock(side_effect=block_item)
        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(processing_started.wait(), timeout=1)

        assert await asyncio.wait_for(task, timeout=0.5) is True
        assert processing_cancelled.is_set()

    asyncio.run(run_scenario())

    import_repository.release_task_claim.assert_not_awaited()
    import_repository.refresh_task_progress.assert_not_awaited()


def test_import_worker_cancels_llm_after_item_lease_is_lost() -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        _session_factory,
    ) = make_worker_components(JobExtractionError("unused"))
    worker._lease_renew_interval = 0.005
    import_repository.renew_item_lease = AsyncMock(return_value=False)

    async def run_scenario() -> None:
        extraction_started = asyncio.Event()
        extraction_cancelled = asyncio.Event()

        async def block_in_llm(*_args: object, **_kwargs: object) -> None:
            extraction_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                extraction_cancelled.set()
                raise

        extractor.extract.side_effect = block_in_llm
        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(extraction_started.wait(), timeout=1)

        assert await asyncio.wait_for(task, timeout=0.5) is True
        assert extraction_cancelled.is_set()

    asyncio.run(run_scenario())

    import_repository.record_item_outcome.assert_not_awaited()
    import_repository.release_item_claim.assert_not_awaited()
    import_repository.release_task_claim.assert_not_awaited()


def test_import_worker_renews_long_llm_lease_with_short_sessions() -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=30,
    )
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        _item,
        session_factory,
    ) = make_worker_components(outcome)
    worker._lease_renew_interval = 0.005

    async def delayed_extract(
        *_args: object,
        **_kwargs: object,
    ) -> JobExtractionOutcome:
        assert session_factory.active_count == 0
        await asyncio.sleep(0.03)
        return outcome

    extractor.extract.side_effect = delayed_extract

    assert asyncio.run(worker.run_once()) is True

    assert import_repository.renew_task_lease.await_count >= 1
    assert import_repository.renew_item_lease.await_count >= 1
    assert all(session.is_closed for session in session_factory.sessions)


def test_import_worker_200_items_separates_llm_and_database_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaning_result = make_cleaning_result()
    outcome = JobExtractionOutcome(
        result=extraction_result_for(cleaning_result),
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=20,
    )
    (
        worker,
        _import_repository,
        _extraction_repository,
        _job_skill_repository,
        extractor,
        base_item,
        session_factory,
    ) = make_worker_components(outcome)
    worker._concurrency = 200
    worker._llm_concurrency = 40
    worker._db_operation_concurrency = 10
    worker._llm_semaphore = asyncio.Semaphore(40)
    worker._db_semaphore = asyncio.Semaphore(10)
    items = [
        ImportWorkItem(
            item_id=index,
            raw_posting_id=f"raw_job_{index:03d}",
            source_id="src_test",
            external_id=f"external-{index:03d}",
            cleaned_posting_id=f"cleaned_job_{index:03d}",
            cleaning_result=base_item.cleaning_result,
            content_hash=f"{index:064x}",
        )
        for index in range(1, 201)
    ]
    items_by_id = {item.item_id: item for item in items}
    saved_item_ids: set[int] = set()
    active_llm = 0
    peak_llm = 0
    llm_limit_reached = asyncio.Event()
    release_llm = asyncio.Event()

    async def fake_claim(
        *,
        task_id: str,
        item_id: int,
    ) -> tuple[
        ClaimedImportWorkItem,
        JobExtractionOutcome | None,
        bool,
        float,
        float,
    ]:
        source = items_by_id[item_id]
        async with worker._database_session(
            operation="stress_claim",
            task_id=task_id,
            job_id=f"job-{item_id}",
            attempt_count=1,
        ):
            await asyncio.sleep(0.001)
        return (
            ClaimedImportWorkItem(
                item_id=source.item_id,
                task_id=task_id,
                raw_posting_id=source.raw_posting_id,
                source_id=source.source_id,
                external_id=source.external_id,
                cleaned_posting_id=source.cleaned_posting_id,
                cleaning_result=source.cleaning_result,
                content_hash=source.content_hash,
                worker_id="test-worker",
                attempt_count=1,
                reclaimed=False,
            ),
            None,
            False,
            0.0,
            1.0,
        )

    async def fake_extract(
        *_args: object,
        **_kwargs: object,
    ) -> JobExtractionOutcome:
        nonlocal active_llm, peak_llm
        active_llm += 1
        peak_llm = max(peak_llm, active_llm)
        if active_llm == 40:
            llm_limit_reached.set()
        try:
            await release_llm.wait()
            return outcome
        finally:
            active_llm -= 1

    async def fake_store_success(
        *,
        task_id: str,
        item: ClaimedImportWorkItem,
        outcome: JobExtractionOutcome,
    ) -> tuple[bool, bool, float, float]:
        assert outcome is not None
        async with worker._database_session(
            operation="stress_save",
            task_id=task_id,
            job_id=f"job-{item.item_id}",
            attempt_count=item.attempt_count,
        ):
            await asyncio.sleep(0.001)
            assert item.item_id not in saved_item_ids
            saved_item_ids.add(item.item_id)
        return True, False, 0.0, 1.0

    async def idle_lease(
        _item: ClaimedImportWorkItem,
        *,
        job_id: str,
        lease_lost: asyncio.Event,
    ) -> None:
        assert job_id
        assert not lease_lost.is_set()
        await asyncio.Event().wait()

    monkeypatch.setattr(worker, "_claim_and_load_item", fake_claim)
    monkeypatch.setattr(worker, "_store_success", fake_store_success)
    monkeypatch.setattr(worker, "_maintain_item_lease", idle_lease)
    monkeypatch.setattr(worker, "_refresh_task", AsyncMock())
    extractor.extract = AsyncMock(side_effect=fake_extract)
    worker._quality_evaluator.evaluate = AsyncMock(return_value=MagicMock())
    monkeypatch.setattr(
        worker,
        "_evaluate_comprehensive_quality",
        AsyncMock(return_value=MagicMock()),
    )

    async def run_stress() -> None:
        process_tasks = [
            asyncio.create_task(
                worker._process_item(
                    task_id="task_import_stress",
                    item=item,
                    fields=(FieldCatalogEntry("test", "测试", None),),
                )
            )
            for item in items
        ]

        async def wait_for_blocked_llm_call() -> None:
            while worker._waiting_llm == 0:
                await asyncio.sleep(0)

        try:
            await asyncio.wait_for(llm_limit_reached.wait(), timeout=5)
            await asyncio.wait_for(wait_for_blocked_llm_call(), timeout=5)
            assert active_llm == 40
            assert peak_llm == 40
            assert worker._waiting_llm > 0
        finally:
            release_llm.set()
            await asyncio.gather(*process_tasks)

    asyncio.run(run_stress())

    assert len(saved_item_ids) == 200
    assert peak_llm == 40
    assert session_factory.peak_active_count <= 10
    assert session_factory.peak_active_count < 15
    assert all(session.is_closed for session in session_factory.sessions)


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
    job_skill_repository.ensure_skills.assert_awaited_once()
    assert len(job_skill_repository.ensure_skills.await_args.args[0]) == 2
    relations = job_skill_repository.add_job_version_skills.call_args.args[0]
    assert len(relations) == 1
    assert relations[0].requirement_type == "required"
    assert float(relations[0].weight) == 1.0
    assert float(relations[0].confidence) == 0.99
    links = job_skill_repository.add_job_skill_evidences.call_args.args[0]
    assert len(links) == 1


def test_import_worker_ensures_skills_in_normalized_name_order() -> None:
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
    template = dict(skills[0])
    data["skills"] = [
        {**template, "name": "Zsh"},
        {**template, "name": "Microsoft Excel"},
        {**template, "name": "Apache Spark"},
    ]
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
        _session_factory,
    ) = make_worker_components(outcome)

    assert asyncio.run(worker.run_once()) is True

    job_skill_repository.ensure_skills.assert_awaited_once()
    assert [
        proposal.normalized_name
        for proposal in job_skill_repository.ensure_skills.await_args.args[0]
    ] == ["apache spark", "microsoft excel", "zsh"]


def test_import_worker_records_per_item_extraction_failure() -> None:
    error = JobExtractionError("LLM 岗位抽取失败：temporary error")
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session_factory,
    ) = make_worker_components(error)

    processed = asyncio.run(worker.run_once())

    assert processed is True
    run = extraction_repository.add_run.call_args.args[0]
    assert run.status == ExtractionStatus.FAILED.value
    assert run.error_message == str(error)
    extraction_repository.flush.assert_not_awaited()
    extraction_repository.add_evidences.assert_not_called()
    assert [call[0] for call in extraction_repository.method_calls] == [
        "find_succeeded_by_fingerprint",
        "add_run",
    ]
    import_repository.record_item_outcome.assert_awaited_once_with(
        item_id=item.item_id,
        raw_posting_id=item.raw_posting_id,
        worker_id="test-worker",
        attempt_count=1,
        succeeded=False,
        now=import_repository.record_item_outcome.await_args.kwargs["now"],
        error_code="LLM_EXTRACTION_FAILED",
        error_message=str(error),
    )
    assert session_factory.commit_count == 5
    repository_sessions = extraction_repository.factory_sessions
    assert len(repository_sessions) == 2
    assert repository_sessions[0] is not repository_sessions[1]


def test_import_worker_records_post_extraction_quality_failure() -> None:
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
        extractor,
        item,
        _session_factory,
    ) = make_worker_components(outcome)
    worker._quality_evaluator.evaluate = AsyncMock(
        side_effect=JobQualityEvaluationError("LLM JD 评分失败：temporary error")
    )

    assert asyncio.run(worker.run_once()) is True

    extractor.extract.assert_awaited_once()
    run = extraction_repository.add_run.call_args.args[0]
    assert run.status == ExtractionStatus.FAILED.value
    assert run.error_message == "LLM JD 评分失败：temporary error"
    import_repository.record_item_outcome.assert_awaited_once()
    recorded = import_repository.record_item_outcome.await_args.kwargs
    assert recorded["error_code"] == "JD_QUALITY_SCORING_FAILED"
    assert recorded["succeeded"] is False
    quality_repository = worker._quality_evaluation_repository_factory(_session_factory)
    quality_repository.add.assert_not_called()


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (TimeoutError("upstream timeout"), "LLM_TIMEOUT"),
        (RuntimeError("HTTP 429 rate limit"), "LLM_RATE_LIMITED"),
        (ValueError("invalid output format"), "LLM_INVALID_OUTPUT"),
    ],
)
def test_import_worker_classifies_llm_failures(
    error: Exception,
    expected_code: str,
) -> None:
    (
        worker,
        import_repository,
        _extraction_repository,
        _job_skill_repository,
        _extractor,
        _item,
        _session_factory,
    ) = make_worker_components(error)

    assert asyncio.run(worker.run_once()) is True

    failure = import_repository.record_item_outcome.await_args.kwargs
    assert failure["succeeded"] is False
    assert failure["error_code"] == expected_code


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
        session_factory,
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
    assert import_repository.refresh_task_progress.await_count == 2
    assert session_factory.commit_count == 6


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
        session_factory,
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
    assert session_factory.commit_count == 6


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
        session_factory,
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
    assert import_repository.refresh_task_progress.await_count == 2
    assert session_factory.commit_count == 6


def test_import_worker_recovers_when_failure_persistence_fails() -> None:
    extraction_error = JobExtractionError("LLM 岗位抽取失败：temporary error")
    (
        worker,
        import_repository,
        extraction_repository,
        _job_skill_repository,
        _extractor,
        item,
        session_factory,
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
    assert import_repository.refresh_task_progress.await_count == 2
    assert session_factory.commit_count == 5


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


def test_repository_records_failure_for_owned_processing_item() -> None:
    session = MagicMock()
    now = datetime.now(UTC)
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status="processing",
        locked_by="worker-1",
        locked_until=now + timedelta(minutes=5),
        attempt_count=2,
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
    session.scalar = AsyncMock(return_value=item)
    session.get = AsyncMock(return_value=raw_posting)

    changed = asyncio.run(
        ImportTaskRepository(session).record_processing_failure(
            item_id=item.item_id,
            raw_posting_id=raw_posting.raw_posting_id,
            worker_id="worker-1",
            attempt_count=2,
            now=now,
            error_code="EXTRACTION_PROCESSING_FAILED",
            error_message="岗位抽取处理异常",
        )
    )

    assert changed is True
    assert item.status == "failed"
    assert item.error_code == "EXTRACTION_PROCESSING_FAILED"
    assert item.error_message == "岗位抽取处理异常"
    assert item.locked_by is None
    assert item.locked_until is None
    assert item.finished_at == now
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
    session.scalar = AsyncMock(return_value=None)
    session.get = AsyncMock(return_value=raw_posting)
    now = datetime.now(UTC)

    changed = asyncio.run(
        ImportTaskRepository(session).record_processing_failure(
            item_id=item.item_id,
            raw_posting_id=raw_posting.raw_posting_id,
            worker_id="worker-1",
            attempt_count=2,
            now=now,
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
        "origin": ImportTaskOrigin.MANUAL.value,
        "review_status": ImportReviewStatus.NOT_REQUIRED.value,
        "accepted_count": 2,
        "rejected_count": 0,
        "processed_count": 0,
        "failed_count": 0,
        "progress": Decimal("0"),
        "message": "正在执行 LLM 岗位结构化抽取",
        "locked_by": "worker-1",
        "locked_until": now + timedelta(minutes=5),
        "attempt_count": 1,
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
    locked_until = now + timedelta(minutes=15)

    claim = asyncio.run(
        ImportTaskRepository(session).claim_next_task(
            worker_id="worker-2",
            now=now,
            locked_until=locked_until,
        )
    )

    assert claim == ImportTaskClaim(
        task_id=task.task_id,
        attempt_count=2,
        reclaimed=False,
    )
    assert task.status == TaskStatus.RUNNING.value
    assert task.locked_by == "worker-2"
    assert task.locked_until == locked_until
    assert task.attempt_count == 2
    assert task.started_at == now
    assert task.updated_at == now
    query = session.scalar.await_args.args[0]
    assert query._for_update_arg.skip_locked is True
    query_text = str(query)
    assert "import_tasks.locked_until" in query_text

    requeue_query = session.scalars.await_args.args[0]
    assert requeue_query._for_update_arg is not None
    assert task.task_id in requeue_query.compile().params.values()
    assert "import_task_items.locked_until" in str(requeue_query)


def test_repository_releases_only_matching_running_claim() -> None:
    released_at = datetime(2026, 7, 20, 10, 0, 1, tzinfo=UTC)
    session = MagicMock()
    task = make_import_task(
        locked_by="worker-1",
        attempt_count=2,
    )
    session.scalar = AsyncMock(return_value=task)

    released = asyncio.run(
        ImportTaskRepository(session).release_task_claim(
            task.task_id,
            worker_id="worker-1",
            attempt_count=2,
            now=released_at,
        )
    )

    assert released is True
    assert task.status == TaskStatus.PENDING.value
    assert task.message == "Worker 前置检查失败，已释放任务等待重试"
    assert task.locked_by is None
    assert task.locked_until is None
    assert task.finished_at is None
    assert task.updated_at == released_at
    query = session.scalar.await_args.args[0]
    assert query._for_update_arg is not None
    params = query.compile().params.values()
    assert task.task_id in params
    assert TaskStatus.RUNNING.value in params
    assert "worker-1" in params
    assert 2 in params


def test_repository_does_not_release_claim_after_ownership_changes() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    now = datetime(2026, 7, 20, 10, tzinfo=UTC)

    released = asyncio.run(
        ImportTaskRepository(session).release_task_claim(
            "task_import_001",
            worker_id="worker-1",
            attempt_count=1,
            now=now,
        )
    )

    assert released is False


def test_repository_requeues_expired_processing_items() -> None:
    session = MagicMock()
    now = datetime(2026, 7, 19, 1, tzinfo=UTC)
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status="processing",
        error_code="OLD_ERROR",
        error_message="旧错误",
        locked_by="dead-worker",
        locked_until=now - timedelta(seconds=1),
        attempt_count=1,
        updated_at=now - timedelta(hours=1),
    )
    second_item = ImportTaskItem(
        item_id=2,
        task_id=item.task_id,
        raw_posting_id="raw_job_002",
        external_id="job_002",
        status="processing",
        locked_by="dead-worker",
        locked_until=now - timedelta(seconds=1),
        attempt_count=1,
        updated_at=now - timedelta(hours=1),
    )
    locked_items = MagicMock()
    locked_items.all.return_value = [item, second_item]
    session.scalars = AsyncMock(return_value=locked_items)
    session.get = AsyncMock()
    session.execute = AsyncMock()

    count = asyncio.run(
        ImportTaskRepository(session).requeue_expired_processing_items(
            item.task_id,
            now=now,
        )
    )

    assert count == 2
    for requeued in (item, second_item):
        assert requeued.status == "accepted"
        assert requeued.error_code is None
        assert requeued.error_message is None
        assert requeued.locked_by is None
        assert requeued.locked_until is None
        assert requeued.updated_at == now
    session.get.assert_not_awaited()
    session.execute.assert_awaited_once()
    update_statement = session.execute.await_args.args[0]
    compiled_update = str(
        update_statement.compile(compile_kwargs={"literal_binds": True})
    )
    assert "raw_job_001" in compiled_update
    assert "raw_job_002" in compiled_update
    assert TaskStatus.PENDING.value in compiled_update
    query = session.scalars.await_args.args[0]
    assert query._for_update_arg is not None
    params = query.compile().params.values()
    assert item.task_id in params
    assert "processing" in params
    assert now in params


def test_repository_renews_graph_projection_claims_in_one_update() -> None:
    claims = tuple(
        GraphProjectionStateClaim(
            state_id=f"graph_state_{index}",
            workspace_id="ws_default",
            resource_type="job",
            resource_id=f"job_{index}",
            desired_revision_no=1,
            desired_revision_id=f"revision_{index}",
            worker_id="graph-worker-1",
            attempt_count=index + 1,
            retry_count=0,
            reclaimed=False,
        )
        for index in range(2)
    )
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(rowcount=2))
    session.flush = AsyncMock()

    renewed = asyncio.run(
        ExtractionRepository(session).renew_graph_projection_claims(
            claims,
            locked_until=datetime(2026, 7, 19, 2, tzinfo=UTC),
        )
    )

    assert renewed == 2
    session.execute.assert_awaited_once()


def test_repository_claims_expired_item_with_short_lease_and_skip_locked() -> None:
    session = MagicMock()
    now = datetime.now(UTC)
    cleaning_result = make_cleaning_result()
    item = ImportTaskItem(
        item_id=1,
        task_id="task_import_001",
        raw_posting_id="raw_job_001",
        external_id="job_001",
        status="processing",
        locked_by="dead-worker",
        locked_until=now - timedelta(seconds=1),
        attempt_count=2,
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
    cleaned_posting = CleanedJobPosting(
        cleaned_posting_id="cleaned_job_001",
        raw_posting_id=raw_posting.raw_posting_id,
        content_hash="b" * 64,
        dedup_status="canonical",
        cleaning_result=cleaning_result,
    )
    data_source = DataSource(
        source_id="src_test_001",
        name="测试来源",
        source_type="job_board",
        trust_level="medium",
        status="active",
    )
    rows = MagicMock()
    rows.one_or_none.return_value = (
        item,
        raw_posting,
        cleaned_posting,
        data_source,
        SimpleNamespace(origin="manual", discovery_run_id=None),
        None,
    )
    session.execute = AsyncMock(return_value=rows)
    locked_until = now + timedelta(minutes=15)

    claim = asyncio.run(
        ImportTaskRepository(session).claim_item(
            task_id=item.task_id,
            item_id=item.item_id,
            worker_id="worker-2",
            now=now,
            locked_until=locked_until,
        )
    )

    assert claim is not None
    assert claim.worker_id == "worker-2"
    assert claim.attempt_count == 3
    assert claim.reclaimed is True
    assert claim.import_origin == "manual"
    assert claim.cleaning_result == cleaning_result
    assert claim.cleaning_result is not cleaning_result
    assert item.locked_by == "worker-2"
    assert item.locked_until == locked_until
    query = session.execute.await_args.args[0]
    assert query._for_update_arg.skip_locked is True
    assert "import_task_items.locked_until" in str(query)


def test_repository_does_not_claim_unavailable_processing_item() -> None:
    session = MagicMock()
    rows = MagicMock()
    rows.one_or_none.return_value = None
    session.execute = AsyncMock(return_value=rows)
    now = datetime.now(UTC)

    claim = asyncio.run(
        ImportTaskRepository(session).claim_item(
            task_id="task_import_001",
            item_id=1,
            worker_id="worker-2",
            now=now,
            locked_until=now + timedelta(minutes=15),
        )
    )

    assert claim is None
    query = session.execute.await_args.args[0]
    assert query._for_update_arg.skip_locked is True
    params = query.compile().params.values()
    assert "accepted" in params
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

    assert "ix_import_task_items_task_status_locked_until" in index_names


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
    assert task.message == "岗位数据导入完成，1 条抽取或评分失败"
    task_query = session.scalar.await_args_list[0].args[0]
    assert task_query._for_update_arg is not None


def test_repository_does_not_refresh_task_waiting_for_human_review() -> None:
    session = MagicMock()
    task = make_import_task(
        status=TaskStatus.PENDING.value,
        origin=ImportTaskOrigin.DISCOVERY.value,
        review_status=ImportReviewStatus.PENDING.value,
        accepted_count=0,
        started_at=None,
        locked_by=None,
        locked_until=None,
    )
    session.scalar = AsyncMock(return_value=task)

    became_terminal = asyncio.run(
        ImportTaskRepository(session).refresh_task_progress(task.task_id)
    )

    assert became_terminal is False
    assert task.status == TaskStatus.PENDING.value
    assert task.review_status == ImportReviewStatus.PENDING.value
    assert task.finished_at is None
    assert session.scalar.await_count == 1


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
    assert task.message == "岗位数据 LLM 抽取与评分全部失败"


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

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from hashlib import sha256

from artifex.core.settings import LLMProfileSettings
from artifex.ingestion.job_status import JobStatusPostingContext
from artifex.ingestion.job_status_llm import AgentLLMPageStatusClassifier
from artifex.llm import LLMCapacityLimiter
from artifex.websearch import WebFetchResponse
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 23, 8, tzinfo=UTC)


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-key",
        model="stealth/ox-alpha",
        timeout_seconds=2,
        max_retries=1,
        temperature=0.7,
    )


def _posting() -> JobStatusPostingContext:
    return JobStatusPostingContext(
        workspace_id="ws_default",
        raw_posting_id="raw_001",
        external_id="job-123",
        title="高级后端工程师",
        company="示例科技",
        source_url="https://jobs.example.com/job-123",
    )


def _response(body: str, *, status_code: int = 200) -> WebFetchResponse:
    content = body.encode()
    return WebFetchResponse(
        requested_url="https://jobs.example.com/job-123",
        final_url="https://jobs.example.com/job-123",
        fetched_at=NOW,
        status_code=status_code,
        content_type="text/html",
        headers={"content-type": "text/html"},
        content=content,
        content_digest=f"sha256:{sha256(content).hexdigest()}",
        etag=None,
        last_modified=None,
        redirect_chain=(),
        outcome="success",
    )


def _classifier(
    runtime: FakeStructuredLLMRuntime,
) -> AgentLLMPageStatusClassifier:
    return AgentLLMPageStatusClassifier(
        runtime,
        _profile(),
        LLMCapacityLimiter(20),
    )


def test_agent_llm_classifier_skips_llm_when_explicit_rule_decides() -> None:
    runtime = FakeStructuredLLMRuntime()
    classifier = _classifier(runtime)

    result = asyncio.run(
        classifier.classify(
            posting=_posting(),
            response=_response(
                "<h1>高级后端工程师</h1><p>职位已关闭</p>"
            ),
        )
    )

    assert result.observed_status == "closed"
    assert result.machine_reason_code == "POSTING_EXPLICITLY_CLOSED"
    assert runtime.calls == []


def test_agent_llm_classifier_requires_identified_posting_before_call() -> None:
    runtime = FakeStructuredLLMRuntime()
    classifier = _classifier(runtime)

    result = asyncio.run(
        classifier.classify(
            posting=_posting(),
            response=_response("<p>申请截止日期为 2025 年 1 月 1 日</p>"),
        )
    )

    assert result.observed_status == "unknown"
    assert result.machine_reason_code == "PAGE_STATUS_NOT_EXPLICIT"
    assert runtime.calls == []


def test_agent_llm_classifier_accepts_verbatim_closed_evidence_and_records_usage() -> (
    None
):
    evidence = "申请截止日期为 2025 年 1 月 1 日"
    runtime = FakeStructuredLLMRuntime(
        {"status": "closed", "confidence": 0.96, "evidence": evidence},
        input_tokens=321,
        output_tokens=19,
    )
    classifier = _classifier(runtime)

    result = asyncio.run(
        classifier.classify(
            posting=_posting(),
            response=_response(f"<h1>高级后端工程师</h1><p>{evidence}</p>"),
        )
    )

    assert result.observed_status == "closed"
    assert result.machine_reason_code == "LLM_PAGE_STATUS_CLOSED"
    assert result.evidence_excerpt == evidence
    assert result.requires_confirmation is True
    assert result.llm_model_name == "test-model"
    assert result.llm_prompt_version == "1.0.0"
    assert result.llm_requests == 1
    assert result.llm_input_tokens == 321
    assert result.llm_output_tokens == 19
    assert runtime.calls[0]["retries"] == 1
    assert runtime.calls[0]["model_settings"]["temperature"] == 0.7
    assert runtime.calls[0]["model_settings"]["max_tokens"] == 512


def test_agent_llm_classifier_rejects_non_verbatim_or_low_confidence_decisions() -> (
    None
):
    page = "<h1>高级后端工程师</h1><p>申请截止日期为 2025 年 1 月 1 日</p>"
    runtime = FakeStructuredLLMRuntime(
        responses=[
            {
                "status": "closed",
                "confidence": 0.99,
                "evidence": "该岗位招聘已经结束",
            },
            {
                "status": "closed",
                "confidence": 0.6,
                "evidence": "申请截止日期为 2025 年 1 月 1 日",
            },
        ]
    )
    classifier = _classifier(runtime)

    invalid_quote = asyncio.run(
        classifier.classify(posting=_posting(), response=_response(page))
    )
    low_confidence = asyncio.run(
        classifier.classify(posting=_posting(), response=_response(page))
    )

    assert invalid_quote.observed_status == "unknown"
    assert invalid_quote.machine_reason_code == "LLM_STATUS_EVIDENCE_NOT_VERBATIM"
    assert low_confidence.observed_status == "unknown"
    assert low_confidence.machine_reason_code == (
        "LLM_STATUS_CONFIDENCE_BELOW_THRESHOLD"
    )


def test_agent_llm_classifier_keeps_unknown_when_runtime_fails() -> None:
    runtime = FakeStructuredLLMRuntime(RuntimeError("provider unavailable"))
    classifier = _classifier(runtime)

    result = asyncio.run(
        classifier.classify(
            posting=_posting(),
            response=_response(
                "<h1>高级后端工程师</h1><p>请查阅本页招聘安排</p>"
            ),
        )
    )

    assert result.observed_status == "unknown"
    assert result.machine_reason_code == "LLM_STATUS_UNAVAILABLE"
    assert result.llm_model_name == "test-model"


def test_agent_llm_classifier_focuses_late_status_text_with_bounded_prompt() -> None:
    evidence = "Applications must be submitted by 31 December 2026."
    runtime = FakeStructuredLLMRuntime(
        {"status": "active", "confidence": 0.93, "evidence": evidence}
    )
    classifier = _classifier(runtime)
    page = (
        "<h1>高级后端工程师</h1><p>"
        + ("岗位详情 " * 2_000)
        + f"</p><p>{evidence}</p>"
    )

    result = asyncio.run(
        classifier.classify(posting=_posting(), response=_response(page))
    )

    assert result.observed_status == "active"
    prompt = runtime.calls[0]["prompt"]
    assert evidence in prompt
    assert len(prompt) < 4_000

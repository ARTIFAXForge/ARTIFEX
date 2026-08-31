"""Conservative Agent-LLM fallback for ambiguous public job pages."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from html import unescape
import re
from time import perf_counter

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from artifex.core.settings import LLMProfileSettings
from artifex.ingestion.job_status import (
    ExplicitPageStatusClassifier,
    JobStatusClassification,
    JobStatusPostingContext,
    ObservedJobStatus,
)
from artifex.llm import LLMCapacityLimiter, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings, llm_request_max_output_tokens
from artifex.llm.prompts.job_status_classification import (
    JOB_STATUS_CLASSIFICATION_INSTRUCTIONS,
    JOB_STATUS_CLASSIFICATION_PROMPT_VERSION,
    render_job_status_classification_prompt,
)
from artifex.websearch import WebFetchResponse


_MAX_PAGE_TEXT_CHARS = 3_200
_MAX_EVIDENCE_CHARS = 240
_MAX_OUTPUT_TOKENS = 512
_MIN_DECISIVE_CONFIDENCE = 0.85
_WHITESPACE_RE = re.compile(r"\s+")
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_STATUS_CONTEXT_RE = re.compile(
    r"申请|投递|报名|应聘|招聘|招募|截止|有效期|关闭|下线|暂停|停止|结束|"
    r"失效|过期|录满|apply|application|submit|deadline|closing\s+date|"
    r"open\s+until|accepting|recruitment|vacanc|expired|filled|closed|"
    r"no\s+longer|temporar|offline",
    flags=re.IGNORECASE,
)
_DECISIVE_CONTEXT_RE = re.compile(
    r"截止|有效期|关闭|下线|暂停|停止|结束|失效|过期|录满|"
    r"apply\s+now|applications?\s+(?:are\s+)?(?:open|closed)|"
    r"submit.{0,30}(?:by|before)|deadline|closing\s+date|open\s+until|"
    r"accepting\s+applications?|expired|filled|no\s+longer|not\s+accepting",
    flags=re.IGNORECASE,
)
_STATUS_SIGNAL_BY_RESULT: dict[ObservedJobStatus, re.Pattern[str]] = {
    "active": re.compile(
        r"接受.{0,8}申请|开放.{0,8}申请|正在招聘|招聘中|现正招聘|报名截止|"
        r"申请截止|应聘|投递|apply\s+now|applications?\s+(?:are\s+)?open|"
        r"accepting\s+applications?|open\s+until|submit.{0,30}(?:by|before)|"
        r"deadline|closing\s+date",
        flags=re.IGNORECASE,
    ),
    "closed": re.compile(
        r"已关闭|已结束|停止招聘|招聘结束|已失效|已过期|已录满|申请截止|"
        r"报名截止|截止日期|expired|filled|closed|no\s+longer\s+available|"
        r"applications?\s+(?:are\s+)?closed|deadline|closing\s+date",
        flags=re.IGNORECASE,
    ),
    "inactive": re.compile(
        r"暂停|下线|暂不接受|暂缓|temporar|inactive|offline|not\s+accepting",
        flags=re.IGNORECASE,
    ),
    "unknown": re.compile(r".*", flags=re.DOTALL),
}


class JobStatusLLMAssessment(BaseModel):
    """Minimal output contract to keep completion tokens bounded."""

    model_config = ConfigDict(extra="forbid")

    status: ObservedJobStatus
    confidence: float = Field(ge=0, le=1)
    evidence: str | None = Field(default=None, max_length=_MAX_EVIDENCE_CHARS)


@dataclass(frozen=True, slots=True)
class _LLMCallMetadata:
    model_name: str
    input_tokens: int
    output_tokens: int
    requests: int
    latency_ms: float


class AgentLLMPageStatusClassifier:
    """Use Agent LLM only after explicit rules abstain on an identified page."""

    version = (
        f"{ExplicitPageStatusClassifier.version}+agent-llm-status-"
        f"{JOB_STATUS_CLASSIFICATION_PROMPT_VERSION}"
    )

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        profile: LLMProfileSettings,
        capacity_limiter: LLMCapacityLimiter | None = None,
        *,
        explicit_classifier: ExplicitPageStatusClassifier | None = None,
    ) -> None:
        self._runtime = runtime
        self._retries = profile.max_retries
        self._explicit = explicit_classifier or ExplicitPageStatusClassifier()
        self._semaphore = (
            capacity_limiter.semaphore if capacity_limiter is not None else None
        )
        self._model_settings = build_llm_model_settings(profile)
        self._model_settings["max_tokens"] = llm_request_max_output_tokens(
            profile,
            _MAX_OUTPUT_TOKENS,
        )
        self._timeout_seconds = profile.timeout_seconds * max(
            profile.max_retries + 1,
            1,
        )

    async def classify(
        self,
        *,
        posting: JobStatusPostingContext,
        response: WebFetchResponse,
    ) -> JobStatusClassification:
        explicit = self._explicit.classify(posting=posting, response=response)
        if (
            explicit.observed_status != "unknown"
            or not 200 <= response.status_code <= 299
            or explicit.matched_posting_identity is None
        ):
            return explicit

        page_text = _bounded_status_page_text(
            _visible_page_text(response),
            posting=posting,
        )
        if not page_text:
            return explicit

        prompt = render_job_status_classification_prompt(
            {
                "as_of": response.fetched_at.isoformat(),
                "company": _bounded_field(posting.company, 200),
                "external_id": _bounded_field(posting.external_id, 200),
                "matched_identity": _bounded_field(
                    explicit.matched_posting_identity,
                    300,
                ),
                "page_text": page_text,
                "title": _bounded_field(posting.title, 300),
            }
        )
        started_at = perf_counter()
        try:
            result = await self._run(prompt)
        except Exception as error:
            logger.warning(
                "Agent LLM job status fallback failed: raw_posting_id={}, "
                "error_type={}",
                posting.raw_posting_id,
                type(error).__name__,
            )
            return _unknown_from_llm(
                explicit,
                reason_code="LLM_STATUS_UNAVAILABLE",
                limitation="Agent LLM 状态判定不可用，保留 unknown",
                model_name=self._runtime.model_name,
                latency_ms=_elapsed_ms(started_at),
            )

        metadata = _LLMCallMetadata(
            model_name=result.model_name,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            requests=result.usage.requests,
            latency_ms=_elapsed_ms(started_at),
        )
        assessment = result.output
        evidence = _verbatim_excerpt(page_text, assessment.evidence)

        if assessment.status == "unknown":
            return _unknown_from_llm(
                explicit,
                reason_code="LLM_PAGE_STATUS_UNKNOWN",
                limitation="Agent LLM 未发现足够的当前状态证据",
                confidence=assessment.confidence,
                evidence_excerpt=evidence,
                metadata=metadata,
            )
        if assessment.confidence < _MIN_DECISIVE_CONFIDENCE:
            return _unknown_from_llm(
                explicit,
                reason_code="LLM_STATUS_CONFIDENCE_BELOW_THRESHOLD",
                limitation="Agent LLM 置信度未达到正式状态门槛",
                confidence=assessment.confidence,
                evidence_excerpt=evidence,
                metadata=metadata,
            )
        if evidence is None or not _has_status_signal(assessment.status, evidence):
            return _unknown_from_llm(
                explicit,
                reason_code="LLM_STATUS_EVIDENCE_NOT_VERBATIM",
                limitation="Agent LLM 结论缺少可回验的状态原文",
                confidence=assessment.confidence,
                metadata=metadata,
            )

        return JobStatusClassification(
            observed_status=assessment.status,
            evidence_type="page_marker",
            machine_reason_code=f"LLM_PAGE_STATUS_{assessment.status.upper()}",
            matched_marker_ids=("posting-identity", "agent-llm-semantic"),
            matched_posting_identity=explicit.matched_posting_identity,
            evidence_excerpt=evidence,
            confidence=assessment.confidence,
            requires_confirmation=assessment.status in {"inactive", "closed"},
            limitations=(
                ("LLM 关闭类结论需要连续刷新确认",)
                if assessment.status in {"inactive", "closed"}
                else ()
            ),
            llm_model_name=metadata.model_name,
            llm_prompt_version=JOB_STATUS_CLASSIFICATION_PROMPT_VERSION,
            llm_requests=metadata.requests,
            llm_input_tokens=metadata.input_tokens,
            llm_output_tokens=metadata.output_tokens,
            llm_latency_ms=metadata.latency_ms,
        )

    async def _run(self, prompt: str):
        async def invoke():
            async with asyncio.timeout(self._timeout_seconds):
                return await self._runtime.run(
                    output_type=JobStatusLLMAssessment,
                    instructions=JOB_STATUS_CLASSIFICATION_INSTRUCTIONS,
                    prompt=prompt,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )

        if self._semaphore is None:
            return await invoke()
        async with self._semaphore:
            return await invoke()


def _unknown_from_llm(
    explicit: JobStatusClassification,
    *,
    reason_code: str,
    limitation: str,
    confidence: float | None = None,
    evidence_excerpt: str | None = None,
    metadata: _LLMCallMetadata | None = None,
    model_name: str | None = None,
    latency_ms: float | None = None,
) -> JobStatusClassification:
    return JobStatusClassification(
        observed_status="unknown",
        evidence_type="page_marker",
        machine_reason_code=reason_code,
        matched_marker_ids=("posting-identity", "agent-llm-abstain"),
        matched_posting_identity=explicit.matched_posting_identity,
        evidence_excerpt=evidence_excerpt,
        confidence=confidence,
        limitations=tuple(dict.fromkeys((*explicit.limitations, limitation))),
        llm_model_name=metadata.model_name if metadata is not None else model_name,
        llm_prompt_version=JOB_STATUS_CLASSIFICATION_PROMPT_VERSION,
        llm_requests=metadata.requests if metadata is not None else 0,
        llm_input_tokens=metadata.input_tokens if metadata is not None else 0,
        llm_output_tokens=metadata.output_tokens if metadata is not None else 0,
        llm_latency_ms=metadata.latency_ms if metadata is not None else latency_ms,
    )


def _visible_page_text(response: WebFetchResponse) -> str:
    raw_html = response.content.decode("utf-8", errors="replace")
    without_scripts = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    without_tags = _HTML_TAG_RE.sub(" ", without_scripts)
    return _WHITESPACE_RE.sub(" ", unescape(without_tags)).strip()


def _bounded_status_page_text(
    visible_text: str,
    *,
    posting: JobStatusPostingContext,
) -> str:
    if len(visible_text) <= _MAX_PAGE_TEXT_CHARS:
        return visible_text

    windows: list[tuple[int, int]] = []

    def add_window(position: int, radius: int = 220) -> None:
        windows.append(
            (max(0, position - radius), min(len(visible_text), position + radius))
        )

    folded = visible_text.casefold()
    for identity in (posting.title, posting.external_id):
        normalized = _WHITESPACE_RE.sub(" ", identity).strip().casefold()
        if normalized:
            position = folded.find(normalized)
            if position >= 0:
                add_window(position, 300)

    decisive_matches = list(_DECISIVE_CONTEXT_RE.finditer(visible_text))
    selected_matches = [
        *decisive_matches[:9],
        *decisive_matches[-9:],
    ]
    if not decisive_matches:
        generic_matches = list(_STATUS_CONTEXT_RE.finditer(visible_text))
        selected_matches = [*generic_matches[:6], *generic_matches[-6:]]
    for match in selected_matches:
        add_window(match.start())

    windows.extend(((0, 500), (max(0, len(visible_text) - 350), len(visible_text))))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1] + 40:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    chunks: list[str] = []
    used = 0
    for start, end in merged:
        chunk = visible_text[start:end].strip()
        remaining = _MAX_PAGE_TEXT_CHARS - used
        if remaining <= 0:
            break
        chunk = chunk[:remaining]
        if chunk:
            chunks.append(chunk)
            used += len(chunk) + 3
    return " … ".join(chunks)[:_MAX_PAGE_TEXT_CHARS]


def _verbatim_excerpt(page_text: str, evidence: str | None) -> str | None:
    if evidence is None:
        return None
    normalized = _WHITESPACE_RE.sub(" ", evidence).strip()
    if not normalized:
        return None
    position = page_text.casefold().find(normalized.casefold())
    if position < 0:
        return None
    return page_text[position : position + len(normalized)]


def _bounded_field(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    normalized = _WHITESPACE_RE.sub(" ", value).strip()
    return normalized[:limit] or None


def _has_status_signal(status: ObservedJobStatus, evidence: str) -> bool:
    return _STATUS_SIGNAL_BY_RESULT[status].search(evidence) is not None


def _elapsed_ms(started_at: float) -> float:
    return round((perf_counter() - started_at) * 1000, 2)


__all__ = ["AgentLLMPageStatusClassifier", "JobStatusLLMAssessment"]

"""使用紧凑且可恢复的 LLM 流程重新分类 JD 字段和技能类别。

只向模型发送精简的分类 DTO。记录级成功结果会持久化到带版本的 SQLite 缓存中，最终
训练文件和审计 JSONL 文件会在成对原子提交前写入并验证。
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
import copy
from dataclasses import dataclass, field as dataclass_field
from datetime import UTC, datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import random
import re
import sqlite3
import threading
from itertools import zip_longest
from typing import Any
from urllib.parse import urlsplit

from artifex.core.files import atomic_write_text
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.llm.model import (
    build_llm_model_settings,
    detect_llm_backend,
    llm_request_max_output_tokens,
    model_request_capabilities,
)
from artifex.models.enums import SkillCategory


LOGGER = logging.getLogger("reclassify_training_labels")

TASK_TYPE = "jd-field-skill-reclassification"
PROMPT_VERSION = "field-skill-reclassify-v3-compact"
TAXONOMY_VERSION = "skill-category-flat-21-v1"
DEFAULT_BATCH_SIZE = 30
DEFAULT_CONCURRENCY = 200
DEFAULT_MAX_RETRIES = 5
DEFAULT_MAX_OUTPUT_TOKENS = 12000
DEFAULT_MAX_INPUT_TOKENS_PER_BATCH = 10000
DEFAULT_RETRY_BASE_SECONDS = 1.0
DEFAULT_CACHE_FILENAME = "reclassify_training_cache.sqlite3"
MAX_FIELD_EVIDENCE_SEGMENTS = 2
MAX_SKILL_EVIDENCE_SEGMENTS = 2
MAX_FIELD_EVIDENCE_CHARS = 520
MAX_SKILL_EVIDENCE_CHARS = 360
MAX_TITLE_CHARS = 160
MAX_SKILL_NAME_CHARS = 120
_CODE_FENCE = re.compile(
    r"^\s*```(?:json)?\s*(.*?)\s*```\s*$",
    re.IGNORECASE | re.DOTALL,
)
_WHITESPACE = re.compile(r"\s+")

SKILL_CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "software_development": "编程语言、软件开发、框架、库和软件架构",
    "data_ai": "数据库、数据工程、数据分析、商业智能、机器学习和人工智能",
    "digital_tools": "办公软件、ERP、CRM、开发工具及其他专业软件工具",
    "infrastructure_network": "云平台、操作系统、容器、系统运维、网络和通信",
    "cybersecurity_privacy": "网络安全、信息安全、隐私、身份和加密",
    "hardware_automation": "硬件、电子、嵌入式、物联网、机器人、PLC 和自动化控制",
    "science_engineering": "自然科学和机械、土木、化工等工程专业",
    "quantitative_methods": "数学、统计、建模、运筹和定量方法",
    "business_finance": "商业、经济、会计和金融",
    "sales_marketing": "销售、市场、广告、增长和品牌",
    "operations_supply_chain": "生产、采购、物流、供应链和运营",
    "service_customer": "客户服务、客户成功、支持和服务交付",
    "law_policy_compliance": "法律、政策、监管、治理和合规",
    "quality_safety": "质量管理、标准、审计和职业安全",
    "domain_knowledge": "医疗、农业、保险、能源等行业专业知识",
    "design_creative": "UI/UX、工业设计、视觉设计、内容、音频和视频",
    "education_training": "教学、培训、课程设计和辅导",
    "language_communication": "外语、翻译、写作、演讲和表达",
    "interpersonal": "沟通协作、谈判、冲突处理和人际关系",
    "management_leadership": "项目、产品、团队、战略和组织管理",
    "physical_practical": "驾驶、维修、施工、设备操作和其他实践技能",
}
ALLOWED_SKILL_CATEGORIES = tuple(sorted(item.value for item in SkillCategory))
if set(ALLOWED_SKILL_CATEGORIES) != set(SKILL_CATEGORY_DESCRIPTIONS):
    raise RuntimeError("skill category descriptions do not match SkillCategory")


class BatchValidationError(RuntimeError):
    """Raised when a response cannot be safely attributed to records."""

    def __init__(
        self,
        message: str,
        *,
        usage: BatchCallStats | None = None,
        response_received: bool = False,
    ) -> None:
        super().__init__(message)
        self.usage = usage
        self.response_received = response_received


@dataclass(slots=True)
class RecordInput:
    position: int
    line: int
    record_id: str
    record: dict[str, Any]
    assistant: dict[str, Any]
    allowed_fields: tuple[dict[str, str], ...]
    request_item: dict[str, Any]

    @property
    def alias(self) -> str:
        return f"r{self.position}"

    @property
    def allowed_field_codes(self) -> frozenset[str]:
        return frozenset(item["code"] for item in self.allowed_fields)

    @property
    def field_scheme_key(self) -> str:
        return json.dumps(
            self.allowed_fields,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )


@dataclass(frozen=True, slots=True)
class PromptBatch:
    records: tuple[RecordInput, ...]
    system_prompt: str
    estimated_input_tokens: int
    estimated_output_tokens: int


@dataclass(slots=True)
class BatchCallStats:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None


@dataclass(slots=True)
class UsageTotals:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens_seen: bool = False
    cached_tokens_unknown: bool = False
    reasoning_tokens_seen: bool = False
    reasoning_tokens_unknown: bool = False

    def add(self, usage: BatchCallStats | None) -> None:
        if usage is None:
            self.cached_tokens_unknown = True
            self.reasoning_tokens_unknown = True
            return
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        if usage.cached_input_tokens is None:
            self.cached_tokens_unknown = True
        else:
            self.cached_tokens_seen = True
            self.cached_input_tokens += usage.cached_input_tokens
        if usage.reasoning_tokens is None:
            self.reasoning_tokens_unknown = True
        else:
            self.reasoning_tokens_seen = True
            self.reasoning_tokens += usage.reasoning_tokens

    def merge(self, other: UsageTotals) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cached_input_tokens += other.cached_input_tokens
        self.reasoning_tokens += other.reasoning_tokens
        self.cached_tokens_seen |= other.cached_tokens_seen
        self.cached_tokens_unknown |= other.cached_tokens_unknown
        self.reasoning_tokens_seen |= other.reasoning_tokens_seen
        self.reasoning_tokens_unknown |= other.reasoning_tokens_unknown

    def report_cached_tokens(self) -> int | None:
        if self.cached_tokens_seen and not self.cached_tokens_unknown:
            return self.cached_input_tokens
        return None

    def report_reasoning_tokens(self) -> int | None:
        if self.reasoning_tokens_seen and not self.reasoning_tokens_unknown:
            return self.reasoning_tokens
        return None


@dataclass(slots=True)
class ApiMetrics:
    api_calls: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    partial_response_requests: int = 0
    retry_requests: int = 0
    retried_records: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    cached_samples: int = 0
    deduplicated_samples: int = 0
    estimated_tokens_saved: int = 0
    largest_batch_input_tokens: int = 0
    batch_count: int = 0
    usage: UsageTotals = dataclass_field(default_factory=UsageTotals)
    retried_aliases: set[str] = dataclass_field(default_factory=set)
    unexpected_response_ids: set[str] = dataclass_field(default_factory=set)
    duplicate_response_ids: set[str] = dataclass_field(default_factory=set)

    def mark_retry(self, records: Sequence[RecordInput], group_sizes: dict[str, int]) -> None:
        self.retry_requests += 1
        for record in records:
            if record.alias not in self.retried_aliases:
                self.retried_aliases.add(record.alias)
                self.retried_records += group_sizes.get(record.alias, 1)

    def merge(self, other: ApiMetrics) -> None:
        self.api_calls += other.api_calls
        self.successful_requests += other.successful_requests
        self.failed_requests += other.failed_requests
        self.partial_response_requests += other.partial_response_requests
        self.retry_requests += other.retry_requests
        self.retried_records += other.retried_records
        self.cache_hits += other.cache_hits
        self.cache_misses += other.cache_misses
        self.cached_samples += other.cached_samples
        self.deduplicated_samples += other.deduplicated_samples
        self.estimated_tokens_saved += other.estimated_tokens_saved
        self.largest_batch_input_tokens = max(
            self.largest_batch_input_tokens,
            other.largest_batch_input_tokens,
        )
        self.batch_count += other.batch_count
        self.usage.merge(other.usage)
        self.retried_aliases.update(other.retried_aliases)
        self.unexpected_response_ids.update(other.unexpected_response_ids)
        self.duplicate_response_ids.update(other.duplicate_response_ids)


@dataclass(slots=True)
class BatchOutcome:
    classifications: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    failures: dict[str, str] = dataclass_field(default_factory=dict)
    attempts: dict[str, int] = dataclass_field(default_factory=dict)
    metrics: ApiMetrics = dataclass_field(default_factory=ApiMetrics)


@dataclass(frozen=True, slots=True)
class ResponseValidation:
    classifications: dict[str, dict[str, Any]]
    errors: dict[str, str]
    unexpected_ids: tuple[str, ...]
    duplicate_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OutputValidation:
    errors: tuple[dict[str, Any], ...]
    missing_record_ids: tuple[str, ...]
    unexpected_record_ids: tuple[str, ...]
    duplicate_record_ids: tuple[str, ...]


class TokenEstimator:
    """Small interface used for conservative batch sizing."""

    name = "conservative_chars_per_3"

    def count(self, value: str) -> int:
        return max(1, math.ceil(len(value) / 3)) if value else 0


class HuggingFaceTokenEstimator(TokenEstimator):
    def __init__(self, tokenizer: Any, name: str) -> None:
        self._tokenizer = tokenizer
        self.name = f"transformers:{name}"

    def count(self, value: str) -> int:
        if not value:
            return 0
        return len(self._tokenizer.encode(value, add_special_tokens=False))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reclassify field and skill categories with an LLM."
    )
    parser.add_argument("source", type=Path, help="Cleaned audit JSONL source")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory; defaults to the source directory.",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument(
        "--retry-base-seconds",
        type=float,
        default=DEFAULT_RETRY_BASE_SECONDS,
    )
    parser.add_argument(
        "--max-input-tokens-per-batch",
        type=int,
        default=DEFAULT_MAX_INPUT_TOKENS_PER_BATCH,
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=DEFAULT_MAX_OUTPUT_TOKENS,
    )
    parser.add_argument(
        "--tokenizer",
        help="Optional local/Hugging Face tokenizer used for batch estimates.",
    )
    parser.add_argument(
        "--tokenizer-local-files-only",
        action="store_true",
        help="Do not download an optional tokenizer.",
    )
    parser.add_argument(
        "--cache-path",
        type=Path,
        default=None,
        help="SQLite classification cache; defaults beside the source.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable the persistent classification cache.",
    )
    parser.add_argument("--request-timeout", type=float, default=180.0)
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    return parser.parse_args()


def normalize_prompt_text(value: str, limit: int) -> str:
    return _WHITESPACE.sub(" ", value).strip()[:limit]


def parse_user_payload(content: str) -> dict[str, Any]:
    start = content.find("{")
    if start < 0:
        raise ValueError("user content does not contain a JSON payload")
    payload = json.loads(content[start:])
    if not isinstance(payload, dict):
        raise ValueError("user JSON payload must be an object")
    return payload


def segment_texts(payload: dict[str, Any]) -> dict[str, str]:
    job_posting = payload.get("job_posting")
    if not isinstance(job_posting, dict):
        raise ValueError("payload.job_posting must be an object")
    segments = job_posting.get("segments")
    if not isinstance(segments, list):
        raise ValueError("payload.job_posting.segments must be a list")
    result: dict[str, str] = {}
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("segment must be an object")
        segment_id = segment.get("segment_id")
        text = segment.get("text")
        if not isinstance(segment_id, str) or not segment_id.strip():
            raise ValueError("segment_id must be a non-empty string")
        if not isinstance(text, str):
            raise ValueError("segment text must be a string")
        if segment_id in result:
            raise ValueError(f"duplicate segment_id: {segment_id}")
        result[segment_id] = text
    return result


def compact_evidence(
    segment_ids: Any,
    segments: dict[str, str],
    *,
    max_segments: int,
    max_chars: int,
) -> str:
    if segment_ids is None:
        return ""
    if not isinstance(segment_ids, list):
        raise ValueError("evidence_segment_ids must be a list")
    pieces: list[str] = []
    remaining = max_chars
    for segment_id in segment_ids[:max_segments]:
        if not isinstance(segment_id, str) or segment_id not in segments:
            continue
        text = normalize_prompt_text(segments[segment_id], remaining)
        if not text:
            continue
        pieces.append(text)
        remaining -= len(text)
        if remaining <= 0:
            break
    return " | ".join(pieces)


def load_records(source: Path) -> tuple[list[RecordInput], list[dict[str, Any]]]:
    records: list[RecordInput] = []
    errors: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with source.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            try:
                record = json.loads(raw_line)
                if not isinstance(record, dict):
                    raise ValueError("top-level record must be an object")
                metadata = record.get("metadata")
                if not isinstance(metadata, dict):
                    raise ValueError("metadata is required")
                record_id = metadata.get("record_id")
                if not isinstance(record_id, str) or not record_id.strip():
                    raise ValueError("metadata.record_id must be non-empty")
                if record_id in seen_ids:
                    raise ValueError(f"duplicate record_id: {record_id}")
                seen_ids.add(record_id)

                messages = record.get("messages")
                if not isinstance(messages, list) or len(messages) != 3:
                    raise ValueError("messages must contain exactly three entries")
                if any(not isinstance(message, dict) for message in messages):
                    raise ValueError("each message must be an object")
                if [message.get("role") for message in messages] != [
                    "system",
                    "user",
                    "assistant",
                ]:
                    raise ValueError("messages roles must be system/user/assistant")
                if any(not isinstance(message.get("content"), str) for message in messages):
                    raise ValueError("all message content values must be strings")

                payload = parse_user_payload(messages[1]["content"])
                fields = payload.get("available_fields")
                if not isinstance(fields, list) or not fields:
                    raise ValueError("available_fields must be a non-empty list")
                allowed_fields: list[dict[str, str]] = []
                field_codes: set[str] = set()
                for raw_field in fields:
                    if not isinstance(raw_field, dict):
                        raise ValueError("available_fields entries must be objects")
                    code = raw_field.get("code")
                    if not isinstance(code, str) or not code.strip():
                        raise ValueError("available_fields entries need a non-empty code")
                    if code in field_codes:
                        raise ValueError(f"duplicate available field code: {code}")
                    field_codes.add(code)
                    allowed_fields.append(
                        {
                            "code": code,
                            "display_name": normalize_prompt_text(
                                str(raw_field.get("display_name") or ""), 80
                            ),
                            "description": normalize_prompt_text(
                                str(raw_field.get("description") or ""), 240
                            ),
                        }
                    )
                allowed_fields.sort(key=lambda item: item["code"])

                segments = segment_texts(payload)
                assistant = json.loads(messages[2]["content"])
                if not isinstance(assistant, dict):
                    raise ValueError("assistant JSON must be an object")
                skills = assistant.get("skills")
                if not isinstance(skills, list):
                    raise ValueError("assistant skills must be a list")
                job_posting = payload.get("job_posting")
                if not isinstance(job_posting, dict):
                    raise ValueError("payload.job_posting must be an object")
                title = normalize_prompt_text(
                    str(job_posting.get("normalized_title") or ""),
                    MAX_TITLE_CHARS,
                )

                compact_skills: list[dict[str, str]] = []
                for index, skill in enumerate(skills):
                    if not isinstance(skill, dict):
                        raise ValueError(f"skills[{index}] must be an object")
                    name = skill.get("name")
                    if not isinstance(name, str) or not name.strip():
                        raise ValueError(f"skills[{index}].name must be non-empty")
                    compact_skill = {
                        "n": normalize_prompt_text(name, MAX_SKILL_NAME_CHARS),
                    }
                    evidence = compact_evidence(
                        skill.get("evidence_segment_ids", []),
                        segments,
                        max_segments=MAX_SKILL_EVIDENCE_SEGMENTS,
                        max_chars=MAX_SKILL_EVIDENCE_CHARS,
                    )
                    if evidence:
                        compact_skill["e"] = evidence
                    compact_skills.append(compact_skill)

                request_item: dict[str, Any] = {
                    "id": f"r{len(records)}",
                    "t": title,
                    "s": compact_skills,
                }
                field_evidence = compact_evidence(
                    assistant.get("field_evidence_segment_ids", []),
                    segments,
                    max_segments=MAX_FIELD_EVIDENCE_SEGMENTS,
                    max_chars=MAX_FIELD_EVIDENCE_CHARS,
                )
                if not field_evidence and "seg_title" in segments:
                    field_evidence = normalize_prompt_text(
                        segments["seg_title"], MAX_FIELD_EVIDENCE_CHARS
                    )
                if field_evidence:
                    request_item["f"] = field_evidence

                records.append(
                    RecordInput(
                        position=len(records),
                        line=line_number,
                        record_id=record_id,
                        record=record,
                        assistant=assistant,
                        allowed_fields=tuple(allowed_fields),
                        request_item=request_item,
                    )
                )
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                errors.append({"line": line_number, "error": str(error)})
    return records, errors


def system_prompt(allowed_fields: Sequence[dict[str, str]]) -> str:
    field_scheme = [
        [item["code"], item["display_name"], item["description"]]
        for item in allowed_fields
    ]
    skill_scheme = [
        [code, SKILL_CATEGORY_DESCRIPTIONS[code]]
        for code in ALLOWED_SKILL_CATEGORIES
    ]
    schemes = json.dumps(
        {"F": field_scheme, "K": skill_scheme},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (
        f"ARTIFEX {PROMPT_VERSION}。只根据岗位标题 t、岗位证据 f、技能名称 n 和技能证据 e "
        "判断岗位 field 与技能 categories。F 是岗位 field 目录，K 是技能 category 目录，"
        "两个命名空间完全独立。\n"
        "field 必须等于 F 中某个 code；categories 必须是 K 中的 code，顺序必须与输入 s 完全一致。"
        "不要把 F 的 code 当作 category，也不要把 K 的 code 当作 field。不要改写、增删或排序技能。"
        "每个输入 id 必须且只能返回一次；不要输出解释、Markdown、证据、定义或思考过程。\n"
        "固定目录（F=[code,名称,说明]，K=[code,说明]）："
        f"{schemes}\n"
        '只输出：{"items":[{"id":"r0","field":"F_code","categories":["K_code"]}]}。'
    )


def request_payload(batch: Sequence[RecordInput]) -> dict[str, Any]:
    if not batch:
        raise ValueError("batch must not be empty")
    return {"records": [record.request_item for record in batch]}


def normalize_skill_categories(value: Any, expected_count: int) -> list[str]:
    if isinstance(value, list):
        categories = value
    elif isinstance(value, dict):
        normalized: dict[int, Any] = {}
        for raw_index, category in value.items():
            if isinstance(raw_index, bool):
                raise BatchValidationError("skill index cannot be boolean")
            try:
                index = int(raw_index)
            except (TypeError, ValueError) as error:
                raise BatchValidationError(f"invalid skill index: {raw_index!r}") from error
            if str(index) != str(raw_index):
                raise BatchValidationError(f"invalid skill index: {raw_index!r}")
            if index in normalized:
                raise BatchValidationError(f"duplicate skill index: {index}")
            normalized[index] = category
        if set(normalized) != set(range(expected_count)):
            raise BatchValidationError("skill indices are incomplete")
        categories = [normalized[index] for index in range(expected_count)]
    else:
        raise BatchValidationError("categories must be a list")

    if len(categories) != expected_count:
        raise BatchValidationError(
            f"returned {len(categories)} categories; expected {expected_count}"
        )
    if any(category not in ALLOWED_SKILL_CATEGORIES for category in categories):
        raise BatchValidationError("skill category outside current taxonomy")
    return [str(category) for category in categories]


def validate_classification(
    record: RecordInput,
    field: Any,
    categories: Any,
) -> dict[str, Any]:
    if not isinstance(field, str) or field not in record.allowed_field_codes:
        raise BatchValidationError(f"field outside record scheme: {field!r}")
    return {
        "field": field,
        "skill_categories": normalize_skill_categories(
            categories,
            len(record.assistant.get("skills", [])),
        ),
    }


def parse_response_content(content: str | None) -> dict[str, Any]:
    if not content or not content.strip():
        raise BatchValidationError("empty response content")
    stripped = content.strip()
    fence_match = _CODE_FENCE.match(stripped)
    cleaned = fence_match.group(1).strip() if fence_match else stripped
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError as error:
        raise BatchValidationError(f"response is not valid JSON: {error}") from error
    if not isinstance(result, dict):
        raise BatchValidationError("response root must be an object")
    return result


def validate_response_items(
    response: dict[str, Any],
    batch: Sequence[RecordInput],
) -> ResponseValidation:
    items = response.get("items")
    if not isinstance(items, list) or not items:
        raise BatchValidationError("response.items must be a non-empty list")
    expected_aliases = {record.alias for record in batch}
    records_by_alias = {record.alias: record for record in batch}
    items_by_alias: dict[str, dict[str, Any]] = {}
    duplicate_ids: set[str] = set()
    unexpected_ids: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            unexpected_ids.add("<invalid-item>")
            continue
        alias = item["id"]
        if alias not in expected_aliases:
            unexpected_ids.add(alias)
            continue
        if alias in items_by_alias:
            duplicate_ids.add(alias)
        else:
            items_by_alias[alias] = item

    classifications: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    for alias, record in records_by_alias.items():
        if alias in duplicate_ids:
            errors[alias] = "duplicate response id"
            continue
        item = items_by_alias.get(alias)
        if item is None:
            errors[alias] = "response is missing record id"
            continue
        field_value = item.get("field", item.get("job_field"))
        categories = item.get("categories")
        if categories is None:
            categories = item.get("skill_categories")
        if categories is None:
            legacy_skills = item.get("skills")
            if isinstance(legacy_skills, list) and all(
                isinstance(skill, dict) for skill in legacy_skills
            ):
                categories = {
                    skill.get("index"): skill.get("category")
                    for skill in legacy_skills
                }
        try:
            classifications[alias] = validate_classification(
                record,
                field_value,
                categories,
            )
        except BatchValidationError as error:
            errors[alias] = str(error)

    if not classifications and len(batch) > 1:
        raise BatchValidationError("response contains no usable record classifications")
    return ResponseValidation(
        classifications=classifications,
        errors=errors,
        unexpected_ids=tuple(sorted(unexpected_ids)),
        duplicate_ids=tuple(sorted(duplicate_ids)),
    )


def retryable_error(error: Exception) -> bool:
    if isinstance(error, BatchValidationError):
        return True
    status_code = getattr(error, "status_code", None)
    if status_code is not None:
        try:
            return int(status_code) in {408, 409, 429, 500, 502, 503, 504}
        except (TypeError, ValueError):
            return False
    if isinstance(error, (TimeoutError, OSError)):
        return True
    module = type(error).__module__
    return module.startswith(("httpx", "openai"))


def usage_from_response(response: Any) -> BatchCallStats:
    usage = getattr(response, "usage", None)
    if usage is None:
        return BatchCallStats()

    def integer(value: Any) -> int | None:
        return int(value) if isinstance(value, (int, float)) else None

    input_tokens = integer(
        getattr(usage, "prompt_tokens", getattr(usage, "input_tokens", 0))
    ) or 0
    output_tokens = integer(
        getattr(usage, "completion_tokens", getattr(usage, "output_tokens", 0))
    ) or 0
    details = getattr(usage, "prompt_tokens_details", None)
    cached_input_tokens = integer(getattr(details, "cached_tokens", None))
    if cached_input_tokens is None:
        cached_input_tokens = integer(getattr(usage, "prompt_cache_hit_tokens", None))
    completion_details = getattr(usage, "completion_tokens_details", None)
    reasoning_tokens = integer(getattr(completion_details, "reasoning_tokens", None))
    if reasoning_tokens is None:
        reasoning_tokens = integer(getattr(usage, "reasoning_tokens", None))
    return BatchCallStats(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached_input_tokens,
        reasoning_tokens=reasoning_tokens,
    )


async def call_batch_once(
    client: Any,
    batch: Sequence[RecordInput],
    semaphore: asyncio.Semaphore,
    *,
    system_content: str,
    max_output_tokens: int,
    model_name: str,
    request_options: Mapping[str, Any] | None = None,
) -> tuple[ResponseValidation, BatchCallStats]:
    prompt = json.dumps(
        request_payload(batch),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    try:
        async with semaphore:
            options = dict(request_options or {})
            max_tokens_parameter = options.pop(
                "__artifex_max_tokens_parameter",
                "max_tokens",
            )
            options[max_tokens_parameter] = max_output_tokens
            response = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_content},
                    {"role": "user", "content": prompt},
                ],
                **options,
            )
    except Exception:
        raise

    usage = usage_from_response(response)
    try:
        choices = getattr(response, "choices", None)
        if not choices:
            raise BatchValidationError("response.choices is empty")
        choice = choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise BatchValidationError("response finish_reason=length")
        parsed = parse_response_content(getattr(choice.message, "content", None))
        validation = validate_response_items(parsed, batch)
    except BatchValidationError as error:
        error.usage = usage
        error.response_received = True
        raise
    return validation, usage


def cache_material(
    record: RecordInput,
    *,
    model_name: str,
    base_url: str,
) -> str:
    input_item = dict(record.request_item)
    input_item.pop("id", None)
    value = {
        "task_type": TASK_TYPE,
        "model": model_name,
        "base_url": base_url,
        "prompt_version": PROMPT_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "field_scheme": record.allowed_fields,
        "input": input_item,
    }
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


class ClassificationCache:
    """Versioned SQLite cache safe for repeated single-process runs."""

    def __init__(self, path: Path) -> None:
        self.path = path.expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(str(self.path), timeout=30)
        self._connection.execute("PRAGMA busy_timeout = 30000")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS classification_cache (
                cache_key TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                model_name TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                taxonomy_version TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._connection.commit()

    def get_many(self, keys: Iterable[str]) -> dict[str, dict[str, Any]]:
        key_list = list(dict.fromkeys(keys))
        result: dict[str, dict[str, Any]] = {}
        with self._lock:
            for start in range(0, len(key_list), 500):
                chunk = key_list[start : start + 500]
                if not chunk:
                    continue
                placeholders = ",".join("?" for _ in chunk)
                rows = self._connection.execute(
                    f"SELECT cache_key, result_json FROM classification_cache "
                    f"WHERE cache_key IN ({placeholders})",
                    chunk,
                ).fetchall()
                for cache_key, result_json in rows:
                    try:
                        value = json.loads(result_json)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(value, dict):
                        result[str(cache_key)] = value
        return result

    def put_many(
        self,
        values: dict[str, dict[str, Any]],
        *,
        model_name: str,
    ) -> None:
        if not values:
            return
        now = datetime.now(UTC).isoformat()
        rows = [
            (
                cache_key,
                TASK_TYPE,
                model_name,
                PROMPT_VERSION,
                TAXONOMY_VERSION,
                json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                now,
            )
            for cache_key, value in values.items()
        ]
        with self._lock:
            self._connection.executemany(
                """
                INSERT INTO classification_cache (
                    cache_key, task_type, model_name, prompt_version,
                    taxonomy_version, result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    result_json=excluded.result_json,
                    created_at=excluded.created_at
                """,
                rows,
            )
            self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()


def load_token_estimator(
    tokenizer_name: str | None,
    *,
    local_files_only: bool,
) -> TokenEstimator:
    if not tokenizer_name:
        return TokenEstimator()
    try:
        from transformers import AutoTokenizer
    except ImportError as error:
        raise RuntimeError(
            "--tokenizer requires transformers; omit it to use conservative estimation"
        ) from error
    tokenizer = AutoTokenizer.from_pretrained(
        tokenizer_name,
        local_files_only=local_files_only,
    )
    return HuggingFaceTokenEstimator(tokenizer, tokenizer_name)


def estimate_batch_input_tokens(
    batch: Sequence[RecordInput],
    system_content: str,
    estimator: TokenEstimator,
) -> int:
    user_content = json.dumps(
        request_payload(batch),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return estimator.count(system_content) + estimator.count(user_content) + 64


def estimate_batch_output_tokens(
    batch: Sequence[RecordInput],
    estimator: TokenEstimator,
) -> int:
    placeholder = {
        "items": [
            {
                "id": record.alias,
                "field": max(record.allowed_field_codes, key=len, default="field"),
                "categories": [
                    max(ALLOWED_SKILL_CATEGORIES, key=len)
                    for _ in record.assistant.get("skills", [])
                ],
            }
            for record in batch
        ]
    }
    return max(
        256,
        estimator.count(
            json.dumps(placeholder, ensure_ascii=False, separators=(",", ":"))
        )
        + 64,
    )


def build_batches(
    records: Sequence[RecordInput],
    batch_size: int,
    *,
    max_input_tokens_per_batch: int = DEFAULT_MAX_INPUT_TOKENS_PER_BATCH,
    estimator: TokenEstimator | None = None,
) -> list[PromptBatch]:
    if batch_size < 1 or max_input_tokens_per_batch < 1:
        raise ValueError("batch_size and max_input_tokens_per_batch must be positive")
    estimator = estimator or TokenEstimator()
    groups: dict[str, list[RecordInput]] = defaultdict(list)
    for record in records:
        groups[record.field_scheme_key].append(record)

    batches: list[PromptBatch] = []
    for group in groups.values():
        system_content = system_prompt(group[0].allowed_fields)
        current: list[RecordInput] = []
        for record in group:
            candidate = [*current, record]
            candidate_tokens = estimate_batch_input_tokens(
                candidate,
                system_content,
                estimator,
            )
            if current and (
                len(candidate) > batch_size
                or candidate_tokens > max_input_tokens_per_batch
            ):
                batches.append(
                    PromptBatch(
                        records=tuple(current),
                        system_prompt=system_content,
                        estimated_input_tokens=estimate_batch_input_tokens(
                            current,
                            system_content,
                            estimator,
                        ),
                        estimated_output_tokens=estimate_batch_output_tokens(
                            current,
                            estimator,
                        ),
                    )
                )
                current = [record]
            else:
                current = candidate
        if current:
            batches.append(
                PromptBatch(
                    records=tuple(current),
                    system_prompt=system_content,
                    estimated_input_tokens=estimate_batch_input_tokens(
                        current,
                        system_content,
                        estimator,
                    ),
                    estimated_output_tokens=estimate_batch_output_tokens(
                        current,
                        estimator,
                    ),
                )
            )
    return batches


async def process_batch(
    client: Any,
    batch: PromptBatch,
    semaphore: asyncio.Semaphore,
    *,
    max_retries: int,
    retry_base_seconds: float,
    max_output_tokens: int,
    cache: ClassificationCache | None,
    cache_keys: dict[str, str],
    group_sizes: dict[str, int],
    model_name: str,
    request_options: Mapping[str, Any] | None = None,
    configured_max_output_tokens: bool = False,
) -> BatchOutcome:
    outcome = BatchOutcome()
    attempts: dict[str, int] = defaultdict(int)
    max_attempts = max_retries + 1
    max_split_depth = max(0, math.ceil(math.log2(max(len(batch.records), 1))))

    async def resolve(
        pending: Sequence[RecordInput],
        split_depth: int,
    ) -> None:
        eligible = [
            record for record in pending if attempts[record.alias] < max_attempts
        ]
        exhausted = [
            record for record in pending if attempts[record.alias] >= max_attempts
        ]
        for record in exhausted:
            outcome.failures.setdefault(
                record.alias,
                "maximum record attempts exceeded",
            )
        if not eligible:
            return

        for record in eligible:
            attempts[record.alias] += 1
        is_retry = any(attempts[record.alias] > 1 for record in eligible)
        if is_retry:
            outcome.metrics.mark_retry(eligible, group_sizes)
            retry_number = max(attempts[record.alias] for record in eligible) - 1
            delay = min(
                30.0,
                retry_base_seconds * (2 ** max(retry_number - 1, 0))
                + random.random() * retry_base_seconds,
            )
            if delay > 0:
                await asyncio.sleep(delay)

        requested_output_tokens = (
            max_output_tokens
            if configured_max_output_tokens
            else min(max_output_tokens, max(256, batch.estimated_output_tokens))
        )
        try:
            validation, usage = await call_batch_once(
                client,
                eligible,
                semaphore,
                system_content=batch.system_prompt,
                max_output_tokens=requested_output_tokens,
                model_name=model_name,
                request_options=request_options,
            )
        except Exception as error:
            outcome.metrics.api_calls += 1
            outcome.metrics.failed_requests += 1
            if isinstance(error, BatchValidationError):
                outcome.metrics.usage.add(error.usage)
            if not retryable_error(error):
                for record in eligible:
                    outcome.failures.setdefault(record.alias, str(error))
                return
            if isinstance(error, BatchValidationError) and len(eligible) > 1 and (
                split_depth < max_split_depth
            ):
                midpoint = len(eligible) // 2
                LOGGER.warning(
                    "splitting structurally invalid batch size=%d depth=%d: %s",
                    len(eligible),
                    split_depth,
                    error,
                )
                await asyncio.gather(
                    resolve(eligible[:midpoint], split_depth + 1),
                    resolve(eligible[midpoint:], split_depth + 1),
                )
                return
            await resolve(eligible, split_depth)
            return

        outcome.metrics.api_calls += 1
        outcome.metrics.successful_requests += 1
        outcome.metrics.usage.add(usage)
        if validation.errors:
            outcome.metrics.partial_response_requests += 1
        outcome.metrics.unexpected_response_ids.update(validation.unexpected_ids)
        outcome.metrics.duplicate_response_ids.update(validation.duplicate_ids)

        if validation.classifications:
            outcome.classifications.update(validation.classifications)
            if cache is not None:
                cache.put_many(
                    {
                        cache_keys[alias]: classification
                        for alias, classification in validation.classifications.items()
                    },
                    model_name=model_name,
                )
        if not validation.errors:
            return

        failed_records = [
            record
            for record in eligible
            if record.alias in validation.errors
        ]
        for record in failed_records:
            if attempts[record.alias] >= max_attempts:
                outcome.failures.setdefault(
                    record.alias,
                    validation.errors[record.alias],
                )
        await resolve(
            [
                record
                for record in failed_records
                if attempts[record.alias] < max_attempts
            ],
            split_depth,
        )

    await resolve(batch.records, 0)
    outcome.attempts = dict(attempts)
    outcome.metrics.batch_count = 1
    outcome.metrics.largest_batch_input_tokens = batch.estimated_input_tokens
    return outcome


async def _run_api_with_client(
    client: Any,
    records: Sequence[RecordInput],
    *,
    concurrency: int,
    batch_size: int,
    max_retries: int,
    retry_base_seconds: float,
    max_output_tokens: int,
    max_input_tokens_per_batch: int,
    estimator: TokenEstimator,
    cache: ClassificationCache | None,
    model_name: str,
    base_url: str,
    request_options: Mapping[str, Any] | None = None,
    configured_max_output_tokens: bool = False,
) -> "RunResult":
    grouped: dict[str, list[RecordInput]] = defaultdict(list)
    cache_keys: dict[str, str] = {}
    for record in records:
        key = cache_material(
            record,
            model_name=model_name,
            base_url=base_url,
        )
        cache_keys[record.alias] = key
        grouped[key].append(record)

    metrics = ApiMetrics()
    classifications: dict[str, dict[str, Any]] = {}
    representatives: list[RecordInput] = []
    representative_groups: dict[str, list[RecordInput]] = {}
    cached_values = cache.get_many(grouped) if cache is not None else {}
    for key, group in grouped.items():
        representative = group[0]
        cached = cached_values.get(key)
        cached_classification: dict[str, Any] | None = None
        if cached is not None:
            try:
                cached_classification = validate_classification(
                    representative,
                    cached.get("field"),
                    cached.get("skill_categories"),
                )
            except BatchValidationError:
                cached_classification = None
        if cached_classification is not None:
            for record in group:
                classifications[record.record_id] = copy.deepcopy(cached_classification)
            metrics.cache_hits += len(group)
            metrics.cached_samples += len(group)
            metrics.estimated_tokens_saved += estimate_batch_input_tokens(
                [representative],
                system_prompt(representative.allowed_fields),
                estimator,
            ) * len(group)
            continue

        metrics.cache_misses += len(group)
        representatives.append(representative)
        representative_groups[representative.alias] = group
        if len(group) > 1:
            metrics.deduplicated_samples += len(group) - 1
            metrics.estimated_tokens_saved += estimate_batch_input_tokens(
                [representative],
                system_prompt(representative.allowed_fields),
                estimator,
            ) * (len(group) - 1)

    batches = build_batches(
        representatives,
        batch_size,
        max_input_tokens_per_batch=max_input_tokens_per_batch,
        estimator=estimator,
    )
    initial_batch_count = len(batches)
    if batches:
        metrics.largest_batch_input_tokens = max(
            batch.estimated_input_tokens for batch in batches
        )

    if batches:
        queue: asyncio.Queue[PromptBatch] = asyncio.Queue()
        for batch in batches:
            queue.put_nowait(batch)
        outcomes: list[BatchOutcome] = []
        semaphore = asyncio.Semaphore(concurrency)
        group_sizes = {
            alias: len(group) for alias, group in representative_groups.items()
        }

        async def worker() -> None:
            while True:
                try:
                    batch = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    outcomes.append(
                        await process_batch(
                            client,
                            batch,
                            semaphore,
                            max_retries=max_retries,
                            retry_base_seconds=retry_base_seconds,
                            max_output_tokens=max_output_tokens,
                            cache=cache,
                            cache_keys=cache_keys,
                            group_sizes=group_sizes,
                            model_name=model_name,
                            request_options=request_options,
                            configured_max_output_tokens=configured_max_output_tokens,
                        )
                    )
                finally:
                    queue.task_done()

        worker_count = min(concurrency, len(batches))
        await asyncio.gather(*(worker() for _ in range(worker_count)))
        for outcome in outcomes:
            metrics.merge(outcome.metrics)
            for alias, value in outcome.classifications.items():
                group = representative_groups[alias]
                for record in group:
                    classifications[record.record_id] = copy.deepcopy(value)

        failures: list[dict[str, Any]] = []
        for outcome in outcomes:
            for alias, error in outcome.failures.items():
                for record in representative_groups[alias]:
                    failures.append(
                        {
                            "line": record.line,
                            "record_id": record.record_id,
                            "attempts": outcome.attempts.get(alias, 0),
                            "error": error,
                        }
                    )
        metrics.batch_count = initial_batch_count
    else:
        failures = []
        metrics.batch_count = 0

    return RunResult(
        classifications=classifications,
        failures=failures,
        metrics=metrics,
    )


@dataclass(slots=True)
class RunResult:
    classifications: dict[str, dict[str, Any]]
    failures: list[dict[str, Any]]
    metrics: ApiMetrics


def _profile_request_options(
    profile: LLMProfileSettings | None,
) -> dict[str, Any]:
    """Project configured generation controls for the direct SDK call path."""
    if profile is None:
        return {
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "extra_body": {"thinking": {"type": "disabled"}},
        }
    settings = build_llm_model_settings(profile)
    settings.pop("max_tokens", None)
    settings.pop("max_completion_tokens", None)
    options: dict[str, Any] = {}
    for key in (
        "frequency_penalty",
        "logit_bias",
        "logprobs",
        "n",
        "parallel_tool_calls",
        "presence_penalty",
        "reasoning_effort",
        "response_format",
        "seed",
        "service_tier",
        "stop",
        "temperature",
        "top_logprobs",
        "top_p",
        "user",
    ):
        if key in settings:
            options[key] = settings.pop(key)
    extra_body = settings.pop("extra_body", {})
    if not isinstance(extra_body, dict):
        raise TypeError("LLM profile extra_body must be an object")
    thinking = settings.pop("thinking", None)
    if thinking is not None:
        extra_body["thinking"] = thinking
    if settings:
        extra_body.update(settings)
    if extra_body:
        options["extra_body"] = extra_body
    options.setdefault("response_format", {"type": "json_object"})
    options["__artifex_max_tokens_parameter"] = model_request_capabilities(
        detect_llm_backend(profile.base_url),
        profile.model,
        endpoint_hostname=urlsplit(profile.base_url).hostname,
    ).max_tokens_parameter
    return options


async def run_api(
    records: Sequence[RecordInput],
    *,
    concurrency: int,
    batch_size: int,
    max_retries: int,
    max_output_tokens: int,
    retry_base_seconds: float = DEFAULT_RETRY_BASE_SECONDS,
    max_input_tokens_per_batch: int = DEFAULT_MAX_INPUT_TOKENS_PER_BATCH,
    estimator: TokenEstimator | None = None,
    cache: ClassificationCache | None = None,
    model_name: str | None = None,
    base_url: str | None = None,
    profile: LLMProfileSettings | None = None,
    request_timeout: float = 180.0,
    client: Any | None = None,
) -> RunResult:
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    if max_input_tokens_per_batch < 1:
        raise ValueError("max_input_tokens_per_batch must be positive")
    estimator = estimator or TokenEstimator()

    resolved_profile = profile
    if client is None:
        resolved_profile = profile or Settings().llm_profile("offline_training_relabel")

    effective_max_retries = (
        resolved_profile.max_retries if resolved_profile is not None else max_retries
    )
    effective_max_output_tokens = (
        llm_request_max_output_tokens(resolved_profile, max_output_tokens)
        if resolved_profile is not None
        else max_output_tokens
    )
    configured_max_output_tokens = (
        resolved_profile is not None
        and resolved_profile.request_max_output_tokens is not None
    )
    if effective_max_retries < 0:
        raise ValueError("max_retries must be non-negative")
    if effective_max_output_tokens <= 0:
        raise ValueError("max_output_tokens must be positive")
    request_options = _profile_request_options(resolved_profile)

    if client is not None:
        effective_model = (
            resolved_profile.model
            if resolved_profile is not None
            else model_name or "test-model"
        )
        effective_base_url = (
            resolved_profile.base_url
            if resolved_profile is not None
            else (base_url or "https://llm.test/v1").rstrip("/")
        )
        return await _run_api_with_client(
            client,
            records,
            concurrency=concurrency,
            batch_size=batch_size,
            max_retries=effective_max_retries,
            retry_base_seconds=retry_base_seconds,
            max_output_tokens=effective_max_output_tokens,
            max_input_tokens_per_batch=max_input_tokens_per_batch,
            estimator=estimator,
            cache=cache,
            model_name=effective_model,
            base_url=effective_base_url,
            request_options=request_options,
            configured_max_output_tokens=configured_max_output_tokens,
        )

    try:
        from openai import AsyncOpenAI
        import httpx
    except ImportError as error:
        raise RuntimeError(
            "LLM execution requires openai and httpx; run with `uv run --with openai`."
        ) from error

    assert resolved_profile is not None
    effective_model = resolved_profile.model
    effective_base_url = resolved_profile.base_url
    api_key = resolved_profile.api_key.get_secret_value()
    limits = httpx.Limits(
        max_connections=concurrency + 20,
        max_keepalive_connections=concurrency + 20,
    )
    timeout = httpx.Timeout(
        resolved_profile.timeout_seconds
        if resolved_profile is not None
        else request_timeout,
        connect=30.0,
    )
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as http_client:
        api_client = AsyncOpenAI(
            api_key=api_key,
            base_url=effective_base_url,
            http_client=http_client,
            max_retries=0,
            default_headers=resolved_profile.headers or None,
        )
        LOGGER.info(
            "starting model=%s base_url=%s batch_size=%d concurrency=%d",
            effective_model,
            effective_base_url,
            batch_size,
            concurrency,
        )
        return await _run_api_with_client(
            api_client,
            records,
            concurrency=concurrency,
            batch_size=batch_size,
            max_retries=effective_max_retries,
            retry_base_seconds=retry_base_seconds,
            max_output_tokens=effective_max_output_tokens,
            max_input_tokens_per_batch=max_input_tokens_per_batch,
            estimator=estimator,
            cache=cache,
            model_name=effective_model,
            base_url=effective_base_url,
            request_options=request_options,
            configured_max_output_tokens=configured_max_output_tokens,
        )


def apply_classification(
    record: RecordInput,
    classification: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    audit_record = copy.deepcopy(record.record)
    messages = audit_record["messages"]
    assistant = json.loads(messages[2]["content"])
    assistant["field"] = classification["field"]
    categories = classification["skill_categories"]
    if len(categories) != len(assistant["skills"]):
        raise ValueError(f"{record.record_id} skill category count changed")
    for index, category in enumerate(categories):
        assistant["skills"][index]["category"] = category
    messages[2]["content"] = json.dumps(assistant, ensure_ascii=False)
    return {"messages": messages}, audit_record


def output_temp_paths(training_path: Path, audit_path: Path) -> tuple[Path, Path]:
    return (
        training_path.with_suffix(training_path.suffix + ".tmp"),
        audit_path.with_suffix(audit_path.suffix + ".tmp"),
    )


def write_outputs_temp(
    records: Sequence[RecordInput],
    classifications: dict[str, dict[str, Any]],
    training_tmp: Path,
    audit_tmp: Path,
) -> None:
    training_tmp.unlink(missing_ok=True)
    audit_tmp.unlink(missing_ok=True)
    try:
        with training_tmp.open("w", encoding="utf-8", newline="\n") as training_handle, audit_tmp.open(
            "w", encoding="utf-8", newline="\n"
        ) as audit_handle:
            for record in records:
                classification = classifications[record.record_id]
                training, audit = apply_classification(record, classification)
                training_handle.write(json.dumps(training, ensure_ascii=False) + "\n")
                audit_handle.write(json.dumps(audit, ensure_ascii=False) + "\n")
    except Exception:
        training_tmp.unlink(missing_ok=True)
        audit_tmp.unlink(missing_ok=True)
        raise


def validate_outputs(
    source_records: Sequence[RecordInput],
    classifications: dict[str, dict[str, Any]],
    training_path: Path,
    audit_path: Path,
) -> OutputValidation:
    errors: list[dict[str, Any]] = []
    records_by_id = {record.record_id: record for record in source_records}
    seen_ids: list[str] = []
    seen_id_set: set[str] = set()
    with training_path.open("r", encoding="utf-8") as training_handle, audit_path.open(
        "r", encoding="utf-8"
    ) as audit_handle:
        for output_line, (training_raw, audit_raw) in enumerate(
            zip_longest(training_handle, audit_handle), 1
        ):
            try:
                if training_raw is None or audit_raw is None:
                    raise ValueError("training and audit output line counts differ")
                training = json.loads(training_raw)
                audit = json.loads(audit_raw)
                if not isinstance(training, dict) or set(training) != {"messages"}:
                    raise ValueError("training top-level keys are not exactly messages")
                if not isinstance(audit, dict):
                    raise ValueError("audit record must be an object")
                messages = training.get("messages")
                audit_messages = audit.get("messages")
                if not isinstance(messages, list) or len(messages) != 3:
                    raise ValueError("training messages must contain three entries")
                if [item.get("role") for item in messages if isinstance(item, dict)] != [
                    "system",
                    "user",
                    "assistant",
                ]:
                    raise ValueError("training message roles are invalid")
                if any(
                    not isinstance(item, dict) or not isinstance(item.get("content"), str)
                    for item in messages
                ):
                    raise ValueError("training message content must be strings")
                metadata = audit.get("metadata")
                if not isinstance(metadata, dict) or not isinstance(
                    metadata.get("record_id"), str
                ):
                    raise ValueError("audit metadata.record_id is required")
                record_id = metadata["record_id"]
                seen_ids.append(record_id)
                record = records_by_id.get(record_id)
                if record is None:
                    raise ValueError(f"unexpected record_id: {record_id}")
                if record_id in seen_id_set:
                    raise ValueError(f"duplicate record_id: {record_id}")
                seen_id_set.add(record_id)
                if set(audit) != set(record.record):
                    raise ValueError("audit top-level keys changed")
                if audit.get("metadata") != record.record.get("metadata"):
                    raise ValueError("audit metadata changed")
                if (
                    messages[:2] != record.record["messages"][:2]
                    or audit_messages != messages
                ):
                    raise ValueError("system/user/audit message content changed")
                assistant = json.loads(messages[2]["content"])
                if not isinstance(assistant, dict):
                    raise ValueError("assistant JSON must be an object")
                if "warnings" in assistant:
                    raise ValueError("assistant warnings field must be absent")
                expected = copy.deepcopy(record.assistant)
                classification = classifications[record_id]
                expected["field"] = classification["field"]
                categories = classification["skill_categories"]
                if len(categories) != len(expected.get("skills", [])):
                    raise ValueError("skill category count changed")
                for index, category in enumerate(categories):
                    expected["skills"][index]["category"] = category
                if messages[2]["content"] != json.dumps(expected, ensure_ascii=False):
                    raise ValueError("assistant changed beyond field/category values")
                validate_classification(
                    record,
                    assistant.get("field"),
                    [skill.get("category") for skill in assistant.get("skills", [])],
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
                errors.append({"line": output_line, "error": str(error)})

    expected_ids = set(records_by_id)
    actual_ids = set(seen_ids)
    duplicate_ids = tuple(
        sorted(record_id for record_id, count in Counter(seen_ids).items() if count > 1)
    )
    missing_ids = tuple(sorted(expected_ids - actual_ids))
    unexpected_ids = tuple(sorted(actual_ids - expected_ids))
    if missing_ids:
        errors.append({"error": "missing output record IDs", "record_ids": list(missing_ids)})
    if unexpected_ids:
        errors.append(
            {"error": "unexpected output record IDs", "record_ids": list(unexpected_ids)}
        )
    if duplicate_ids:
        errors.append(
            {"error": "duplicate output record IDs", "record_ids": list(duplicate_ids)}
        )
    return OutputValidation(
        errors=tuple(errors),
        missing_record_ids=missing_ids,
        unexpected_record_ids=unexpected_ids,
        duplicate_record_ids=duplicate_ids,
    )


def commit_output_pair(
    training_tmp: Path,
    audit_tmp: Path,
    training_path: Path,
    audit_path: Path,
) -> None:
    training_backup = training_path.with_suffix(training_path.suffix + ".bak")
    audit_backup = audit_path.with_suffix(audit_path.suffix + ".bak")
    had_training = training_path.exists()
    had_audit = audit_path.exists()
    training_backup.unlink(missing_ok=True)
    audit_backup.unlink(missing_ok=True)
    training_backed_up = False
    audit_backed_up = False
    try:
        if had_training:
            os.replace(training_path, training_backup)
            training_backed_up = True
        if had_audit:
            os.replace(audit_path, audit_backup)
            audit_backed_up = True
        os.replace(training_tmp, training_path)
        os.replace(audit_tmp, audit_path)
    except Exception:
        training_path.unlink(missing_ok=True)
        audit_path.unlink(missing_ok=True)
        if training_backed_up and training_backup.exists():
            os.replace(training_backup, training_path)
        if audit_backed_up and audit_backup.exists():
            os.replace(audit_backup, audit_path)
        raise
    finally:
        training_tmp.unlink(missing_ok=True)
        audit_tmp.unlink(missing_ok=True)
        training_backup.unlink(missing_ok=True)
        audit_backup.unlink(missing_ok=True)


def output_paths(source: Path, output_dir: Path) -> tuple[Path, Path, Path]:
    stem = source.stem
    suffix = "_cleaned_with_metadata"
    if stem.endswith(suffix):
        stem = stem[: -len(suffix)]
    prefix = f"{stem}_reclassified"
    return (
        output_dir / f"{prefix}.jsonl",
        output_dir / f"{prefix}_with_metadata.jsonl",
        output_dir / f"{prefix}_report.json",
    )


def write_report(path: Path, report: dict[str, Any]) -> None:
    atomic_write_text(
        path,
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    )


def metrics_report(
    metrics: ApiMetrics,
    *,
    source_samples: int,
    api_samples: int,
    token_estimator: TokenEstimator,
    cache_path: Path | None,
) -> dict[str, Any]:
    cached_input_tokens = metrics.usage.report_cached_tokens()
    uncached_input_tokens = (
        metrics.usage.input_tokens - cached_input_tokens
        if cached_input_tokens is not None
        else None
    )
    denominator = api_samples or source_samples
    return {
        "prompt_version": PROMPT_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "total_requests": metrics.api_calls,
        "successful_requests": metrics.successful_requests,
        "failed_requests": metrics.failed_requests,
        "partial_response_requests": metrics.partial_response_requests,
        "retried_records": metrics.retried_records,
        "retried_batches": metrics.retry_requests,
        "cache_hits": metrics.cache_hits,
        "cache_misses": metrics.cache_misses,
        "cached_samples": metrics.cached_samples,
        "deduplicated_samples": metrics.deduplicated_samples,
        "input_tokens": metrics.usage.input_tokens,
        "cached_input_tokens": cached_input_tokens,
        "uncached_input_tokens": uncached_input_tokens,
        "output_tokens": metrics.usage.output_tokens,
        "reasoning_tokens": metrics.usage.report_reasoning_tokens(),
        "estimated_tokens_saved": metrics.estimated_tokens_saved,
        "average_input_tokens_per_sample": round(
            metrics.usage.input_tokens / denominator, 2
        )
        if denominator
        else None,
        "average_output_tokens_per_sample": round(
            metrics.usage.output_tokens / denominator, 2
        )
        if denominator
        else None,
        "largest_batch_input_tokens": metrics.largest_batch_input_tokens,
        "batch_count": metrics.batch_count,
        "api_samples": api_samples,
        "token_estimator": token_estimator.name,
        "cache_path": str(cache_path) if cache_path is not None else None,
        "unexpected_response_ids": sorted(metrics.unexpected_response_ids),
        "duplicate_response_ids": sorted(metrics.duplicate_response_ids),
    }


async def async_main(args: argparse.Namespace) -> int:
    source = args.source.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"source JSONL not found: {source}")
    output_dir = (args.output_dir or source.parent).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    training_path, audit_path, report_path = output_paths(source, output_dir)
    cache_path = (
        (args.cache_path or source.parent / DEFAULT_CACHE_FILENAME)
        .expanduser()
        .resolve()
        if not args.no_cache
        else None
    )
    token_estimator = load_token_estimator(
        args.tokenizer,
        local_files_only=args.tokenizer_local_files_only,
    )
    llm_profile = Settings().llm_profile("offline_training_relabel")
    effective_max_output_tokens = llm_request_max_output_tokens(
        llm_profile,
        args.max_output_tokens,
    )
    records, input_errors = load_records(source)
    report: dict[str, Any] = {
        "source_file": source.name,
        "source_path": str(source),
        "source_samples": len(records) + len(input_errors),
        "output_samples": 0,
        "batch_size": args.batch_size,
        "concurrency": args.concurrency,
        "retry_base_seconds": args.retry_base_seconds,
        "max_input_tokens_per_batch": args.max_input_tokens_per_batch,
        "max_output_tokens": effective_max_output_tokens,
        "max_retries": llm_profile.max_retries,
        "timeout_seconds": llm_profile.timeout_seconds,
        "model": llm_profile.model,
        "provider": llm_profile.provider_id,
        "base_url": llm_profile.base_url,
        "skill_categories": list(ALLOWED_SKILL_CATEGORIES),
        "input_errors": input_errors,
        "output_files": {
            "training": str(training_path),
            "audit": str(audit_path),
            "report": str(report_path),
        },
    }
    if input_errors:
        report["status"] = "failed"
        report["error"] = "source validation failed"
        write_report(report_path, report)
        return 2

    cache = ClassificationCache(cache_path) if cache_path is not None else None
    try:
        outcome = await run_api(
            records,
            concurrency=args.concurrency,
            batch_size=args.batch_size,
            max_retries=args.max_retries,
            max_output_tokens=args.max_output_tokens,
            retry_base_seconds=args.retry_base_seconds,
            max_input_tokens_per_batch=args.max_input_tokens_per_batch,
            estimator=token_estimator,
            cache=cache,
            profile=llm_profile,
            request_timeout=args.request_timeout,
        )
    finally:
        if cache is not None:
            cache.close()

    report.update(
        metrics_report(
            outcome.metrics,
            source_samples=len(records),
            api_samples=outcome.metrics.cache_misses - outcome.metrics.deduplicated_samples,
            token_estimator=token_estimator,
            cache_path=cache_path,
        )
    )
    report.update(
        {
            "failed_samples": len(outcome.failures),
            "failed_samples_detail": outcome.failures,
        }
    )
    expected_ids = {record.record_id for record in records}
    actual_ids = set(outcome.classifications)
    missing_ids = sorted(expected_ids - actual_ids)
    unexpected_ids = sorted(actual_ids - expected_ids)
    report["missing_record_ids"] = missing_ids
    report["unexpected_record_ids"] = unexpected_ids
    report["duplicate_record_ids"] = []
    if outcome.failures or missing_ids or unexpected_ids or outcome.metrics.unexpected_response_ids:
        report["status"] = "failed"
        report["error"] = "not all records received validated classifications"
        write_report(report_path, report)
        return 2

    field_changed = sum(
        record.assistant.get("field")
        != outcome.classifications[record.record_id]["field"]
        for record in records
    )
    skill_category_changed = sum(
        old_skill.get("category") != new_category
        for record in records
        for old_skill, new_category in zip(
            record.assistant.get("skills", []),
            outcome.classifications[record.record_id]["skill_categories"],
            strict=True,
        )
    )
    report.update(
        {
            "field_changed": field_changed,
            "skill_category_changed": skill_category_changed,
        }
    )
    training_tmp, audit_tmp = output_temp_paths(training_path, audit_path)
    try:
        try:
            write_outputs_temp(records, outcome.classifications, training_tmp, audit_tmp)
            validation = validate_outputs(
                records,
                outcome.classifications,
                training_tmp,
                audit_tmp,
            )
        except Exception as error:
            validation = OutputValidation(
                errors=(
                    {
                        "error": type(error).__name__,
                        "message": str(error),
                    },
                ),
                missing_record_ids=(),
                unexpected_record_ids=(),
                duplicate_record_ids=(),
            )
        report.update(
            {
                "output_validation_errors": list(validation.errors),
                "missing_record_ids": list(validation.missing_record_ids),
                "unexpected_record_ids": list(validation.unexpected_record_ids),
                "duplicate_record_ids": list(validation.duplicate_record_ids),
            }
        )
        if validation.errors:
            report["status"] = "failed"
            report["error"] = "temporary output validation failed"
            report["temporary_output_files"] = {
                "training": str(training_tmp),
                "audit": str(audit_tmp),
            }
            return_code = 2
        else:
            commit_output_pair(training_tmp, audit_tmp, training_path, audit_path)
            report["status"] = "succeeded"
            report["output_samples"] = len(records)
            return_code = 0
    finally:
        training_tmp.unlink(missing_ok=True)
        audit_tmp.unlink(missing_ok=True)

    write_report(report_path, report)
    if return_code:
        LOGGER.error("output validation failed: %d errors", len(report["output_validation_errors"]))
        return return_code
    LOGGER.info("reclassified %d records", len(records))
    LOGGER.info(
        "field changes=%d skill category changes=%d",
        field_changed,
        skill_category_changed,
    )
    LOGGER.info("training output=%s", training_path)
    LOGGER.info("audit output=%s", audit_path)
    LOGGER.info("report=%s", report_path)
    return 0


def main() -> int:
    args = parse_args()
    if (
        args.batch_size < 1
        or args.concurrency < 1
        or args.max_retries < 0
        or args.retry_base_seconds < 0
        or args.max_input_tokens_per_batch < 1
        or args.max_output_tokens < 256
        or args.request_timeout <= 0
    ):
        raise ValueError(
            "batch/concurrency/input budget/timeout must be positive; "
            "retries non-negative; max output at least 256"
        )
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    Settings().llm_profile("offline_training_relabel")
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())

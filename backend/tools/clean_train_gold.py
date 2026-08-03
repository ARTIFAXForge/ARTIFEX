"""Clean a JSONL dataset for Qwen3 SFT/LoRA training.

The cleaner deliberately keeps the source records' business annotations intact.
It only removes assistant ``warnings``, drops malformed records and severe
character-level segmentation failures, removes training-only top-level metadata,
and reports Qwen3 chat-template token lengths.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
import json
import logging
from math import ceil, log2
from pathlib import Path
import re
import statistics
from typing import Any, TypedDict


LOGGER = logging.getLogger("clean_train_gold")
DEFAULT_TOKENIZER = "Qwen/Qwen3-4B"
RECOMMENDED_LENGTH_BUCKETS = (4096, 8192, 16384, 32768, 65536, 131072)
_SINGLE_NONSPACE = re.compile(r"^\S$")


class SegmentationError(TypedDict):
    line: int
    segment_count: int
    single_char_segment_count: int
    single_char_ratio: float
    max_consecutive_single_char_segments: int
    reason: str


class LengthStatistics(TypedDict):
    min: int
    mean: float
    median: float
    p90: float
    p95: float
    p99: float
    max: int
    over_4096: int
    over_8192: int
    over_16384: int
    over_32768: int


class CleanRecord(TypedDict):
    line: int
    source_record: dict[str, Any]
    source_messages: list[dict[str, Any]]
    training: dict[str, Any]
    audit: dict[str, Any]
    token_count: int
    prompt_token_count: int
    assistant_token_count: int
    warnings_removed: bool


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clean train_gold.jsonl for Qwen3 SFT/LoRA training."
    )
    parser.add_argument("source", type=Path, help="Source train_gold.jsonl")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory; defaults to the source directory.",
    )
    parser.add_argument(
        "--tokenizer",
        default=DEFAULT_TOKENIZER,
        help=f"Qwen3 tokenizer name or local path (default: {DEFAULT_TOKENIZER})",
    )
    parser.add_argument(
        "--local-files-only",
        action="store_true",
        help="Do not download tokenizer files; fail if they are not cached.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    return parser.parse_args()


def percentile(values: Sequence[int], percentage: int) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentage / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def calculate_length_statistics(token_counts: Sequence[int]) -> LengthStatistics:
    if not token_counts:
        return {
            "min": 0,
            "mean": 0.0,
            "median": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "max": 0,
            "over_4096": 0,
            "over_8192": 0,
            "over_16384": 0,
            "over_32768": 0,
        }
    return {
        "min": min(token_counts),
        "mean": round(statistics.mean(token_counts), 2),
        "median": round(statistics.median(token_counts), 2),
        "p90": round(percentile(token_counts, 90), 2),
        "p95": round(percentile(token_counts, 95), 2),
        "p99": round(percentile(token_counts, 99), 2),
        "max": max(token_counts),
        "over_4096": sum(value > 4096 for value in token_counts),
        "over_8192": sum(value > 8192 for value in token_counts),
        "over_16384": sum(value > 16384 for value in token_counts),
        "over_32768": sum(value > 32768 for value in token_counts),
    }


def recommended_max_seq_length(max_tokens: int) -> int:
    if max_tokens <= 0:
        return 0
    for bucket in RECOMMENDED_LENGTH_BUCKETS:
        if max_tokens <= bucket:
            return bucket
    return 1 << ceil(log2(max_tokens))


def parse_user_payload(content: str) -> dict[str, Any]:
    json_start = content.find("{")
    if json_start < 0:
        raise ValueError("user content does not contain a JSON payload")
    payload = json.loads(content[json_start:])
    if not isinstance(payload, dict):
        raise ValueError("user JSON payload must be an object")
    return payload


def extract_segments(payload: dict[str, Any]) -> list[dict[str, Any]]:
    job_posting = payload.get("job_posting")
    if not isinstance(job_posting, dict):
        raise ValueError("user payload.job_posting must be an object")
    segments = job_posting.get("segments")
    if not isinstance(segments, list):
        raise ValueError("user payload.job_posting.segments must be a list")
    if any(not isinstance(segment, dict) for segment in segments):
        raise ValueError("every segment must be an object")
    if any(not isinstance(segment.get("text"), str) for segment in segments):
        raise ValueError("every segment.text must be a string")
    return segments  # type: ignore[return-value]


def segmentation_error(
    segments: Sequence[dict[str, Any]],
) -> tuple[int, int, float, int] | None:
    texts = [str(segment["text"]).strip() for segment in segments]
    nonempty = [text for text in texts if text]
    if len(nonempty) < 8:
        return None
    single_count = sum(bool(_SINGLE_NONSPACE.fullmatch(text)) for text in nonempty)
    ratio = single_count / len(nonempty)
    if single_count < 8 or ratio < 0.8:
        return None

    max_run = 0
    current_run = 0
    for text in texts:
        if _SINGLE_NONSPACE.fullmatch(text):
            current_run += 1
            max_run = max(max_run, current_run)
        else:
            current_run = 0

    long_run = max_run >= max(8, ceil(len(nonempty) * 0.5))
    abnormal_total = len(nonempty) >= 100 and single_count >= 80
    if not long_run and not abnormal_total:
        return None
    return len(segments), single_count, ratio, max_run


def validate_messages(record: object) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(record, dict):
        raise ValueError("top-level JSON value must be an object")
    messages = record.get("messages")
    if not isinstance(messages, list) or len(messages) != 3:
        raise ValueError("messages must contain exactly system, user and assistant")
    expected_roles = ("system", "user", "assistant")
    copied_messages: list[dict[str, Any]] = []
    for index, (message, expected_role) in enumerate(zip(messages, expected_roles)):
        if not isinstance(message, dict):
            raise ValueError(f"messages[{index}] must be an object")
        if message.get("role") != expected_role:
            raise ValueError(
                f"messages[{index}].role must be {expected_role!r}, "
                f"got {message.get('role')!r}"
            )
        if not isinstance(message.get("content"), str):
            raise ValueError(f"messages[{index}].content must be a string")
        copied_messages.append(dict(message))
    return copied_messages, dict(record)


def clean_source(
    source: Path,
) -> tuple[list[CleanRecord], dict[str, Any]]:
    clean_records: list[CleanRecord] = []
    invalid_json_samples: list[dict[str, Any]] = []
    message_structure_errors: list[dict[str, Any]] = []
    assistant_json_errors: list[dict[str, Any]] = []
    segmentation_errors: list[SegmentationError] = []
    source_samples = 0

    with source.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            source_samples += 1
            line = raw_line.rstrip("\n")
            if not line.strip():
                invalid_json_samples.append(
                    {"line": line_number, "error": "empty JSONL line"}
                )
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                invalid_json_samples.append(
                    {
                        "line": line_number,
                        "error": f"{error.msg} at column {error.colno}",
                    }
                )
                continue

            try:
                messages, original_record = validate_messages(record)
                user_payload = parse_user_payload(messages[1]["content"])
                segments = extract_segments(user_payload)
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                message_structure_errors.append(
                    {"line": line_number, "error": str(error)}
                )
                continue

            try:
                assistant_data = json.loads(messages[2]["content"])
            except json.JSONDecodeError as error:
                assistant_json_errors.append(
                    {
                        "line": line_number,
                        "error": f"{error.msg} at column {error.colno}",
                    }
                )
                continue
            if not isinstance(assistant_data, dict):
                assistant_json_errors.append(
                    {
                        "line": line_number,
                        "error": "assistant JSON root must be an object",
                    }
                )
                continue

            segmentation = segmentation_error(segments)
            if segmentation is not None:
                segment_count, single_count, ratio, max_run = segmentation
                segmentation_errors.append(
                    {
                        "line": line_number,
                        "segment_count": segment_count,
                        "single_char_segment_count": single_count,
                        "single_char_ratio": round(ratio, 6),
                        "max_consecutive_single_char_segments": max_run,
                        "reason": (
                            "severe character-level segmentation: "
                            "single-character segments are >= 80% with a long "
                            "consecutive run"
                        ),
                    }
                )
                continue

            source_messages = [dict(message) for message in messages]
            warnings_removed = "warnings" in assistant_data
            assistant_data.pop("warnings", None)
            messages[2]["content"] = json.dumps(
                assistant_data,
                ensure_ascii=False,
            )
            training_record = {"messages": messages}
            audit_record = dict(original_record)
            audit_record["messages"] = messages
            clean_records.append(
                {
                    "line": line_number,
                    "source_record": original_record,
                    "source_messages": source_messages,
                    "training": training_record,
                    "audit": audit_record,
                    "token_count": 0,
                    "prompt_token_count": 0,
                    "assistant_token_count": 0,
                    "warnings_removed": warnings_removed,
                }
            )

    removed_samples = source_samples - len(clean_records)
    report: dict[str, Any] = {
        "source_file": source.name,
        "source_path": str(source.resolve()),
        "source_samples": source_samples,
        "output_samples": len(clean_records),
        "removed_samples": removed_samples,
        "warnings_fields_removed": sum(
            item["warnings_removed"] for item in clean_records
        ),
        "invalid_json_samples": invalid_json_samples,
        "segmentation_error_samples": segmentation_errors,
        "message_structure_errors": message_structure_errors,
        "assistant_json_errors": assistant_json_errors,
        "content_preservation_errors": validate_clean_records(clean_records),
    }
    if report["content_preservation_errors"]:
        raise RuntimeError(
            "cleaning changed protected content: "
            f"{report['content_preservation_errors']}"
        )
    return clean_records, report


def validate_clean_records(
    records: Sequence[CleanRecord],
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for record in records:
        line = record["line"]
        source_messages = record["source_messages"]
        cleaned_messages = record["training"]["messages"]
        if source_messages[:2] != cleaned_messages[:2]:
            errors.append(
                {"line": line, "error": "system or user message changed"}
            )
            continue
        try:
            source_assistant = json.loads(source_messages[2]["content"])
            cleaned_assistant = json.loads(cleaned_messages[2]["content"])
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            errors.append(
                {"line": line, "error": f"protected content parse error: {error}"}
            )
            continue
        if not isinstance(source_assistant, dict) or not isinstance(
            cleaned_assistant, dict
        ):
            errors.append(
                {"line": line, "error": "assistant content is not an object"}
            )
            continue
        expected_assistant = dict(source_assistant)
        expected_assistant.pop("warnings", None)
        if list(expected_assistant) != list(cleaned_assistant):
            errors.append(
                {"line": line, "error": "assistant key order changed"}
            )
            continue
        expected_content = json.dumps(expected_assistant, ensure_ascii=False)
        if cleaned_messages[2]["content"] != expected_content:
            errors.append(
                {"line": line, "error": "assistant content changed beyond warnings"}
            )
            continue
        expected_audit = dict(record["source_record"])
        expected_audit["messages"] = cleaned_messages
        if record["audit"] != expected_audit:
            errors.append(
                {"line": line, "error": "audit metadata or auxiliary fields changed"}
            )
    return errors


def load_qwen_tokenizer(name: str, *, local_files_only: bool) -> Any:
    try:
        from transformers import AutoTokenizer
    except ImportError as error:
        raise RuntimeError(
            "Qwen3 token statistics require transformers; run with "
            "`uv run --with transformers ...`"
        ) from error

    tokenizer = AutoTokenizer.from_pretrained(
        name,
        local_files_only=local_files_only,
        trust_remote_code=True,
    )
    if not getattr(tokenizer, "chat_template", None):
        raise RuntimeError(f"tokenizer {name!r} does not provide a chat template")
    return tokenizer


def token_count(
    tokenizer: Any,
    messages: Sequence[dict[str, Any]],
    *,
    add_generation_prompt: bool,
) -> int:
    rendered = tokenizer.apply_chat_template(
        list(messages),
        tokenize=False,
        add_generation_prompt=add_generation_prompt,
    )
    return len(tokenizer.encode(rendered, add_special_tokens=False))


def add_token_statistics(
    records: Iterable[CleanRecord],
    tokenizer: Any,
) -> list[int]:
    token_counts: list[int] = []
    for record in records:
        messages = record["training"]["messages"]
        full_count = token_count(
            tokenizer,
            messages,
            add_generation_prompt=False,
        )
        prompt_count = token_count(
            tokenizer,
            messages[:2],
            add_generation_prompt=True,
        )
        record["token_count"] = full_count
        record["prompt_token_count"] = prompt_count
        record["assistant_token_count"] = max(full_count - prompt_count, 0)
        token_counts.append(full_count)
    return token_counts


def validate_output_file(
    path: Path,
    *,
    training_file: bool,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            if not raw_line.strip():
                errors.append({"line": line_number, "error": "empty output line"})
                continue
            try:
                record = json.loads(raw_line)
            except json.JSONDecodeError as error:
                errors.append(
                    {
                        "line": line_number,
                        "error": f"output JSON error: {error.msg}",
                    }
                )
                continue
            if not isinstance(record, dict):
                errors.append({"line": line_number, "error": "record is not an object"})
                continue
            if training_file and set(record) != {"messages"}:
                errors.append(
                    {
                        "line": line_number,
                        "error": "training record top-level keys are not exactly messages",
                    }
                )
            messages = record.get("messages")
            if not isinstance(messages, list) or len(messages) != 3:
                errors.append(
                    {"line": line_number, "error": "messages must have length 3"}
                )
                continue
            roles = [message.get("role") for message in messages if isinstance(message, dict)]
            if roles != ["system", "user", "assistant"]:
                errors.append(
                    {"line": line_number, "error": "message roles are not system/user/assistant"}
                )
            if any(
                not isinstance(message, dict)
                or not isinstance(message.get("content"), str)
                for message in messages
            ):
                errors.append(
                    {"line": line_number, "error": "message content is not a string"}
                )
                continue
            try:
                assistant = json.loads(messages[2]["content"])
            except json.JSONDecodeError as error:
                errors.append(
                    {"line": line_number, "error": f"assistant JSON error: {error.msg}"}
                )
                continue
            if not isinstance(assistant, dict):
                errors.append(
                    {"line": line_number, "error": "assistant JSON is not an object"}
                )
                continue
            if "warnings" in assistant:
                errors.append(
                    {"line": line_number, "error": "assistant JSON still contains warnings"}
                )
            if not assistant:
                errors.append(
                    {"line": line_number, "error": "assistant JSON is empty"}
                )
            try:
                payload = parse_user_payload(messages[1]["content"])
                segments = extract_segments(payload)
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                errors.append(
                    {"line": line_number, "error": f"user payload error: {error}"}
                )
            else:
                if segmentation_error(segments) is not None:
                    errors.append(
                        {
                            "line": line_number,
                            "error": "severe character-level segmentation remains",
                        }
                    )
    return errors


def write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False))
            handle.write("\n")


def build_report(
    base_report: dict[str, Any],
    records: Sequence[CleanRecord],
    token_counts: Sequence[int],
    *,
    tokenizer_name: str,
    training_path: Path,
    audit_path: Path,
) -> dict[str, Any]:
    recommended = recommended_max_seq_length(max(token_counts, default=0))
    assistant_truncated = sum(
        record["token_count"] > recommended
        and record["prompt_token_count"] < recommended
        for record in records
    )
    prompt_over_limit = sum(
        record["prompt_token_count"] >= recommended for record in records
    )
    report = dict(base_report)
    report.update(
        {
            "tokenizer": tokenizer_name,
            "chat_template": "tokenizer.apply_chat_template(add_generation_prompt=False)",
            "token_statistics": calculate_length_statistics(token_counts),
            "recommended_max_seq_length": recommended,
            "assistant_truncation_check": {
                "recommended_max_seq_length": recommended,
                "assistant_output_would_be_truncated": assistant_truncated,
                "prompt_alone_at_or_above_limit": prompt_over_limit,
                "loss_mask_recommendation": "compute loss only on assistant tokens",
            },
            "output_files": {
                "training": str(training_path),
                "audit": str(audit_path),
            },
            "token_count_scope": "cleaned training messages after warnings removal",
        }
    )
    return report


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s %(message)s",
    )
    source = args.source.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"source JSONL not found: {source}")
    output_dir = (args.output_dir or source.parent).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = source.stem
    training_path = output_dir / f"{prefix}_cleaned.jsonl"
    audit_path = output_dir / f"{prefix}_cleaned_with_metadata.jsonl"
    report_path = output_dir / f"{prefix}_cleaning_report.json"

    LOGGER.info("reading source: %s", source)
    records, report = clean_source(source)
    LOGGER.info(
        "read %d records; keeping %d and removing %d",
        report["source_samples"],
        report["output_samples"],
        report["removed_samples"],
    )
    if report["segmentation_error_samples"]:
        LOGGER.warning(
            "removed severe segmentation lines: %s",
            [item["line"] for item in report["segmentation_error_samples"]],
        )
    if report["invalid_json_samples"] or report["message_structure_errors"] or report["assistant_json_errors"]:
        LOGGER.warning(
            "excluded malformed records: invalid=%d structure=%d assistant=%d",
            len(report["invalid_json_samples"]),
            len(report["message_structure_errors"]),
            len(report["assistant_json_errors"]),
        )

    tokenizer = load_qwen_tokenizer(
        args.tokenizer,
        local_files_only=args.local_files_only,
    )
    token_counts = add_token_statistics(records, tokenizer)
    report = build_report(
        report,
        records,
        token_counts,
        tokenizer_name=args.tokenizer,
        training_path=training_path,
        audit_path=audit_path,
    )

    write_jsonl(training_path, (record["training"] for record in records))
    write_jsonl(audit_path, (record["audit"] for record in records))

    validation_errors = validate_output_file(training_path, training_file=True)
    validation_errors.extend(validate_output_file(audit_path, training_file=False))
    if validation_errors:
        report["output_validation_errors"] = validation_errors
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        raise RuntimeError(
            f"output validation failed with {len(validation_errors)} errors; "
            f"see {report_path}"
        )
    report["output_validation_errors"] = []
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    LOGGER.info("training output: %s", training_path)
    LOGGER.info("audit output: %s", audit_path)
    LOGGER.info("report: %s", report_path)
    LOGGER.info("token statistics: %s", report["token_statistics"])
    LOGGER.info("recommended max_seq_length: %s", report["recommended_max_seq_length"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

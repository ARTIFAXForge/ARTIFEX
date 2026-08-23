"""通过 ARTIFEX HTTP API 导入职位描述 JSON。

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/import_jd.py /path/to/jobs.json \
      --source-id SOURCE_ID
    uv run python tools/import_jd.py /path/to/jobs.json \
      --source-id SOURCE_ID \
      --no-wait

默认提交到本地 ``/api/v1/imports/job-postings`` 并轮询到终态；JSON 根对象已经
包含 ``source_id`` 时可以省略 ``--source-id``。
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sys
from time import monotonic, sleep, time_ns
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


DEFAULT_API_BASE_URL = "http://127.0.0.1:8000/api/v1"
DEFAULT_POLL_INTERVAL_SECONDS = 2.0
DEFAULT_TIMEOUT_SECONDS = 600.0
TERMINAL_STATUSES = {"succeeded", "failed", "cancelled"}


JsonObject = dict[str, Any]


class ImportJdError(RuntimeError):
    """Raised when the CLI cannot submit or track a JD import."""


@dataclass(frozen=True, slots=True)
class ImportPayload:
    source_id: str
    items: list[JsonObject]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Import JD JSON through /api/v1/imports/job-postings and optionally "
            "wait for the LLM extraction worker to finish."
        ),
    )
    parser.add_argument(
        "json_file",
        type=Path,
        help=(
            "Path to a JD JSON array or an object containing an items array. Each "
            "item may contain raw_jd, company, or use the legacy local input "
            "shapes; the HTTP API receives normalized raw_jd and metadata."
        ),
    )
    parser.add_argument(
        "--source-id",
        help=(
            "Data source id. Required when the JSON root does not contain "
            "source_id."
        ),
    )
    parser.add_argument(
        "--api-base-url",
        default=DEFAULT_API_BASE_URL,
        help=f"ARTIFEX API base URL. Default: {DEFAULT_API_BASE_URL}",
    )
    parser.add_argument(
        "--wait",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Wait until the import task reaches a terminal status. Default: true.",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=DEFAULT_POLL_INTERVAL_SECONDS,
        help=(
            "Seconds between task status polls when --wait is enabled. "
            f"Default: {DEFAULT_POLL_INTERVAL_SECONDS}"
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=(
            "Maximum seconds to wait for task completion. "
            f"Default: {DEFAULT_TIMEOUT_SECONDS}"
        ),
    )
    return parser.parse_args()


def load_import_payload(path: Path, source_id: str | None) -> ImportPayload:
    try:
        raw_value = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ImportJdError(f"Cannot read JSON file: {path}") from error

    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError as error:
        raise ImportJdError(
            f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error

    if isinstance(parsed, list):
        items_value = parsed
        payload_source_id = None
    elif isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
        items_value = parsed["items"]
        payload_source_id = _optional_string(parsed, "source_id")
    else:
        raise ImportJdError(
            "JSON must be an array of JD objects or an object with an items array."
        )

    resolved_source_id = source_id or payload_source_id
    if not resolved_source_id:
        raise ImportJdError(
            "source_id is required. Pass --source-id or include source_id in JSON."
        )
    if source_id and payload_source_id and source_id != payload_source_id:
        raise ImportJdError("The --source-id value does not match the JSON source_id.")

    items = _normalize_items(items_value)
    return ImportPayload(source_id=resolved_source_id, items=items)


def submit_import(
    api_base_url: str,
    payload: ImportPayload,
    *,
    timeout_seconds: float,
) -> JsonObject:
    return _request_json(
        api_base_url,
        "/imports/job-postings",
        method="POST",
        payload={"source_id": payload.source_id, "items": payload.items},
        timeout_seconds=timeout_seconds,
    )


def wait_for_task(
    api_base_url: str,
    task_id: str,
    *,
    poll_interval_seconds: float,
    timeout_seconds: float,
) -> JsonObject:
    started_at = monotonic()
    while True:
        task = _request_json(
            api_base_url,
            f"/imports/{task_id}",
            method="GET",
            timeout_seconds=timeout_seconds,
        )
        status = task.get("status")
        progress = task.get("progress")
        message = task.get("message")
        print(
            f"Task {task_id}: status={status}, progress={progress}, "
            f"message={message or ''}"
        )
        if status in TERMINAL_STATUSES:
            return task
        if monotonic() - started_at >= timeout_seconds:
            raise ImportJdError(
                f"Timed out waiting for task {task_id} after {timeout_seconds:g}s."
            )
        sleep(poll_interval_seconds)


def get_failed_items(
    api_base_url: str,
    task_id: str,
    *,
    timeout_seconds: float,
) -> list[JsonObject]:
    page = _request_json(
        api_base_url,
        f"/imports/{task_id}/items?page=1&page_size=100&status=failed",
        method="GET",
        timeout_seconds=timeout_seconds,
    )
    items = page.get("items", [])
    return items if isinstance(items, list) else []


def _normalize_items(items_value: list[Any]) -> list[JsonObject]:
    if not items_value:
        raise ImportJdError("items must contain at least one JD item.")

    normalized_items: list[JsonObject] = []
    external_ids: set[str] = set()
    for index, item in enumerate(items_value, start=1):
        item_object = _coerce_item_object(item, index)

        external_id = _optional_string_from_fields(item_object, ("external_id", "id"))
        if external_id is None:
            external_id = _generated_external_id(index, external_ids)

        raw_jd = _optional_string(item_object, "raw_jd")
        if raw_jd is None or _optional_string(item_object, "title") is None:
            title, raw_text = _extract_title_and_raw_text(item_object, index)
            raw_jd = f"{title}\n{raw_text}".strip()
        normalized = {
            "external_id": external_id,
            "raw_jd": raw_jd,
        }
        for field_name, source_names, max_length in (
            ("company", ("company", "companyName", "company_name"), 300),
            ("url", ("url", "applyLink"), None),
            ("published_at", ("published_at", "publishDate"), None),
        ):
            value = _optional_string_from_fields(item_object, source_names)
            if value is None:
                continue
            if max_length is not None and len(value) > max_length:
                raise ImportJdError(
                    f"Item {index} field {field_name!r} exceeds {max_length} chars."
                )
            if field_name == "url":
                _validate_http_url(value, index)
            if field_name == "published_at":
                _validate_datetime(value, index)
            normalized[field_name] = value

        if external_id in external_ids:
            raise ImportJdError(f"Item {index} has duplicate external_id: {external_id}")
        external_ids.add(external_id)
        normalized_items.append(normalized)

    return normalized_items


def _coerce_item_object(item: Any, index: int) -> JsonObject:
    if isinstance(item, str):
        return {"raw_jd": item}
    if isinstance(item, dict):
        return item
    raise ImportJdError(f"Item {index} must be a JSON object or raw JD text.")


def _extract_title_and_raw_text(item: JsonObject, index: int) -> tuple[str, str]:
    title = _optional_string(item, "title")
    raw_jd = _optional_string(item, "raw_jd")
    if raw_jd is not None:
        if title is not None:
            return title, raw_jd
        return _split_title_from_text(raw_jd, index)

    raw_text = _optional_string(item, "raw_text")
    if title is not None and raw_text is not None:
        return title, raw_text

    if title is not None and _looks_like_structured_job_export(item):
        return title, _compose_raw_text_from_remaining_fields(item, index)

    source_text = raw_text or _raw_text_candidate(item)
    if source_text is None:
        if title is not None:
            raise ImportJdError(
                f"Item {index} field 'raw_text' is required when title is provided."
            )
        raise ImportJdError(
            f"Item {index} must contain title/raw_text or raw JD text to split."
        )
    if title is not None:
        return title, source_text

    inferred_title, inferred_raw_text = _split_title_from_text(source_text, index)

    return inferred_title, inferred_raw_text


def _raw_text_candidate(item: JsonObject) -> str | None:
    for field_name in (
        "detail",
        "content",
        "text",
        "description",
        "job_description",
        "jd",
        "markdown",
        "responsibilitiesText",
        "requirementsText",
    ):
        value = _optional_string(item, field_name)
        if value is not None:
            return value
    return None


def _looks_like_structured_job_export(item: JsonObject) -> bool:
    return any(
        field_name in item
        for field_name in (
            "jobType",
            "department",
            "category",
            "internType",
            "applyLink",
            "responsibilities",
            "requirements",
            "detail",
            "responsibilitiesText",
            "requirementsText",
        )
    )


def _compose_raw_text_from_remaining_fields(item: JsonObject, index: int) -> str:
    lines: list[str] = []
    for field_name, value in item.items():
        if field_name == "title" or _is_empty_json_value(value):
            continue
        lines.extend(_format_raw_text_field(field_name, value, index))

    raw_text = "\n".join(lines).strip()
    if not raw_text:
        raise ImportJdError(
            f"Item {index} must include non-empty content outside title."
        )
    return raw_text


def _format_raw_text_field(field_name: str, value: Any, index: int) -> list[str]:
    if isinstance(value, str):
        stripped = value.strip()
        return [f"{field_name}: {stripped}"] if stripped else []
    if isinstance(value, list):
        child_lines: list[str] = []
        for child in value:
            if _is_empty_json_value(child):
                continue
            if isinstance(child, str):
                child_lines.append(child.strip())
            else:
                child_lines.append(
                    json.dumps(child, ensure_ascii=False, sort_keys=True)
                )
        if not child_lines:
            return []
        return [f"{field_name}:"] + child_lines
    if isinstance(value, (dict, int, float, bool)):
        return [f"{field_name}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}"]
    raise ImportJdError(
        f"Item {index} field {field_name!r} has unsupported JSON value type."
    )


def _is_empty_json_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value
    return False


def _split_title_from_text(value: str, index: int) -> tuple[str, str]:
    lines = value.splitlines()
    title_index = next(
        (line_index for line_index, line in enumerate(lines) if line.strip()),
        None,
    )
    if title_index is None:
        raise ImportJdError(f"Item {index} raw JD text must not be empty.")

    title = lines[title_index].strip()
    raw_text = "\n".join(lines[title_index + 1 :]).strip()
    if not raw_text:
        raise ImportJdError(
            f"Item {index} raw JD text must include content after the title."
        )
    return title, raw_text


def _request_json(
    api_base_url: str,
    path: str,
    *,
    method: str,
    timeout_seconds: float,
    payload: JsonObject | None = None,
) -> JsonObject:
    url = urljoin(api_base_url.rstrip("/") + "/", path.lstrip("/"))
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            response_body = response.read().decode("utf-8")
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise ImportJdError(f"HTTP {error.code} from {url}: {detail}") from error
    except URLError as error:
        raise ImportJdError(f"Cannot connect to {url}: {error.reason}") from error
    except TimeoutError as error:
        raise ImportJdError(f"Request to {url} timed out.") from error

    try:
        envelope = json.loads(response_body)
    except json.JSONDecodeError as error:
        raise ImportJdError(f"Response from {url} is not valid JSON.") from error

    if not isinstance(envelope, dict):
        raise ImportJdError(f"Response from {url} is not a JSON object.")
    if envelope.get("success") is not True:
        error = envelope.get("error")
        raise ImportJdError(f"API error from {url}: {error}")

    data = envelope.get("data")
    if not isinstance(data, dict):
        raise ImportJdError(f"API response from {url} did not contain object data.")
    return data


def _required_string(
    item: JsonObject,
    field_name: str,
    index: int,
    *,
    max_length: int | None = None,
) -> str:
    value = _optional_string(item, field_name)
    if value is None:
        raise ImportJdError(f"Item {index} field {field_name!r} is required.")
    return _validate_string_length(
        value,
        field_name,
        index,
        max_length=max_length,
    )


def _validate_string_length(
    value: str,
    field_name: str,
    index: int,
    *,
    max_length: int | None = None,
) -> str:
    if max_length is not None and len(value) > max_length:
        raise ImportJdError(
            f"Item {index} field {field_name!r} exceeds {max_length} chars."
        )
    return value


def _optional_string(item: JsonObject, field_name: str) -> str | None:
    value = item.get(field_name)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ImportJdError(f"Field {field_name!r} must be a string.")
    value = value.strip()
    return value or None


def _optional_string_from_fields(
    item: JsonObject,
    field_names: tuple[str, ...],
) -> str | None:
    for field_name in field_names:
        value = _optional_string(item, field_name)
        if value is not None:
            return value
    return None


def _validate_http_url(value: str, index: int) -> None:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ImportJdError(f"Item {index} field 'url' must be an HTTP(S) URL.")


def _validate_datetime(value: str, index: int) -> None:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ImportJdError(
            f"Item {index} field 'published_at' must be an ISO datetime."
        ) from error


def _generated_external_id(index: int, existing_ids: set[str]) -> str:
    value = f"jd_{time_ns()}_{index}"
    while value in existing_ids:
        value = f"jd_{time_ns()}_{index}"
    return value


def status_hint(status: str) -> str:
    if status == "succeeded":
        return "LLM extraction completed and results have been persisted."
    if status == "failed":
        return "The import task finished with extraction failures."
    if status == "cancelled":
        return "The import task was cancelled before completion."
    return "The import task has been accepted and is waiting for the worker."


def run(args: argparse.Namespace) -> int:
    if args.poll_interval <= 0:
        raise ImportJdError("--poll-interval must be greater than 0.")
    if args.timeout <= 0:
        raise ImportJdError("--timeout must be greater than 0.")

    payload = load_import_payload(args.json_file, args.source_id)
    print(
        f"Submitting {len(payload.items)} JD item(s) to source "
        f"{payload.source_id!r}..."
    )
    accepted = submit_import(
        args.api_base_url,
        payload,
        timeout_seconds=args.timeout,
    )
    task_id = accepted["task_id"]
    print(
        f"Import task accepted: task_id={task_id}, status={accepted['status']}, "
        f"accepted={accepted['accepted_count']}, rejected={accepted['rejected_count']}"
    )

    if not args.wait:
        print(f"Task status: {status_hint(accepted['status'])}")
        return 0

    final_task = wait_for_task(
        args.api_base_url,
        task_id,
        poll_interval_seconds=args.poll_interval,
        timeout_seconds=args.timeout,
    )
    final_status = str(final_task["status"])
    print(f"Final task status: {final_status}")
    print(status_hint(final_status))

    if final_status == "failed":
        failed_items = get_failed_items(
            args.api_base_url,
            task_id,
            timeout_seconds=args.timeout,
        )
        for item in failed_items:
            print(
                "Failed item: "
                f"external_id={item.get('external_id')}, "
                f"error_code={item.get('error_code')}, "
                f"error_message={item.get('error_message')}"
            )
        return 1
    if final_status == "cancelled":
        return 1
    return 0


def main() -> None:
    try:
        exit_code = run(parse_args())
    except ImportJdError as error:
        print(f"JD import failed: {error}", file=sys.stderr)
        exit_code = 1
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()

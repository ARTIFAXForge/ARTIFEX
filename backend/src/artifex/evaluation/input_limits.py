"""Resource limits for user-supplied evaluation datasets."""

from __future__ import annotations

import json
import math
from typing import Any


MAX_EVALUATION_CASES = 5_000
MAX_EVALUATION_CASE_JSON_BYTES = 256 * 1024
MAX_EVALUATION_DATASET_JSON_BYTES = 16 * 1024 * 1024
MAX_EVALUATION_JSON_DEPTH = 32
MAX_EVALUATION_JSON_NODES = 10_000
MAX_EVALUATION_THRESHOLDS = 100
MAX_EVALUATION_METRIC_NAME_CHARS = 100
MAX_EVALUATION_ACCEPTANCE_CONCURRENCY = 40


class EvaluationInputLimitError(ValueError):
    pass


def validate_evaluation_case_json(
    *,
    expected: dict[str, Any],
    actual: dict[str, Any],
    metadata: dict[str, Any],
) -> int:
    payload = {
        "expected": expected,
        "actual": actual,
        "metadata": metadata,
    }
    _validate_json_structure(payload)
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as error:
        raise EvaluationInputLimitError("评测 case 必须是合法的有限 JSON") from error
    if len(encoded) > MAX_EVALUATION_CASE_JSON_BYTES:
        raise EvaluationInputLimitError(
            "单个评测 case 的 expected/actual/metadata 合计不得超过 "
            f"{MAX_EVALUATION_CASE_JSON_BYTES} 字节"
        )
    return len(encoded)


def _validate_json_structure(value: Any) -> None:
    stack: list[tuple[Any, int]] = [(value, 0)]
    nodes = 0
    while stack:
        current, depth = stack.pop()
        nodes += 1
        if nodes > MAX_EVALUATION_JSON_NODES:
            raise EvaluationInputLimitError(
                f"单个评测 case 的 JSON 节点不得超过 {MAX_EVALUATION_JSON_NODES}"
            )
        if depth > MAX_EVALUATION_JSON_DEPTH:
            raise EvaluationInputLimitError(
                f"评测 case 的 JSON 嵌套不得超过 {MAX_EVALUATION_JSON_DEPTH} 层"
            )
        if isinstance(current, dict):
            if any(not isinstance(key, str) for key in current):
                raise EvaluationInputLimitError("评测 JSON 对象的键必须是字符串")
            stack.extend((item, depth + 1) for item in current.values())
            continue
        if isinstance(current, list):
            stack.extend((item, depth + 1) for item in current)
            continue
        if current is None or isinstance(current, (bool, str, int)):
            continue
        if isinstance(current, float):
            if math.isfinite(current):
                continue
            raise EvaluationInputLimitError("评测内容不能包含 NaN 或 Infinity")
        raise EvaluationInputLimitError("评测 case 必须是合法的有限 JSON")


__all__ = [
    "EvaluationInputLimitError",
    "MAX_EVALUATION_CASES",
    "MAX_EVALUATION_ACCEPTANCE_CONCURRENCY",
    "MAX_EVALUATION_CASE_JSON_BYTES",
    "MAX_EVALUATION_DATASET_JSON_BYTES",
    "MAX_EVALUATION_JSON_DEPTH",
    "MAX_EVALUATION_JSON_NODES",
    "MAX_EVALUATION_METRIC_NAME_CHARS",
    "MAX_EVALUATION_THRESHOLDS",
    "validate_evaluation_case_json",
]

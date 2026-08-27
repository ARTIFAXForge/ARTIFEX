from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from artifex.evaluation.input_limits import (
    EvaluationInputLimitError,
    MAX_EVALUATION_CASES,
    MAX_EVALUATION_DATASET_JSON_BYTES,
    MAX_EVALUATION_METRIC_NAME_CHARS,
    MAX_EVALUATION_THRESHOLDS,
    validate_evaluation_case_json,
)
from artifex.identity.types import WorkspaceContext
from artifex.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationDatasetStatus,
    EvaluationFailure,
    EvaluationRun,
    EvaluationRunStatus,
    EvaluationType,
)
from artifex.storage.postgres.evaluation import (
    EvaluationDatasetPage,
    EvaluationFailurePage,
    EvaluationRepository,
)


METRIC_POLICY_VERSION = "normalized_fact_set_v1"
DEFAULT_PRIMARY_METRIC = {
    EvaluationType.JD_PARSING.value: "f1",
    EvaluationType.RESUME_EXTRACTION.value: "f1",
    EvaluationType.MATCHING.value: "f1",
    EvaluationType.GRAPH_SCHEMA.value: "accuracy",
    EvaluationType.EVOLUTION.value: "accuracy",
}
DEFAULT_THRESHOLD = 0.90
_SPACE_PATTERN = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class EvaluationCaseInputData:
    case_id: str
    input_summary: str
    expected: dict[str, Any]
    actual: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CreateEvaluationDatasetCommand:
    workspace: WorkspaceContext
    dataset_name: str
    evaluation_type: str
    dataset_version: str
    prediction_model_version: str
    description: str | None
    cases: tuple[EvaluationCaseInputData, ...]


@dataclass(frozen=True, slots=True)
class ListEvaluationDatasetsQuery:
    workspace: WorkspaceContext
    page: int = 1
    page_size: int = 20
    evaluation_type: str | None = None
    status: str | None = None


@dataclass(frozen=True, slots=True)
class CreateEvaluationRunCommand:
    workspace: WorkspaceContext
    dataset_id: str
    evaluation_type: str
    model_version: str
    thresholds: dict[str, float] = field(default_factory=dict)
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class GetEvaluationRunQuery:
    workspace: WorkspaceContext
    run_id: str


@dataclass(frozen=True, slots=True)
class ListEvaluationFailuresQuery:
    workspace: WorkspaceContext
    run_id: str
    page: int = 1
    page_size: int = 20


class EvaluationDatasetNotFoundError(LookupError):
    pass


class EvaluationRunNotFoundError(LookupError):
    pass


class DuplicateEvaluationDatasetError(ValueError):
    def __init__(self, dataset_id: str) -> None:
        super().__init__(f"评测数据集已注册: {dataset_id}")
        self.dataset_id = dataset_id


class DuplicateEvaluationCaseError(ValueError):
    pass


class InvalidEvaluationContentError(ValueError):
    pass


class EvaluationTypeMismatchError(ValueError):
    pass


class EvaluationModelVersionMismatchError(ValueError):
    pass


class EvaluationDatasetArchivedError(ValueError):
    pass


class UnknownEvaluationMetricError(ValueError):
    pass


def _canonical_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _SPACE_PATTERN.sub(" ", value.strip()).casefold()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("评测内容不能包含 NaN 或 Infinity")
        return format(value, ".15g")
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _normalized_json_value(value: Any) -> Any:
    """Normalize nested JSON while retaining object/list correlation."""

    if isinstance(value, dict):
        return {
            str(key): _normalized_json_value(value[key])
            for key in sorted(value, key=str)
        }
    if isinstance(value, list):
        normalized = [_normalized_json_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ),
        )
    if isinstance(value, str):
        return _SPACE_PATTERN.sub(" ", value.strip()).casefold()
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("评测内容不能包含 NaN 或 Infinity")
    return value


def _fact_set(value: Any, path: str = "$") -> set[str]:
    if isinstance(value, dict):
        facts: set[str] = set()
        if not value:
            facts.add(f"{path}=<empty-object>")
            return facts
        for key in sorted(value):
            facts.update(_fact_set(value[key], f"{path}.{key}"))
        return facts
    if isinstance(value, list):
        if not value:
            return {f"{path}=<empty-array>"}
        facts: set[str] = set()
        for item in value:
            if isinstance(item, (dict, list)):
                canonical = json.dumps(
                    _normalized_json_value(item),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                facts.add(f"{path}[]={canonical}")
            else:
                facts.add(f"{path}[]={_canonical_scalar(item)}")
        return facts
    return {f"{path}={_canonical_scalar(value)}"}


def _dataset_digest(command: CreateEvaluationDatasetCommand) -> str:
    payload = {
        "dataset_name": command.dataset_name,
        "evaluation_type": command.evaluation_type,
        "dataset_version": command.dataset_version,
        "prediction_model_version": command.prediction_model_version,
        "cases": [
            {
                "case_id": case.case_id,
                "input_summary": case.input_summary,
                "expected": case.expected,
                "actual": case.actual,
                "metadata": case.metadata,
            }
            for case in sorted(command.cases, key=lambda item: item.case_id)
        ],
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _require_bounded_text(
    value: str | None,
    *,
    field_name: str,
    max_length: int,
    allow_none: bool = False,
) -> None:
    if value is None and allow_none:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > max_length
    ):
        raise InvalidEvaluationContentError(
            f"{field_name} 必须为 1-{max_length} 个字符"
        )


def _validate_dataset_workload(command: CreateEvaluationDatasetCommand) -> None:
    if not 1 <= len(command.cases) <= MAX_EVALUATION_CASES:
        raise InvalidEvaluationContentError(
            f"cases 必须为 1-{MAX_EVALUATION_CASES} 项"
        )
    _require_bounded_text(
        command.dataset_name,
        field_name="dataset_name",
        max_length=300,
    )
    _require_bounded_text(
        command.dataset_version,
        field_name="dataset_version",
        max_length=100,
    )
    _require_bounded_text(
        command.prediction_model_version,
        field_name="prediction_model_version",
        max_length=200,
    )
    _require_bounded_text(
        command.description,
        field_name="description",
        max_length=2_000,
        allow_none=True,
    )
    total_bytes = 0
    try:
        for index, case in enumerate(command.cases):
            _require_bounded_text(
                case.case_id,
                field_name=f"cases[{index}].case_id",
                max_length=100,
            )
            _require_bounded_text(
                case.input_summary,
                field_name=f"cases[{index}].input_summary",
                max_length=1_000,
            )
            total_bytes += validate_evaluation_case_json(
                expected=case.expected,
                actual=case.actual,
                metadata=case.metadata,
            )
            if total_bytes > MAX_EVALUATION_DATASET_JSON_BYTES:
                raise EvaluationInputLimitError(
                    "评测数据集的 expected/actual/metadata 合计不得超过 "
                    f"{MAX_EVALUATION_DATASET_JSON_BYTES} 字节"
                )
    except EvaluationInputLimitError as error:
        raise InvalidEvaluationContentError(str(error)) from error


def _validate_run_workload(command: CreateEvaluationRunCommand) -> None:
    _require_bounded_text(
        command.dataset_id,
        field_name="dataset_id",
        max_length=64,
    )
    _require_bounded_text(
        command.model_version,
        field_name="model_version",
        max_length=200,
    )
    _require_bounded_text(
        command.notes,
        field_name="notes",
        max_length=2_000,
        allow_none=True,
    )
    if len(command.thresholds) > MAX_EVALUATION_THRESHOLDS:
        raise InvalidEvaluationContentError(
            f"thresholds 最多允许 {MAX_EVALUATION_THRESHOLDS} 项"
        )
    for metric_name, threshold in command.thresholds.items():
        _require_bounded_text(
            metric_name,
            field_name="threshold metric name",
            max_length=MAX_EVALUATION_METRIC_NAME_CHARS,
        )
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise InvalidEvaluationContentError("threshold 必须在 0-1 之间")


@dataclass(frozen=True, slots=True)
class _MetricResult:
    metrics: dict[str, float]
    mismatches: tuple[tuple[EvaluationCase, int, int, int], ...]


def _calculate_metrics(cases: list[EvaluationCase]) -> _MetricResult:
    true_positive = 0
    false_positive = 0
    false_negative = 0
    exact_cases = 0
    mismatches: list[tuple[EvaluationCase, int, int, int]] = []
    repeat_numerator = 0
    repeat_denominator = 0

    for case in cases:
        expected_facts = _fact_set(case.expected)
        actual_facts = _fact_set(case.actual)
        case_tp = len(expected_facts & actual_facts)
        case_fp = len(actual_facts - expected_facts)
        case_fn = len(expected_facts - actual_facts)
        true_positive += case_tp
        false_positive += case_fp
        false_negative += case_fn
        if expected_facts == actual_facts:
            exact_cases += 1
        else:
            mismatches.append((case, case_tp, case_fp, case_fn))

        repeats = case.case_metadata.get("repeat_actuals")
        if isinstance(repeats, list):
            for repeated_actual in repeats:
                if not isinstance(repeated_actual, dict):
                    continue
                repeat_denominator += 1
                if _fact_set(repeated_actual) == actual_facts:
                    repeat_numerator += 1

    sample_count = len(cases)
    precision_denominator = true_positive + false_positive
    recall_denominator = true_positive + false_negative
    precision = true_positive / precision_denominator if precision_denominator else 1.0
    recall = true_positive / recall_denominator if recall_denominator else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    metrics = {
        "accuracy": exact_cases / sample_count if sample_count else 0.0,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "true_positive": float(true_positive),
        "false_positive": float(false_positive),
        "false_negative": float(false_negative),
        "exact_cases": float(exact_cases),
        "sample_count": float(sample_count),
        "f1_numerator": float(2 * true_positive),
        "f1_denominator": float(2 * true_positive + false_positive + false_negative),
    }
    if repeat_denominator:
        metrics.update(
            {
                "repeat_extraction_consistency": (
                    repeat_numerator / repeat_denominator
                ),
                "repeat_extraction_consistency_numerator": float(repeat_numerator),
                "repeat_extraction_consistency_denominator": float(repeat_denominator),
            }
        )
    return _MetricResult(
        metrics={key: round(value, 6) for key, value in metrics.items()},
        mismatches=tuple(mismatches),
    )


class EvaluationService:
    def __init__(self, repository: EvaluationRepository) -> None:
        self._repository = repository

    async def create_dataset(
        self,
        command: CreateEvaluationDatasetCommand,
    ) -> EvaluationDataset:
        _validate_dataset_workload(command)
        external_ids = [case.case_id for case in command.cases]
        if len(set(external_ids)) != len(external_ids):
            raise DuplicateEvaluationCaseError("同一数据集内 case_id 必须唯一")

        try:
            content_sha256 = _dataset_digest(command)
        except ValueError as exc:
            raise InvalidEvaluationContentError(
                "评测内容不能包含 NaN 或 Infinity"
            ) from exc
        except TypeError as exc:
            raise InvalidEvaluationContentError("评测内容必须是合法 JSON") from exc
        existing = await self._repository.find_dataset_by_identity(
            workspace_id=command.workspace.workspace_id,
            evaluation_type=command.evaluation_type,
            dataset_name=command.dataset_name,
            dataset_version=command.dataset_version,
            content_sha256=content_sha256,
        )
        if existing is not None:
            raise DuplicateEvaluationDatasetError(existing.dataset_id)

        dataset_id = f"eval_ds_{uuid4().hex[:16]}"
        now = datetime.now(timezone.utc)
        dataset = EvaluationDataset(
            workspace_id=command.workspace.workspace_id,
            dataset_id=dataset_id,
            dataset_name=command.dataset_name,
            evaluation_type=command.evaluation_type,
            dataset_version=command.dataset_version,
            prediction_model_version=command.prediction_model_version,
            description=command.description,
            sample_count=len(command.cases),
            status=EvaluationDatasetStatus.READY.value,
            content_sha256=content_sha256,
            created_at=now,
        )
        cases = [
            EvaluationCase(
                workspace_id=command.workspace.workspace_id,
                case_id=f"eval_case_{uuid4().hex[:16]}",
                dataset_id=dataset_id,
                external_case_id=case.case_id,
                input_summary=case.input_summary,
                expected=case.expected,
                actual=case.actual,
                case_metadata=case.metadata,
                created_at=now,
            )
            for case in sorted(command.cases, key=lambda item: item.case_id)
        ]
        self._repository.add_dataset(dataset)
        self._repository.add_cases(cases)
        try:
            await self._repository.flush()
        except IntegrityError:
            await self._repository.rollback()
            existing = await self._repository.find_dataset_by_identity(
                workspace_id=command.workspace.workspace_id,
                evaluation_type=command.evaluation_type,
                dataset_name=command.dataset_name,
                dataset_version=command.dataset_version,
                content_sha256=content_sha256,
            )
            if existing is not None:
                raise DuplicateEvaluationDatasetError(existing.dataset_id) from None
            raise
        return dataset

    async def list_datasets(
        self,
        query: ListEvaluationDatasetsQuery,
    ) -> EvaluationDatasetPage:
        return await self._repository.list_datasets(
            workspace_id=query.workspace.workspace_id,
            page=query.page,
            page_size=query.page_size,
            evaluation_type=query.evaluation_type,
            status=query.status,
        )

    async def create_run(
        self,
        command: CreateEvaluationRunCommand,
    ) -> EvaluationRun:
        _validate_run_workload(command)
        dataset = await self._repository.get_dataset(
            workspace_id=command.workspace.workspace_id,
            dataset_id=command.dataset_id,
            include_cases=True,
        )
        if dataset is None:
            raise EvaluationDatasetNotFoundError(command.dataset_id)
        if dataset.status != EvaluationDatasetStatus.READY.value:
            raise EvaluationDatasetArchivedError(command.dataset_id)
        if dataset.evaluation_type != command.evaluation_type:
            raise EvaluationTypeMismatchError(
                f"数据集类型为 {dataset.evaluation_type}，请求类型为 {command.evaluation_type}"
            )
        if dataset.prediction_model_version != command.model_version:
            raise EvaluationModelVersionMismatchError(
                "运行 model_version 必须与数据集 actual 输出的 prediction_model_version 一致"
            )

        metric_result = _calculate_metrics(list(dataset.cases))
        primary_metric = DEFAULT_PRIMARY_METRIC[command.evaluation_type]
        thresholds = {
            primary_metric: DEFAULT_THRESHOLD,
            **command.thresholds,
        }
        unknown_metrics = sorted(set(thresholds) - set(metric_result.metrics))
        if unknown_metrics:
            raise UnknownEvaluationMetricError(
                f"阈值引用了未计算指标: {', '.join(unknown_metrics)}"
            )

        now = datetime.now(timezone.utc)
        run_id = f"eval_run_{uuid4().hex[:16]}"
        passed = all(
            metric_result.metrics[key] >= threshold
            for key, threshold in thresholds.items()
        )
        run = EvaluationRun(
            workspace_id=command.workspace.workspace_id,
            run_id=run_id,
            dataset_id=dataset.dataset_id,
            evaluation_type=command.evaluation_type,
            model_version=command.model_version,
            status=EvaluationRunStatus.SUCCEEDED.value,
            metrics=metric_result.metrics,
            thresholds=thresholds,
            primary_metric=primary_metric,
            metric_policy_version=METRIC_POLICY_VERSION,
            sample_count=dataset.sample_count,
            passed=passed,
            notes=command.notes,
            error_message=None,
            started_at=now,
            finished_at=now,
            created_at=now,
        )
        failures = [
            EvaluationFailure(
                workspace_id=command.workspace.workspace_id,
                failure_id=f"eval_failure_{uuid4().hex[:16]}",
                run_id=run_id,
                case_id=case.case_id,
                input_summary=case.input_summary,
                expected=case.expected,
                actual=case.actual,
                error_type="fact_mismatch",
                note=f"matched={case_tp}, unexpected={case_fp}, missing={case_fn}",
                created_at=now,
            )
            for case, case_tp, case_fp, case_fn in metric_result.mismatches
        ]
        self._repository.add_run(run)
        self._repository.add_failures(failures)
        await self._repository.flush()
        return run

    async def get_run(
        self,
        query: GetEvaluationRunQuery,
    ) -> EvaluationRun | None:
        return await self._repository.get_run(
            workspace_id=query.workspace.workspace_id,
            run_id=query.run_id,
        )

    async def list_failures(
        self,
        query: ListEvaluationFailuresQuery,
    ) -> EvaluationFailurePage:
        run = await self._repository.get_run(
            workspace_id=query.workspace.workspace_id,
            run_id=query.run_id,
        )
        if run is None:
            raise EvaluationRunNotFoundError(query.run_id)
        return await self._repository.list_failures(
            workspace_id=query.workspace.workspace_id,
            run_id=query.run_id,
            page=query.page,
            page_size=query.page_size,
        )


__all__ = [
    "CreateEvaluationDatasetCommand",
    "CreateEvaluationRunCommand",
    "DEFAULT_PRIMARY_METRIC",
    "DuplicateEvaluationCaseError",
    "DuplicateEvaluationDatasetError",
    "EvaluationCaseInputData",
    "EvaluationDatasetArchivedError",
    "EvaluationDatasetNotFoundError",
    "EvaluationModelVersionMismatchError",
    "EvaluationRunNotFoundError",
    "EvaluationService",
    "EvaluationTypeMismatchError",
    "GetEvaluationRunQuery",
    "ListEvaluationDatasetsQuery",
    "ListEvaluationFailuresQuery",
    "METRIC_POLICY_VERSION",
    "InvalidEvaluationContentError",
    "UnknownEvaluationMetricError",
]

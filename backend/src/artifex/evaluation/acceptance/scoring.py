"""Score one phase of an acceptance run with the frozen semantic scorer.

The full package scorer (:func:`evaluate_acceptance_package`) grades all three
phases at once and expects every prediction file to exist.  The evaluation page
runs one phase per run, usually on a sample, so this module grades a single
phase and restricts the frozen expectations to the cases that were actually
run.  The scoring rules themselves are unchanged: same policy version, same
frozen taxonomy, same thresholds, and missing predictions still count as
misses inside the sampled denominator.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from artifex.evaluation.semantic_acceptance import (
    POLICY_VERSION,
    FrozenTaxonomy,
    collect_unmapped_diagnostics,
    load_expected_records,
    load_frozen_manifest,
    load_prediction_map,
    score_jd_predictions,
    score_matching_predictions,
    score_resume_predictions,
)


PHASE_METRICS: dict[str, str] = {
    "jd": "jd_semantic_accuracy",
    "resume": "resume_semantic_accuracy",
    "matching": "matching_accuracy",
}
# The report key that carries the gated metric for each phase.
_PHASE_REPORT_VALUE_KEY: dict[str, str] = {
    "jd": "semantic_accuracy",
    "resume": "semantic_accuracy",
    "matching": "accuracy",
}


@dataclass(frozen=True, slots=True)
class AcceptancePhaseScore:
    phase: str
    metric_name: str
    value: float
    threshold: float
    passed: bool
    sample_count: int
    policy_version: str
    dataset_id: str | None
    dataset_version: str | None
    report: dict[str, Any]
    unmapped_diagnostics: list[dict[str, str]]

    @property
    def metrics(self) -> dict[str, float]:
        """Flat numeric metrics for persistence: the gate plus the report's floats."""
        flat: dict[str, float] = {self.metric_name: self.value}
        for key, value in self.report.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            flat.setdefault(key, float(value))
        return flat


def score_acceptance_phase(
    dataset_dir: Path,
    predictions_dir: Path,
    phase: str,
    *,
    case_ids: Collection[str] | None = None,
) -> AcceptancePhaseScore:
    """Grade ``{phase}_predictions.jsonl`` against the frozen expectations.

    ``case_ids`` restricts the denominator to the sampled cases; ``None`` scores
    the whole frozen set.  A sampled score is a regression signal for that
    sample only and must be labelled as such by the caller.
    """
    if phase not in PHASE_METRICS:
        raise ValueError(f"unknown acceptance phase: {phase!r}")
    manifest, thresholds = load_frozen_manifest(dataset_dir)
    taxonomy = FrozenTaxonomy.from_path(dataset_dir / "taxonomy.json")
    expected = load_expected_records(dataset_dir / "expected" / f"{phase}_expected.jsonl")
    if case_ids is not None:
        selected = {str(value) for value in case_ids}
        expected = [record for record in expected if str(record["case_id"]) in selected]
        if not expected:
            raise ValueError("采样的 case_id 没有一个出现在冻结的期望文件里")
    predictions = load_prediction_map(predictions_dir / f"{phase}_predictions.jsonl")
    scored_ids = {str(record["case_id"]) for record in expected}
    predictions = {
        case_id: prediction
        for case_id, prediction in predictions.items()
        if case_id in scored_ids
    }

    if phase == "jd":
        report = score_jd_predictions(expected, predictions, taxonomy)
        diagnostics = collect_unmapped_diagnostics(predictions, {}, {}, taxonomy)
    elif phase == "resume":
        report = score_resume_predictions(expected, predictions, taxonomy)
        diagnostics = collect_unmapped_diagnostics({}, predictions, {}, taxonomy)
    else:
        report = score_matching_predictions(expected, predictions, taxonomy)
        diagnostics = collect_unmapped_diagnostics({}, {}, predictions, taxonomy)

    metric_name = PHASE_METRICS[phase]
    value = float(report[_PHASE_REPORT_VALUE_KEY[phase]])
    threshold = float(thresholds[metric_name])
    return AcceptancePhaseScore(
        phase=phase,
        metric_name=metric_name,
        value=value,
        threshold=threshold,
        passed=value >= threshold,
        sample_count=int(report.get("sample_count") or len(expected)),
        policy_version=POLICY_VERSION,
        dataset_id=(
            str(manifest["dataset_id"]) if manifest.get("dataset_id") is not None else None
        ),
        dataset_version=(
            str(manifest["dataset_version"])
            if manifest.get("dataset_version") is not None
            else None
        ),
        report=report,
        unmapped_diagnostics=diagnostics,
    )


__all__ = [
    "PHASE_METRICS",
    "AcceptancePhaseScore",
    "score_acceptance_phase",
]

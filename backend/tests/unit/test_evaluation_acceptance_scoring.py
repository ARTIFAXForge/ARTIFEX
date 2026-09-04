from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from artifex.evaluation.acceptance.scoring import (
    PHASE_METRICS,
    score_acceptance_phase,
)
from artifex.evaluation.semantic_acceptance import POLICY_VERSION


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"
EXAMPLE_PREDICTIONS = DATASET_DIR / "examples" / "semantic_equivalent_predictions"


def test_single_phase_scoring_restricts_the_denominator_to_the_sample() -> None:
    score = score_acceptance_phase(
        DATASET_DIR,
        EXAMPLE_PREDICTIONS,
        "jd",
        case_ids=["jd_001", "jd_002", "jd_003", "jd_004", "jd_005"],
    )

    assert score.metric_name == PHASE_METRICS["jd"]
    assert score.value == 1.0
    assert score.threshold == 0.9
    assert score.passed is True
    assert score.sample_count == 5
    assert score.policy_version == POLICY_VERSION
    assert score.dataset_id == "xh-202621-acceptance-v1"
    assert score.report["failure_count"] == 0
    assert score.unmapped_diagnostics == []
    # Counts never masquerade as rates; the gate metric leads the flat view.
    assert score.metrics[PHASE_METRICS["jd"]] == 1.0
    assert score.metrics["semantic_accuracy"] == 1.0
    assert score.metrics["sample_count"] == 5.0


def test_full_matching_phase_uses_the_accuracy_gate() -> None:
    score = score_acceptance_phase(DATASET_DIR, EXAMPLE_PREDICTIONS, "matching")

    assert score.metric_name == "matching_accuracy"
    assert score.value == 1.0
    assert score.sample_count == 100
    assert "macro_f1" in score.metrics


def test_missing_predictions_inside_the_sample_still_count_as_misses(
    tmp_path: Path,
) -> None:
    predictions_dir = tmp_path / "predictions"
    predictions_dir.mkdir()
    example = (EXAMPLE_PREDICTIONS / "resume_predictions.jsonl").read_text(
        encoding="utf-8"
    )
    kept = [
        line
        for line in example.splitlines()
        if line.strip() and json.loads(line)["case_id"] != "resume_002"
    ]
    (predictions_dir / "resume_predictions.jsonl").write_text(
        "\n".join(kept) + "\n", encoding="utf-8"
    )

    score = score_acceptance_phase(
        DATASET_DIR,
        predictions_dir,
        "resume",
        case_ids=["resume_001", "resume_002"],
    )

    assert score.sample_count == 2
    assert score.value < 1.0
    assert score.passed is False
    failures = {item["case_id"]: item for item in score.report["failures"]}
    assert failures["resume_002"]["missing_prediction"] is True


def test_unknown_phase_and_empty_sample_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown acceptance phase"):
        score_acceptance_phase(DATASET_DIR, EXAMPLE_PREDICTIONS, "graph")
    with pytest.raises(ValueError, match="case_id"):
        score_acceptance_phase(
            DATASET_DIR, EXAMPLE_PREDICTIONS, "jd", case_ids=["not_a_case"]
        )


def test_scoring_refuses_a_dataset_whose_frozen_hashes_drifted(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "dataset"
    shutil.copytree(DATASET_DIR, dataset_dir)
    taxonomy = dataset_dir / "taxonomy.json"
    taxonomy.write_text(taxonomy.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="哈希"):
        score_acceptance_phase(dataset_dir, EXAMPLE_PREDICTIONS, "jd")

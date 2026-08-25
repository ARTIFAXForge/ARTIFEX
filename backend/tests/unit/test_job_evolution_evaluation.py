"""岗位能力演化离线评测集、指标与回归基准测试。"""

from __future__ import annotations

from pathlib import Path

from artifex.evaluation.job_evolution import (
    evaluate_profiles,
    load_evaluation_dataset,
    render_markdown,
)


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/job_evolution_golden.json"


def test_job_evolution_dataset_is_valid_and_covers_failure_modes() -> None:
    dataset = load_evaluation_dataset(FIXTURE)
    scenario_ids = {scenario.scenario_id for scenario in dataset.scenarios}
    assert dataset.schema_version == "job-evolution-eval/1.0"
    assert len(dataset.digest) == 64
    assert {
        "clear_balanced",
        "threshold_crossing",
        "low_prevalence_trap",
        "large_n_trivial_effect",
        "many_stable_skills",
        "mixed_many_skills",
        "unequal_windows",
        "thirty_posting_power",
        "small_sample_no_count_gate",
    } == scenario_ids


def test_count_free_profile_improves_precision_without_losing_recall() -> None:
    report = evaluate_profiles(load_evaluation_dataset(FIXTURE))
    assert report["dataset"]["example_count"] == 10250
    legacy = report["profiles"]["legacy-1.0"]["overall"]
    count_free = report["profiles"]["count-free-1.3"]["overall"]

    assert count_free["change_precision"] > legacy["change_precision"]
    assert (
        count_free["stable_false_positive_rate"] < legacy["stable_false_positive_rate"]
    )
    assert count_free["change_precision"] > 0.98
    assert count_free["change_recall"] > 0.95
    assert count_free["change_f1"] > 0.97
    assert count_free["stable_false_positive_rate"] < 0.01
    assert count_free["change_f1"] > legacy["change_f1"]
    assert report["quality_gates"]["passed"] is True
    assert all(gate["passed"] for gate in report["quality_gates"]["metrics"].values())

    markdown = render_markdown(report)
    assert "legacy-1.0" in markdown
    assert "count-free-1.3" in markdown
    assert "质量门槛" in markdown
    assert "合成运营评测" in markdown

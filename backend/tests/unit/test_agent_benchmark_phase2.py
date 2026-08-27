from artifex.agent_benchmark.phase2 import PHASE2_SCENARIOS, phase2_cases


def test_phase2_scenarios_cover_required_runtime_regressions() -> None:
    assert [scenario.task_id for scenario in PHASE2_SCENARIOS] == [
        "phase2_worker_restart",
        "phase2_checkpoint_recovery",
        "phase2_lease_expired",
        "phase2_cancelled_run",
        "phase2_duplicate_event",
        "phase2_duplicate_action",
    ]
    assert len(phase2_cases()) == len(PHASE2_SCENARIOS)
    assert all(case.category == "regression" for case in phase2_cases())

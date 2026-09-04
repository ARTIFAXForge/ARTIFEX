from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from artifex.evaluation.acceptance import worker as worker_module
from artifex.evaluation.acceptance.runner import (
    AcceptancePhaseProgress,
    AcceptanceRunOptions,
)
from artifex.evaluation.acceptance.scoring import AcceptancePhaseScore
from artifex.evaluation.acceptance.worker import EvaluationAcceptanceWorker
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceClaim,
    EvaluationAcceptanceRepository,
)


class _FakeBegin:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _FakeSession:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    def begin(self) -> _FakeBegin:
        return _FakeBegin()


class _FakeState:
    def __init__(self, claim: EvaluationAcceptanceClaim | None) -> None:
        self.claims = [claim] if claim is not None else []
        self.run = SimpleNamespace(
            status="running",
            progress={},
            total_cases=claim.total_cases if claim else 0,
            completed_cases=0,
            failed_cases=0,
            metrics={},
            thresholds={},
            primary_metric="",
            metric_policy_version="",
            passed=None,
            report=None,
            prediction_sha256={},
            llm_profile={},
            effective_model=None,
            error_message=None,
            finished_at=None,
            locked_by="worker-test",
            locked_until=datetime.now(UTC),
        )
        self.progress_writes: list[dict[str, dict[str, int]]] = []
        self.released = False


def _install_fake_repository(
    monkeypatch: pytest.MonkeyPatch,
    state: _FakeState,
) -> None:
    class FakeRepository:
        def __init__(self, _session: object) -> None:
            pass

        async def requeue_expired(self, *, max_attempts: int) -> tuple[int, int]:
            return (0, 0)

        async def claim_next(
            self, *, worker_id: str, lease_seconds: float
        ) -> EvaluationAcceptanceClaim | None:
            return state.claims.pop(0) if state.claims else None

        async def lock_owned(
            self, *, run_id: str, worker_id: str, attempt_count: int
        ) -> Any:
            if state.run.status != "running" or state.run.locked_by != worker_id:
                return None
            return state.run

        async def renew_lease(self, **_kwargs: object) -> bool:
            return True

        async def release(self, **_kwargs: object) -> bool:
            state.released = True
            state.run.status = "pending"
            return True

        @staticmethod
        def apply_progress(run: Any, progress: dict[str, dict[str, int]]) -> None:
            state.progress_writes.append(json.loads(json.dumps(progress)))
            EvaluationAcceptanceRepository.apply_progress(run, progress)

    monkeypatch.setattr(worker_module, "EvaluationAcceptanceRepository", FakeRepository)
    monkeypatch.setattr(worker_module, "set_workspace_scope", lambda *_a, **_k: None)
    monkeypatch.setattr(
        worker_module, "set_workspace_scope_bypass", lambda *_a, **_k: None
    )


def _settings(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        evaluation_acceptance_poll_interval_seconds=0.01,
        evaluation_acceptance_lease_seconds=60.0,
        evaluation_acceptance_lease_renew_interval_seconds=30.0,
        evaluation_acceptance_max_attempts=3,
        evaluation_acceptance_dataset_dir=tmp_path / "dataset",
        evaluation_acceptance_resume_dataset_dir=None,
        evaluation_acceptance_field_catalog=tmp_path / "fields.yaml",
        evaluation_acceptance_jd_profile_scenario="job_extraction",
        evaluation_acceptance_resume_profile_scenario="resume_extraction",
        evaluation_acceptance_jd_concurrency=3,
        evaluation_acceptance_resume_concurrency=2,
        evaluation_acceptance_jd_max_output_tokens=1_000,
        evaluation_acceptance_resume_max_output_tokens=2_000,
    )


def _claim(tmp_path: Path, *, phase: str = "matching", attempt_count: int = 1) -> EvaluationAcceptanceClaim:
    return EvaluationAcceptanceClaim(
        run_id="eval_acc_1",
        workspace_id="ws_eval",
        phase=phase,
        sample_limit=2,
        concurrency=40,
        profile_scenario="resume_extraction",
        requested_model="resume/large",
        run_dir=str(tmp_path / "run"),
        attempt_count=attempt_count,
        total_cases=4,
    )


def _score(phase: str) -> AcceptancePhaseScore:
    return AcceptancePhaseScore(
        phase=phase,
        metric_name="matching_accuracy",
        value=0.5,
        threshold=0.9,
        passed=False,
        sample_count=2,
        policy_version="xh-202621-semantic-acceptance/1.3.0",
        dataset_id="xh-202621-acceptance-v1",
        dataset_version="1.0.2",
        report={
            "accuracy": 0.5,
            "macro_f1": 0.4,
            "sample_count": 2,
            "failure_count": 1,
            "failures": [
                {
                    "case_id": "match_002",
                    "score": 0.2,
                    "components": {"match_level": 0.0},
                    "missing_prediction": True,
                }
            ],
        },
        unmapped_diagnostics=[{"case_id": "match_002", "surface_form": "x"}],
    )


def test_build_options_uses_the_resume_dataset_override(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.evaluation_acceptance_resume_dataset_dir = tmp_path / "resume-smoke"
    worker = EvaluationAcceptanceWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type,return-value]
        settings,  # type: ignore[arg-type]
        worker_id="worker-test",
    )

    options = worker._build_options(_claim(tmp_path, phase="resume"))

    assert options.dataset_dir == tmp_path / "resume-smoke"


def test_run_once_drives_the_runner_persists_progress_and_scores(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim = _claim(tmp_path)
    state = _FakeState(claim)
    _install_fake_repository(monkeypatch, state)
    seen_options: list[AcceptanceRunOptions] = []
    scored: list[tuple[Path, Path, str, list[str] | None]] = []

    async def fake_runner(
        options: AcceptanceRunOptions,
        *,
        settings: object,
        on_progress: Any,
    ) -> dict[str, Any]:
        seen_options.append(options)
        await on_progress(
            AcceptancePhaseProgress(
                phase="resume", finished=2, total=2, succeeded=1, failed=1
            )
        )
        await on_progress(
            AcceptancePhaseProgress(
                phase="matching", finished=2, total=2, succeeded=1, failed=1
            )
        )
        run_dir = options.run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "matching_predictions.jsonl").write_text(
            json.dumps(
                {
                    "case_id": "match_002",
                    "prediction": {},
                    "metadata": {
                        "status": "failed",
                        "error_type": "MissingResumePrediction",
                        "error": "no resume",
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        return {
            "case_ids": {"resume": ["resume_001", "resume_002"], "matching": ["match_001", "match_002"]},
            "effective_models": {"jd": "jd/default", "resume": "resume/large"},
            "profiles": {"resume": {"model": "resume/large", "provider_id": "acceptance"}},
            "prediction_sha256": {"resume": "a" * 64, "matching": "b" * 64},
            "counts": {"matching": {"total": 2, "succeeded": 1, "failed": 1}},
        }

    def fake_scorer(dataset_dir: Path, run_dir: Path, phase: str, *, case_ids: Any) -> AcceptancePhaseScore:
        scored.append((dataset_dir, run_dir, phase, list(case_ids) if case_ids else None))
        return _score(phase)

    worker = EvaluationAcceptanceWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type,return-value]
        _settings(tmp_path),  # type: ignore[arg-type]
        runner=fake_runner,
        scorer=fake_scorer,
        worker_id="worker-test",
    )

    assert asyncio.run(worker.run_once()) is True
    assert asyncio.run(worker.run_once()) is False

    options = seen_options[0]
    assert options.phases == ("matching",)
    assert options.matching_limit == 2
    assert (options.jd_limit, options.resume_limit) == (None, None)
    assert options.derive_resume_cases_from_matching is True
    assert options.model == "resume/large"
    assert options.run_dir == tmp_path / "run"
    assert options.jd_profile_scenario == "job_extraction"
    assert options.resume_profile_scenario == "resume_extraction"
    assert (options.jd_concurrency, options.resume_concurrency) == (40, 40)
    assert options.retry_failed is False
    assert options.extra_context["evaluation_acceptance_run_id"] == "eval_acc_1"

    assert scored == [
        (tmp_path / "dataset", tmp_path / "run", "matching", ["match_001", "match_002"])
    ]
    assert state.progress_writes[0] == {
        "resume": {"finished": 2, "total": 2, "succeeded": 1, "failed": 1}
    }
    run = state.run
    assert run.status == "succeeded"
    assert (run.completed_cases, run.failed_cases, run.total_cases) == (4, 2, 4)
    assert run.metrics == {"matching_accuracy": 0.5, "accuracy": 0.5, "macro_f1": 0.4}
    assert run.thresholds == {"matching_accuracy": 0.9}
    assert run.primary_metric == "matching_accuracy"
    assert run.passed is False
    assert run.effective_model == "resume/large"
    assert run.llm_profile == {"model": "resume/large", "provider_id": "acceptance"}
    assert run.prediction_sha256 == {"resume": "a" * 64, "matching": "b" * 64}
    assert run.locked_by is None and run.locked_until is None
    assert run.finished_at is not None
    failure = run.report["failures"][0]
    assert failure["case_id"] == "match_002"
    assert failure["error_type"] == "MissingResumePrediction"
    assert failure["error"] == "no resume"
    assert run.report["unmapped_count"] == 1
    assert run.report["scored_case_ids"] == ["match_001", "match_002"]
    assert run.report["inference_counts"] == {"total": 2, "succeeded": 1, "failed": 1}


def test_runner_failure_marks_the_run_failed_with_the_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim = _claim(tmp_path, phase="jd", attempt_count=2)
    state = _FakeState(claim)
    _install_fake_repository(monkeypatch, state)
    seen_options: list[AcceptanceRunOptions] = []

    async def failing_runner(options: AcceptanceRunOptions, **_kwargs: Any) -> dict[str, Any]:
        seen_options.append(options)
        raise RuntimeError("provider exploded")

    worker = EvaluationAcceptanceWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type,return-value]
        _settings(tmp_path),  # type: ignore[arg-type]
        runner=failing_runner,
        scorer=lambda *_a, **_k: _score("jd"),
        worker_id="worker-test",
    )

    assert asyncio.run(worker.run_once()) is True

    assert seen_options[0].phases == ("jd",)
    assert seen_options[0].jd_limit == 2
    # A second attempt resumes the state files and only redoes failed cases.
    assert seen_options[0].retry_failed is True
    assert state.run.status == "failed"
    assert state.run.error_message == "RuntimeError: provider exploded"
    assert state.run.finished_at is not None
    assert state.run.locked_by is None


def test_lost_lease_stops_the_attempt_without_writing_a_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim = _claim(tmp_path)
    state = _FakeState(claim)
    _install_fake_repository(monkeypatch, state)

    async def runner_that_loses_the_lease(
        options: AcceptanceRunOptions, *, settings: object, on_progress: Any
    ) -> dict[str, Any]:
        state.run.locked_by = "another-worker"
        await on_progress(
            AcceptancePhaseProgress(
                phase="matching", finished=1, total=2, succeeded=1, failed=0
            )
        )
        raise AssertionError("progress must raise once the lease is gone")

    worker = EvaluationAcceptanceWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type,return-value]
        _settings(tmp_path),  # type: ignore[arg-type]
        runner=runner_that_loses_the_lease,
        scorer=lambda *_a, **_k: _score("matching"),
        worker_id="worker-test",
    )

    assert asyncio.run(worker.run_once()) is True

    assert state.run.status == "running"
    assert state.run.passed is None
    assert state.run.error_message is None


def test_stop_ends_the_polling_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _FakeState(None)
    _install_fake_repository(monkeypatch, state)
    worker = EvaluationAcceptanceWorker(
        lambda: _FakeSession(),  # type: ignore[arg-type,return-value]
        _settings(tmp_path),  # type: ignore[arg-type]
        worker_id="worker-test",
    )

    async def run_then_stop() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(0.05)
        worker.stop()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(run_then_stop())

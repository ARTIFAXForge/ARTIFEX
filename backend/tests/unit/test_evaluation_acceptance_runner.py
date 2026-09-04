from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.evaluation.acceptance import runner as runner_module
from artifex.evaluation.acceptance.runner import (
    AcceptanceModelNotAllowedError,
    AcceptancePhaseProgress,
    AcceptanceRunOptions,
    MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
    PhaseStateWriter,
    _emit_progress,
    _run_bounded,
    read_matching_resume_case_ids,
    resolve_acceptance_profile,
    run_acceptance,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"


def _profile(
    model: str,
    *,
    name: str = "",
    provider_id: str = "acceptance",
    base_url: str = "https://acceptance.example.test/v1",
) -> LLMProfileSettings:
    return LLMProfileSettings(
        profile_id=f"acceptance/{model}",
        provider_id=provider_id,
        catalog_model_id=model,
        name=name,
        base_url=base_url,
        api_key=SecretStr("literal-key"),
        model=model,
        timeout_seconds=30,
        max_retries=1,
        temperature=0,
    )


def _settings(
    default: LLMProfileSettings,
    *siblings: LLMProfileSettings,
) -> Settings:
    settings = MagicMock(spec=Settings)
    settings.llm_profile.return_value = default
    settings.llm_available_models.return_value = (default, *siblings)
    return settings


def test_resolve_profile_keeps_scenario_default_without_override() -> None:
    default = _profile("upstream/default")
    settings = _settings(default, _profile("upstream/fast"))

    assert resolve_acceptance_profile(settings, "resume_extraction", None) is default
    assert resolve_acceptance_profile(settings, "resume_extraction", "  ") is default
    settings.llm_profile.assert_called_with("resume_extraction")


def test_resolve_profile_accepts_only_allow_listed_sibling_models() -> None:
    default = _profile("upstream/default")
    fast = _profile("upstream/fast")
    settings = _settings(default, fast)

    assert resolve_acceptance_profile(settings, "job_extraction", "upstream/fast") is fast
    with pytest.raises(AcceptanceModelNotAllowedError) as excinfo:
        resolve_acceptance_profile(settings, "job_extraction", "upstream/other")
    assert excinfo.value.model == "upstream/other"
    assert excinfo.value.scenario == "job_extraction"


def test_run_options_reject_concurrency_above_the_shared_limit(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="1 到 40"):
        AcceptanceRunOptions(
            dataset_dir=DATASET_DIR,
            run_dir=tmp_path / "run",
            jd_concurrency=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY + 1,
        )


def test_matching_resume_case_ids_follow_the_matching_sample_order() -> None:
    ids = read_matching_resume_case_ids(DATASET_DIR, limit=3)

    assert ids == ("resume_001", "resume_002", "resume_003")
    assert len(read_matching_resume_case_ids(DATASET_DIR)) == 100


def test_bounded_runner_reports_progress_with_success_and_failure_counts(
    tmp_path: Path,
) -> None:
    writer = PhaseStateWriter(tmp_path / "state" / "jd_state.jsonl")
    records = [{"case_id": "a"}, {"case_id": "b"}, {"case_id": "c"}]
    events: list[AcceptancePhaseProgress] = []

    async def worker(record: Mapping[str, Any]) -> None:
        status = "failed" if record["case_id"] == "b" else "succeeded"
        await writer.append({"case_id": record["case_id"], "status": status})

    async def on_progress(event: AcceptancePhaseProgress) -> None:
        events.append(event)

    asyncio.run(
        _run_bounded(
            records,
            concurrency=2,
            completed=set(),
            worker=worker,
            phase="jd",
            writer=writer,
            on_progress=on_progress,
        )
    )

    assert [event.finished for event in events] == [1, 2, 3]
    final = events[-1]
    assert (final.phase, final.total, final.succeeded, final.failed) == ("jd", 3, 2, 1)
    assert {event.case_id for event in events} == {"a", "b", "c"}


def test_progress_is_silent_without_a_callback(tmp_path: Path) -> None:
    writer = PhaseStateWriter(tmp_path / "state" / "resume_state.jsonl")

    asyncio.run(
        _emit_progress(
            None,
            phase="resume",
            records=[{"case_id": "x"}],
            writer=writer,
            case_id="x",
        )
    )


def test_matching_run_extracts_only_the_sampled_resumes_and_scores_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resume_calls: list[list[str]] = []
    events: list[AcceptancePhaseProgress] = []

    async def fake_resume_phase(
        records: Sequence[Mapping[str, Any]],
        *,
        writer: PhaseStateWriter,
        on_progress: Any = None,
        **_kwargs: Any,
    ) -> None:
        resume_calls.append([str(record["case_id"]) for record in records])
        for record in records:
            await writer.append(
                {
                    "case_id": record["case_id"],
                    "status": "succeeded",
                    "prediction": {"skills": [{"concept_id": "skill_java"}]},
                    "raw_result": {},
                    "elapsed_seconds": 0.0,
                }
            )
            await _emit_progress(
                on_progress,
                phase="resume",
                records=records,
                writer=writer,
                case_id=str(record["case_id"]),
            )

    async def fail_if_called(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the jd phase must not run for a matching run")

    monkeypatch.setattr(runner_module, "_run_resume_phase", fake_resume_phase)
    monkeypatch.setattr(runner_module, "_run_jd_phase", fail_if_called)

    async def on_progress(event: AcceptancePhaseProgress) -> None:
        events.append(event)

    default = _profile("upstream/default", name="Default")
    options = AcceptanceRunOptions(
        dataset_dir=DATASET_DIR,
        run_dir=tmp_path / "run",
        phases=("matching",),
        matching_limit=3,
        # Explicit resume limits must not starve matching cases of resumes.
        resume_limit=1,
        derive_resume_cases_from_matching=True,
        model="upstream/default",
        extra_context={"evaluation_acceptance_run_id": "eval_acc_test"},
    )

    context = asyncio.run(
        run_acceptance(options, settings=_settings(default), on_progress=on_progress)
    )

    assert resume_calls == [["resume_001", "resume_002", "resume_003"]]
    assert context["requested_phases"] == ["resume", "matching"]
    assert context["case_ids"]["matching"] == ["match_001", "match_002", "match_003"]
    assert context["case_ids"]["resume"] == ["resume_001", "resume_002", "resume_003"]
    assert context["counts"]["matching"] == {"total": 3, "succeeded": 3, "failed": 0}
    assert context["requested_model"] == "upstream/default"
    assert context["effective_models"] == {
        "jd": "upstream/default",
        "resume": "upstream/default",
    }
    assert context["evaluation_acceptance_run_id"] == "eval_acc_test"
    assert context["status"] == "predictions_locked"
    assert "api_key" not in json.dumps(context["profiles"])

    predictions = [
        json.loads(line)
        for line in (tmp_path / "run" / "matching_predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert [item["case_id"] for item in predictions] == [
        "match_001",
        "match_002",
        "match_003",
    ]
    assert all(item["prediction"]["match_level"] for item in predictions)

    by_phase = {event.phase: event for event in events}
    assert by_phase["resume"].finished == 3
    assert (by_phase["matching"].finished, by_phase["matching"].total) == (3, 3)
    assert by_phase["matching"].succeeded == 3


def test_resume_run_does_not_apply_resume_model_override_to_unused_jd_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A phase-scoped MiMo override must work when JD uses another provider."""
    jd_default = _profile(
        "gemini-3.5-flash",
        name="QuickRouter Gemini",
        provider_id="quickrouter",
        base_url="https://api.quickrouter.example.test/v1",
    )
    resume_default = _profile(
        "mimo-v2.5",
        name="MiMo v2.5",
        provider_id="mimo",
        base_url="https://api.mimo.example.test/v1",
    )
    settings = MagicMock(spec=Settings)
    settings.llm_profile.side_effect = {
        "acceptance_jd": jd_default,
        "acceptance_resume": resume_default,
    }.get
    settings.llm_available_models.side_effect = {
        "acceptance_jd": (jd_default,),
        "acceptance_resume": (resume_default,),
    }.get

    async def fake_resume_phase(
        records: Sequence[Mapping[str, Any]],
        *,
        writer: PhaseStateWriter,
        **_kwargs: Any,
    ) -> None:
        for record in records:
            await writer.append(
                {
                    "case_id": str(record["case_id"]),
                    "status": "succeeded",
                    "prediction": {"skills": []},
                    "raw_result": {},
                    "elapsed_seconds": 0.0,
                }
            )

    monkeypatch.setattr(runner_module, "_run_resume_phase", fake_resume_phase)

    options = AcceptanceRunOptions(
        dataset_dir=DATASET_DIR,
        run_dir=tmp_path / "run",
        phases=("resume",),
        resume_limit=1,
        jd_profile_scenario="acceptance_jd",
        resume_profile_scenario="acceptance_resume",
        model="mimo-v2.5",
    )

    context = asyncio.run(run_acceptance(options, settings=settings))

    assert context["requested_model"] == "mimo-v2.5"
    assert context["effective_models"] == {
        "jd": "gemini-3.5-flash",
        "resume": "mimo-v2.5",
    }
    assert context["counts"]["resume"] == {
        "total": 1,
        "succeeded": 1,
        "failed": 0,
    }

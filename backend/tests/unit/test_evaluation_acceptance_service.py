from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.evaluation.acceptance.service import (
    SAMPLE_LIMITS,
    AcceptanceConcurrencyError,
    AcceptanceDatasetUnavailableError,
    AcceptanceModelNotAllowedError,
    AcceptanceRunActiveError,
    AcceptanceRunNotFoundError,
    AcceptanceSampleLimitError,
    CreateAcceptanceRunCommand,
    EvaluationAcceptanceService,
    GetAcceptanceRunQuery,
    ListAcceptanceRunsQuery,
)
from artifex.evaluation.semantic_acceptance import POLICY_VERSION
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceRepository,
    EvaluationAcceptanceRunPage,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"
RESUME_SMOKE_DATASET_DIR = REPOSITORY_ROOT / "data" / "acceptance" / "resume-smoke-v2"


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_eval",
        organization_id="org_eval",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _profile(model: str, *, name: str = "") -> LLMProfileSettings:
    return LLMProfileSettings(
        profile_id=f"acceptance/{model}",
        provider_id="acceptance",
        catalog_model_id=model,
        name=name,
        base_url="https://acceptance.example.test/v1",
        api_key=SecretStr("literal-key"),
        model=model,
        timeout_seconds=30,
        max_retries=1,
        temperature=0,
    )


def _settings(
    *,
    dataset_dir: Path = DATASET_DIR,
    runs_path: Path = Path("runtime/evaluation-acceptance"),
) -> Settings:
    settings = MagicMock(spec=Settings)
    settings.evaluation_acceptance_dataset_dir = dataset_dir
    settings.evaluation_acceptance_resume_dataset_dir = None
    settings.evaluation_acceptance_runs_path = runs_path
    settings.evaluation_acceptance_jd_profile_scenario = "acceptance_jd"
    settings.evaluation_acceptance_resume_profile_scenario = "acceptance_resume"
    settings.evaluation_acceptance_jd_concurrency = 4
    settings.evaluation_acceptance_resume_concurrency = 6
    profiles = {
        "acceptance_jd": (
            _profile("jd/default", name="JD Default"),
            _profile("jd/fast", name="JD Fast"),
        ),
        "acceptance_resume": (
            _profile("resume/default", name="Resume Default"),
            _profile("resume/large", name="Resume Large"),
        ),
    }
    settings.llm_profile.side_effect = lambda scenario: profiles[scenario][0]
    settings.llm_available_models.side_effect = lambda scenario: profiles[scenario]
    return settings


def _repository(*, active: dict[str, str] | None = None) -> MagicMock:
    repository = MagicMock(spec=EvaluationAcceptanceRepository)
    repository.flush = AsyncMock()
    repository.rollback = AsyncMock()
    repository.find_active = AsyncMock(return_value=None)
    repository.list_active_run_ids = AsyncMock(return_value=dict(active or {}))
    repository.get = AsyncMock(return_value=None)
    repository.list_runs = AsyncMock(
        return_value=EvaluationAcceptanceRunPage(items=[], page=1, page_size=20, total=0)
    )
    return repository


def test_capabilities_expose_every_phase_with_models_and_limitations() -> None:
    repository = _repository(active={"jd": "eval_acc_running"})
    service = EvaluationAcceptanceService(repository, _settings())

    capabilities = asyncio.run(service.capabilities(_workspace()))

    assert capabilities.dataset_available is True
    assert capabilities.dataset_id == "xh-202621-acceptance-v1"
    assert capabilities.dataset_version == "1.0.2"
    assert capabilities.data_nature == "deterministic_synthetic_anonymized"
    assert capabilities.policy_version == POLICY_VERSION
    assert capabilities.sample_limits == SAMPLE_LIMITS
    assert capabilities.max_concurrency == 40
    assert any("合成数据" in item for item in capabilities.limitations)
    phases = {item.phase: item for item in capabilities.phases}
    assert [item.phase for item in capabilities.phases] == ["jd", "resume", "matching"]
    assert phases["jd"].total_cases == 120
    assert phases["resume"].total_cases == 100
    assert phases["matching"].total_cases == 100
    assert phases["jd"].threshold == 0.9
    assert phases["jd"].metric_name == "jd_semantic_accuracy"
    assert phases["jd"].profile_scenario == "acceptance_jd"
    assert phases["jd"].default_model == "jd/default"
    assert phases["jd"].default_concurrency == 4
    assert [option.id for option in phases["jd"].available_models] == [
        "jd/default",
        "jd/fast",
    ]
    assert phases["jd"].available_models[0].label == "JD Default"
    assert phases["jd"].active_run_id == "eval_acc_running"
    # Matching derives from the resume extractor, so it offers the resume models.
    assert phases["matching"].profile_scenario == "acceptance_resume"
    assert phases["matching"].default_concurrency == 6
    assert [option.id for option in phases["matching"].available_models] == [
        "resume/default",
        "resume/large",
    ]
    assert phases["matching"].active_run_id is None


def test_resume_phase_can_use_a_separate_frozen_dataset() -> None:
    settings = _settings()
    settings.evaluation_acceptance_resume_dataset_dir = RESUME_SMOKE_DATASET_DIR
    service = EvaluationAcceptanceService(_repository(), settings)

    capabilities = asyncio.run(service.capabilities(_workspace()))

    phases = {item.phase: item for item in capabilities.phases}
    assert capabilities.dataset_id == "xh-202621-acceptance-v1"
    assert phases["jd"].dataset_id == "xh-202621-acceptance-v1"
    assert phases["jd"].dataset_version == "1.0.2"
    assert phases["resume"].dataset_id == "resume-smoke-v2"
    assert phases["resume"].dataset_version == "1.0.0"
    assert phases["resume"].total_cases == 100
    assert phases["matching"].dataset_id == "xh-202621-acceptance-v1"

    run = asyncio.run(
        service.create_run(
            CreateAcceptanceRunCommand(workspace=_workspace(), phase="resume")
        )
    )
    assert run.dataset_id == "resume-smoke-v2"
    assert run.dataset_version == "1.0.0"


def test_capabilities_report_a_missing_dataset_instead_of_failing(tmp_path: Path) -> None:
    service = EvaluationAcceptanceService(
        _repository(), _settings(dataset_dir=tmp_path / "missing")
    )

    capabilities = asyncio.run(service.capabilities(_workspace()))

    assert capabilities.dataset_available is False
    assert capabilities.phases == ()
    assert capabilities.unavailable_reason is not None
    assert "missing" in capabilities.unavailable_reason


def test_create_run_records_sampling_model_and_thresholds(tmp_path: Path) -> None:
    repository = _repository()
    service = EvaluationAcceptanceService(
        repository, _settings(runs_path=tmp_path / "runs")
    )

    run = asyncio.run(
        service.create_run(
            CreateAcceptanceRunCommand(
                workspace=_workspace(),
                phase="jd",
                sample_limit=10,
                model="jd/fast",
                concurrency=40,
                requested_by="user_1",
            )
        )
    )

    assert run.run_id.startswith("eval_acc_")
    assert run.workspace_id == "ws_eval"
    assert run.status == "pending"
    assert run.phase == "jd"
    assert run.concurrency == 40
    assert (run.sample_limit, run.is_sampled, run.total_cases) == (10, True, 10)
    assert run.progress == {
        "jd": {"finished": 0, "total": 10, "succeeded": 0, "failed": 0}
    }
    assert run.profile_scenario == "acceptance_jd"
    assert (run.requested_model, run.effective_model) == ("jd/fast", "jd/fast")
    assert run.dataset_id == "xh-202621-acceptance-v1"
    assert run.dataset_version == "1.0.2"
    assert len(run.taxonomy_sha256) == 64
    assert Path(run.run_dir) == (tmp_path / "runs" / "ws_eval" / run.run_id).resolve()
    assert run.primary_metric == "jd_semantic_accuracy"
    assert run.metric_policy_version == POLICY_VERSION
    assert run.thresholds == {"jd_semantic_accuracy": 0.9}
    assert run.llm_profile["model"] == "jd/fast"
    assert "api_key" not in run.llm_profile
    assert run.requested_by == "user_1"
    repository.add.assert_called_once_with(run)
    repository.flush.assert_awaited_once_with()


def test_full_matching_run_counts_the_resume_extraction_it_depends_on() -> None:
    service = EvaluationAcceptanceService(_repository(), _settings())

    run = asyncio.run(
        service.create_run(
            CreateAcceptanceRunCommand(workspace=_workspace(), phase="matching")
        )
    )

    assert (run.sample_limit, run.is_sampled) == (None, False)
    assert run.total_cases == 200
    assert list(run.progress) == ["resume", "matching"]
    assert run.progress["resume"]["total"] == 100
    assert run.profile_scenario == "acceptance_resume"
    assert run.effective_model == "resume/default"
    assert run.requested_model is None
    assert run.concurrency == 6


def test_a_sample_equal_to_the_full_set_is_not_marked_sampled() -> None:
    service = EvaluationAcceptanceService(_repository(), _settings())

    run = asyncio.run(
        service.create_run(
            CreateAcceptanceRunCommand(
                workspace=_workspace(), phase="resume", sample_limit=100
            )
        )
    )

    assert (run.sample_limit, run.is_sampled, run.total_cases) == (100, False, 100)


def test_create_run_rejects_bad_samples_models_and_duplicate_runs() -> None:
    repository = _repository()
    service = EvaluationAcceptanceService(repository, _settings())

    with pytest.raises(AcceptanceSampleLimitError, match="120"):
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(
                    workspace=_workspace(), phase="jd", sample_limit=121
                )
            )
        )
    with pytest.raises(AcceptanceModelNotAllowedError):
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(
                    workspace=_workspace(), phase="jd", model="resume/large"
                )
            )
        )
    with pytest.raises(AcceptanceConcurrencyError, match="1 到 40"):
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(
                    workspace=_workspace(), phase="jd", concurrency=41
                )
            )
        )
    repository.find_active = AsyncMock(
        return_value=SimpleNamespace(run_id="eval_acc_busy", phase="resume")
    )
    with pytest.raises(AcceptanceRunActiveError) as excinfo:
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(workspace=_workspace(), phase="matching")
            )
        )
    assert excinfo.value.run_id == "eval_acc_busy"
    assert excinfo.value.phase == "resume"
    assert "同一时间只能运行一项评测" in str(excinfo.value)
    repository.add.assert_not_called()


def test_create_run_translates_a_concurrent_active_run_insert_conflict() -> None:
    repository = _repository()
    repository.find_active.side_effect = [
        None,
        SimpleNamespace(run_id="eval_acc_winner", phase="resume"),
    ]
    repository.flush.side_effect = IntegrityError(
        "insert evaluation_acceptance_runs",
        {},
        RuntimeError("duplicate active workspace"),
    )
    service = EvaluationAcceptanceService(repository, _settings())

    with pytest.raises(AcceptanceRunActiveError) as excinfo:
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(workspace=_workspace(), phase="jd")
            )
        )

    assert excinfo.value.run_id == "eval_acc_winner"
    assert excinfo.value.phase == "resume"
    repository.rollback.assert_awaited_once_with()


def test_create_run_without_a_dataset_is_an_explicit_error(tmp_path: Path) -> None:
    service = EvaluationAcceptanceService(
        _repository(), _settings(dataset_dir=tmp_path / "gone")
    )

    with pytest.raises(AcceptanceDatasetUnavailableError):
        asyncio.run(
            service.create_run(
                CreateAcceptanceRunCommand(workspace=_workspace(), phase="jd")
            )
        )


def test_queries_are_workspace_scoped() -> None:
    repository = _repository()
    service = EvaluationAcceptanceService(repository, _settings())

    asyncio.run(
        service.list_runs(
            ListAcceptanceRunsQuery(
                workspace=_workspace(), page=2, page_size=5, phase="resume"
            )
        )
    )
    repository.list_runs.assert_awaited_once_with(
        workspace_id="ws_eval", page=2, page_size=5, phase="resume"
    )

    with pytest.raises(AcceptanceRunNotFoundError):
        asyncio.run(
            service.get_run(GetAcceptanceRunQuery(workspace=_workspace(), run_id="nope"))
        )
    repository.get.assert_awaited_once_with(workspace_id="ws_eval", run_id="nope")

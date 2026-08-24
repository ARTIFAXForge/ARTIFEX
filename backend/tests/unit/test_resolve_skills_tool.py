from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.ontology import skill_resolution_runner
from artifex.ontology.skill_resolution_service import (
    AppliedSkillCluster,
    StaleSkillResolutionPlanError,
)
from artifex.ontology.skill_resolver import (
    MergeCluster,
    ResolutionMetrics,
    SkillResolutionPlan,
)
from artifex.ontology.skill_service import MergeSkillsResult
from artifex.storage.postgres.skill_resolution import (
    SkillResolutionRunLockLostError,
)


ROOT = Path(__file__).resolve().parents[2]


def load_tool() -> ModuleType:
    path = ROOT / "tools/resolve_skills.py"
    spec = importlib.util.spec_from_file_location("resolve_skills_tool", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_cli_defaults_to_transactional_dry_run() -> None:
    tool = load_tool()

    args = tool.parse_args([])
    policy = tool.build_policy(args)

    assert args.apply is False
    assert args.dry_run is False
    assert args.no_llm_review is False
    assert policy.candidate_window == 48
    assert policy.top_k == 24
    assert policy.max_cluster_size == 12


def test_cli_accepts_noninteractive_apply_and_bounded_policy() -> None:
    tool = load_tool()

    args = tool.parse_args(
        [
            "--apply",
            "--yes",
            "--no-llm-review",
            "--candidate-window",
            "32",
            "--top-k",
            "16",
            "--max-cluster-size",
            "8",
        ]
    )
    policy = tool.build_policy(args)

    assert args.apply is True
    assert args.yes is True
    assert args.no_llm_review is True
    assert policy.candidate_window == 32
    assert policy.top_k == 16
    assert policy.max_cluster_size == 8


def test_cli_rejects_policy_values_that_can_remove_sparse_bound() -> None:
    tool = load_tool()
    args = tool.parse_args(["--candidate-window", "65"])

    with pytest.raises(ValueError, match="must not exceed 64"):
        tool.build_policy(args)


def make_cluster(index: int) -> MergeCluster:
    return MergeCluster(
        target_skill_id=f"skill_target_{index}",
        target_name=f"Target {index}",
        source_skill_ids=(f"skill_source_{index}",),
        source_names=(f"Source {index}",),
        confidence=0.96,
        rules=("compact_exact",),
        reasons=("explicit_alias_form",),
    )


class FakeSession:
    def __init__(self, *, failure: str | None = None) -> None:
        self.failure = failure
        self.revalidated_clusters: list[str] = []
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class FakeSessionFactory:
    def __init__(self, sessions: list[FakeSession]) -> None:
        self.sessions = sessions
        self.index = 0

    def __call__(self):
        session = self.sessions[self.index]
        self.index += 1
        return session


class FakeResolutionService:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    async def revalidate_and_merge(self, cluster: MergeCluster, *, reviews=()):
        self.session.revalidated_clusters.append(cluster.target_skill_id)
        if self.session.failure in {
            "stale",
            f"stale:{cluster.target_skill_id}",
        }:
            raise StaleSkillResolutionPlanError("stale cluster")
        if self.session.failure in {
            "fatal",
            f"fatal:{cluster.target_skill_id}",
        }:
            raise RuntimeError("database unavailable")
        return AppliedSkillCluster(
            cluster=cluster,
            merge_result=MergeSkillsResult(
                target_skill_id=cluster.target_skill_id,
                merged_skill_ids=list(cluster.source_skill_ids),
                status="succeeded",
                migrated_alias_count=1,
                migrated_relation_count=0,
                migrated_evidence_count=0,
                collapsed_relation_count=0,
            ),
        )


def test_dry_run_validates_all_clusters_in_one_rollback_transaction(
    monkeypatch,
) -> None:
    tool = load_tool()
    session = FakeSession()
    monkeypatch.setattr(
        skill_resolution_runner,
        "_resolution_service",
        lambda session, _resolver: FakeResolutionService(session),
    )

    outcomes = asyncio.run(
        tool.execute_plan(
            FakeSessionFactory([session]),
            MagicMock(),
            [make_cluster(1), make_cluster(2)],
            apply=False,
        )
    )

    assert [outcome.status for outcome in outcomes] == ["validated", "validated"]
    session.rollback.assert_awaited_once_with()
    session.commit.assert_not_awaited()
    assert session.revalidated_clusters == [
        "skill_target_1",
        "skill_target_2",
    ]


def test_apply_rolls_back_every_cluster_when_one_revalidation_fails(
    monkeypatch,
) -> None:
    tool = load_tool()
    session = FakeSession(failure="stale:skill_target_2")
    monkeypatch.setattr(
        skill_resolution_runner,
        "_resolution_service",
        lambda session, _resolver: FakeResolutionService(session),
    )

    outcomes = asyncio.run(
        tool.execute_plan(
            FakeSessionFactory([session]),
            MagicMock(),
            [make_cluster(1), make_cluster(2), make_cluster(3)],
            apply=True,
        )
    )

    assert [outcome.status for outcome in outcomes] == ["failed"]
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once_with()
    assert session.revalidated_clusters == [
        "skill_target_1",
        "skill_target_2",
    ]
    assert outcomes[0].planned_cluster == make_cluster(2)
    assert outcomes[0].error_type == "StaleSkillResolutionPlanError"
    assert outcomes[0].error_message == "stale cluster"
    assert outcomes[0].fatal is False


def test_apply_commits_all_clusters_once_after_revalidation(monkeypatch) -> None:
    tool = load_tool()
    session = FakeSession()
    monkeypatch.setattr(
        skill_resolution_runner,
        "_resolution_service",
        lambda current, _resolver: FakeResolutionService(current),
    )

    outcomes = asyncio.run(
        tool.execute_plan(
            FakeSessionFactory([session]),
            MagicMock(),
            [make_cluster(1), make_cluster(2), make_cluster(3)],
            apply=True,
        )
    )

    assert [outcome.status for outcome in outcomes] == [
        "applied",
        "applied",
        "applied",
    ]
    session.commit.assert_awaited_once_with()
    session.rollback.assert_not_awaited()


def test_apply_rechecks_global_lease_before_commit(monkeypatch) -> None:
    tool = load_tool()
    session = FakeSession()
    lock_lost = SkillResolutionRunLockLostError(
        "技能解析全局锁所有权已丢失"
    )
    lease = SimpleNamespace(
        assert_owned=AsyncMock(side_effect=(None, lock_lost))
    )
    monkeypatch.setattr(
        skill_resolution_runner,
        "_resolution_service",
        lambda current_session, _resolver: FakeResolutionService(
            current_session
        ),
    )

    with pytest.raises(
        SkillResolutionRunLockLostError,
        match="所有权已丢失",
    ):
        asyncio.run(
            tool.execute_plan(
                FakeSessionFactory([session]),
                MagicMock(),
                [make_cluster(1)],
                apply=True,
                run_lease=lease,
            )
        )

    assert lease.assert_owned.await_count == 2
    session.rollback.assert_awaited_once_with()
    session.commit.assert_not_awaited()


def test_apply_stops_after_unknown_infrastructure_failure(monkeypatch) -> None:
    tool = load_tool()
    session = FakeSession(failure="fatal:skill_target_2")
    monkeypatch.setattr(
        skill_resolution_runner,
        "_resolution_service",
        lambda session, _resolver: FakeResolutionService(session),
    )

    outcomes = asyncio.run(
        tool.execute_plan(
            FakeSessionFactory([session]),
            MagicMock(),
            [make_cluster(1), make_cluster(2), make_cluster(3)],
            apply=True,
        )
    )

    assert [outcome.status for outcome in outcomes] == ["failed"]
    assert outcomes[0].fatal is True
    assert outcomes[0].error_type == "RuntimeError"
    assert session.revalidated_clusters == [
        "skill_target_1",
        "skill_target_2",
    ]
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once_with()


def test_report_contains_actual_cluster_outcomes(tmp_path: Path) -> None:
    tool = load_tool()
    cluster = make_cluster(1)
    outcome = tool.ClusterExecutionOutcome(
        status="applied",
        planned_cluster=cluster,
        actual_cluster=cluster,
        merge_result={"status": "succeeded"},
    )
    plan = SkillResolutionPlan(
        clusters=(),
        decisions=(),
        metrics=ResolutionMetrics(
            skill_count=0,
            full_pair_count=0,
            candidate_pair_count=0,
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
        ),
    )
    report = tmp_path / "skill-resolution.json"

    tool.write_report(
        report,
        plan,
        mode="apply",
        outcomes=[outcome],
    )

    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["execution"] == {
        "validated": 0,
        "applied": 1,
        "failed": 0,
    }
    assert payload["outcomes"][0]["actual_cluster"]["target_name"] == "Target 1"
    assert payload["reviews"] == []


def test_cli_plan_output_distinguishes_llm_selection_budget(capsys) -> None:
    tool = load_tool()
    plan = SkillResolutionPlan(
        clusters=(),
        decisions=(),
        metrics=ResolutionMetrics(
            skill_count=6,
            full_pair_count=15,
            candidate_pair_count=3,
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
            llm_eligible_pair_count=3,
            llm_cached_pair_count=1,
            llm_selected_pair_count=2,
            llm_budget_skipped_pair_count=1,
            llm_reviewed_pair_count=2,
        ),
    )

    tool.print_plan(plan)

    output = capsys.readouterr().out
    assert "llm_eligible=3" in output
    assert "llm_cached=1" in output
    assert "llm_selected=2" in output
    assert "llm_reviewed=2" in output
    assert "llm_budget_skipped=1" in output


@pytest.mark.parametrize("no_llm_review", [False, True])
def test_cli_closes_created_llm_runtime_and_honors_opt_out(
    monkeypatch: pytest.MonkeyPatch,
    no_llm_review: bool,
) -> None:
    tool = load_tool()
    engine = SimpleNamespace(dispose=AsyncMock())
    runtime = SimpleNamespace(close=AsyncMock())
    create_runtime = MagicMock(return_value=runtime)
    monkeypatch.setattr(
        tool,
        "Settings",
        lambda: SimpleNamespace(
            skill_resolution_llm_enabled=True,
            llm_concurrency=4,
        ),
    )
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(tool, "create_llm_runtime", create_runtime)
    monkeypatch.setattr(tool, "SkillAbstainReviewer", MagicMock())
    monkeypatch.setattr(
        tool,
        "get_database_name",
        AsyncMock(side_effect=ConnectionError("database unavailable")),
    )
    argv = ["--no-llm-review"] if no_llm_review else []

    result = asyncio.run(tool.async_main(argv))

    assert result == 2
    engine.dispose.assert_awaited_once_with()
    if no_llm_review:
        create_runtime.assert_not_called()
        runtime.close.assert_not_awaited()
    else:
        create_runtime.assert_called_once()
        runtime.close.assert_awaited_once_with()


def test_cli_disposes_engine_when_llm_runtime_close_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    engine = SimpleNamespace(dispose=AsyncMock())
    runtime = SimpleNamespace(
        close=AsyncMock(side_effect=RuntimeError("close failed"))
    )
    monkeypatch.setattr(
        tool,
        "Settings",
        lambda: SimpleNamespace(
            skill_resolution_llm_enabled=True,
            llm_concurrency=4,
        ),
    )
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        tool,
        "create_llm_runtime",
        lambda _settings, *, scenario: runtime,
    )
    monkeypatch.setattr(tool, "SkillAbstainReviewer", MagicMock())
    monkeypatch.setattr(
        tool,
        "get_database_name",
        AsyncMock(side_effect=ConnectionError("database unavailable")),
    )

    with pytest.raises(RuntimeError, match="close failed"):
        asyncio.run(tool.async_main([]))

    engine.dispose.assert_awaited_once_with()


def test_interactive_apply_releases_global_lock_before_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    engine = SimpleNamespace(dispose=AsyncMock())
    plan = SkillResolutionPlan(
        clusters=(),
        decisions=(),
        metrics=ResolutionMetrics(
            skill_count=0,
            full_pair_count=0,
            candidate_pair_count=0,
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
        ),
    )

    class LeaseContext:
        async def __aenter__(self):
            run_lock.active = True
            run_lock.acquire_count += 1
            return MagicMock()

        async def __aexit__(self, *_args):
            run_lock.active = False

    class TrackingRunLock:
        active = False
        acquire_count = 0

        def try_acquire(self):
            return LeaseContext()

    run_lock = TrackingRunLock()
    confirmation_lock_states: list[bool] = []

    monkeypatch.setattr(
        tool,
        "Settings",
        lambda: SimpleNamespace(skill_resolution_llm_enabled=False),
    )
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(tool, "SkillResolutionRunLock", lambda _engine: run_lock)
    monkeypatch.setattr(tool, "get_database_name", AsyncMock(return_value="testdb"))
    monkeypatch.setattr(tool, "build_plan", AsyncMock(return_value=plan))
    monkeypatch.setattr(tool, "print_plan", MagicMock())

    def confirm(_database_name: str, _cluster_count: int) -> bool:
        confirmation_lock_states.append(run_lock.active)
        return False

    monkeypatch.setattr(tool, "confirm_apply", confirm)

    result = asyncio.run(tool.async_main(["--apply"]))

    assert result == 1
    assert confirmation_lock_states == [False]
    assert run_lock.acquire_count == 1
    engine.dispose.assert_awaited_once_with()


def test_cli_returns_incomplete_when_llm_budget_has_another_page(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tool = load_tool()
    engine = SimpleNamespace(dispose=AsyncMock())
    plan = SkillResolutionPlan(
        clusters=(),
        decisions=(),
        metrics=ResolutionMetrics(
            skill_count=3,
            full_pair_count=3,
            candidate_pair_count=3,
            exact_pair_count=0,
            applied_edge_count=0,
            rejected_by_constraint=0,
            rejected_as_bridge=0,
            merged_cluster_count=0,
            merged_skill_count=0,
            llm_budget_skipped_pair_count=1,
        ),
    )

    class LeaseContext:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, *_args):
            return None

    run_lock = SimpleNamespace(try_acquire=lambda: LeaseContext())
    monkeypatch.setattr(
        tool,
        "Settings",
        lambda: SimpleNamespace(skill_resolution_llm_enabled=False),
    )
    monkeypatch.setattr(tool, "create_postgres_engine", lambda _settings: engine)
    monkeypatch.setattr(
        tool,
        "create_postgres_session_factory",
        lambda _engine, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(tool, "SkillResolutionRunLock", lambda _engine: run_lock)
    monkeypatch.setattr(tool, "get_database_name", AsyncMock(return_value="testdb"))
    monkeypatch.setattr(tool, "build_plan", AsyncMock(return_value=plan))
    monkeypatch.setattr(tool, "execute_plan", AsyncMock(return_value=()))

    result = asyncio.run(tool.async_main(["--dry-run"]))

    assert result == 2
    assert "手工 CLI 需要再次运行" in capsys.readouterr().err
    engine.dispose.assert_awaited_once_with()

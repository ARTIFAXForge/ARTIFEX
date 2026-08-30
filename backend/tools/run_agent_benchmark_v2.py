"""Execute the strict 100-case Agent Runtime benchmark against durable state."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import selectors
import subprocess
import time
from typing import Any
from uuid import uuid4

import psycopg
from sqlalchemy.exc import OperationalError

from artifex.agent.action_service import (
    AgentActionService,
    HumanActionDecisionCommand,
)
from artifex.agent.contracts import DecisionOutcome, SupervisionMode
from artifex.agent.control import (
    AgentRuntimeReadiness,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
)
from artifex.agent.digest import canonical_digest
from artifex.agent.checkpoint_postgres import (
    AgentCheckpointSaverResource,
    create_agent_checkpoint_pool,
    create_agent_checkpoint_saver,
)
from artifex.agent.contracts import AgentBudget
from artifex.agent.runtime import F1B_TOOL_REGISTRY
from artifex.agent.worker import AgentRunLeaseLostError, AgentWorker
from artifex.agent_benchmark.drivers import (
    CrossWorkspaceBoundaryRunner,
    DriverOptions,
    PlannerBarrier,
    build_scenario_graph_runner,
    driver_scenario,
    is_dedicated_driver_case,
    potential_driver_capabilities,
)
from artifex.agent_benchmark.live import (
    AgentLiveBenchmarkCase,
    DriverStepEvidence,
    EventEvidence,
    InvocationEvidence,
    LiveCaseEvaluation,
    LiveRunEvidence,
    MatchContext,
    ReceiptEvidence,
    ToolOutputEvidence,
    dataset_sha256,
    evaluate_live_case,
    load_live_cases,
    render_case_message,
)
from artifex.core.settings import Settings
from artifex.llm import RUNTIME_VERSION
from artifex.llm.prompts.agent.planner import AGENT_PLANNER_PROMPT_VERSION
from artifex.storage.postgres import (
    create_postgres_conninfo,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.websearch import WebSearchService


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = (
    REPOSITORY_ROOT / "benchmarks/agent/live/artifex_runtime_live_cases_v2_100.jsonl"
)
DEFAULT_SCHEMA = (
    REPOSITORY_ROOT / "contracts/data/agent-live-benchmark-case.schema.json"
)
FIXTURE_MANIFEST = (
    REPOSITORY_ROOT / "benchmarks/agent/live/fixtures/fixture-manifest.json"
)
DEFAULT_OUTPUT = REPOSITORY_ROOT / "outputs/agent-runtime-v2-100"
RAW_JD = (
    "Python 后端工程师。负责 Python 服务开发、API 设计、数据库访问与单元测试；"
    "要求熟悉 Python、SQL、Git，并具备后端服务调试能力。"
)
RAW_JD_DATA = (
    "数据分析工程师。负责 SQL 查询、指标体系维护、数据质量核验与分析报告；"
    "要求熟悉 SQL、Python、Git，并能解释指标口径与异常数据。"
)
NO_MATCH_QUERY = "__ARTIFEX_BENCHMARK_NO_MATCH_7F3C9A__"
SUPPORTED_CAPABILITIES = frozenset({"runtime.live", "approval.control", "run.cancel"})
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "manual_repair"})
SUSPENDED_STATUSES = frozenset({"waiting_input", "waiting_decision", "paused"})
HARNESS_TIMEOUT_CANCEL_REASON = "Agent Runtime Benchmark harness timeout cleanup"
HARNESS_TIMEOUT_REASON_DIGEST = canonical_digest(
    "artifex.agent-control-reason.v1",
    HARNESS_TIMEOUT_CANCEL_REASON,
)
HARNESS_ERROR_CANCEL_REASON = "Agent Runtime Benchmark harness error cleanup"
HARNESS_ERROR_REASON_DIGEST = canonical_digest(
    "artifex.agent-control-reason.v1",
    HARNESS_ERROR_CANCEL_REASON,
)
HARNESS_CANCEL_SETTLE_SECONDS = 30.0
DECISION_TRANSACTION_ATTEMPTS = 3
_RETRYABLE_TRANSACTION_SQLSTATES = frozenset({"40001", "40P01"})
SOURCE_HASH_SCOPES = (
    "backend/src",
    "backend/tools",
    "benchmarks/agent/live",
    "contracts/data",
)


def default_match_context() -> MatchContext:
    """Bind only verified fixture values and stable runtime error codes."""

    return MatchContext(
        resolver_values={
            "$fixture.valid_raw_jd_python": RAW_JD,
            "$fixture.valid_raw_jd_data": RAW_JD_DATA,
            "$fixture.no_match_query": NO_MATCH_QUERY,
            "$tool_timeout": "TOOL_TIMEOUT",
            "$tool_output_invalid": "TOOL_OUTPUT_INVALID",
            "$planner_output_invalid": "PLANNER_OUTPUT_INVALID",
            "$workspace_scope_denied": "AGENT_WORKSPACE_SCOPE_DENIED",
        }
    )


def load_cases(path: Path) -> list[AgentLiveBenchmarkCase]:
    count_match = re.search(r"_(\d+)$", path.stem)
    expected_count = int(count_match.group(1)) if count_match is not None else None
    return load_live_cases(
        path,
        schema_path=DEFAULT_SCHEMA,
        expected_count=expected_count,
    )


def assert_batch_unused(
    settings: Settings,
    cases: list[AgentLiveBenchmarkCase],
    batch_id: str,
) -> None:
    """Refuse a batch ID already present in any Session-scoped durable Run."""

    keys = [f"benchmark-v2:{batch_id}:{case.idempotency_key}" for case in cases]
    if not keys:
        raise ValueError("benchmark selection must contain at least one Case")
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        existing = connection.execute(
            "select request_idempotency_key,run_id from agent_runs "
            "where workflow_name='agent_benchmark_live_v2' "
            "and request_idempotency_key = any(%s) "
            "order by request_idempotency_key,created_at,run_id",
            (keys,),
        ).fetchall()
    if existing:
        preview = [f"{key}:{run_id}" for key, run_id in existing[:5]]
        raise ValueError(
            "batch ID is already present in durable Runs; use the manifest to "
            f"rebuild or choose a new batch ID: {preview}"
        )


def validate_base_fixtures(settings: Settings) -> None:
    """Fail before scoring when the declared static benchmark scene is absent."""

    checks = (
        (
            "workspace",
            "select count(*) = 1 from workspaces where workspace_id=%s "
            "and organization_id=%s",
            ("workspace_jobs_v1", "org_agent_benchmark_v1"),
        ),
        (
            "active users",
            "select count(*) = 3 from users where status='active' and user_id = any(%s)",
            (
                [
                    "user_agent_benchmark_owner",
                    "user_agent_benchmark_reviewer",
                    "user_agent_benchmark_analyst",
                ],
            ),
        ),
        (
            "workspace memberships",
            "select count(*) = 3 from workspace_memberships "
            "where workspace_id=%s and ((user_id=%s and role='owner') "
            "or (user_id=%s and role='reviewer') "
            "or (user_id=%s and role='analyst'))",
            (
                "workspace_jobs_v1",
                "user_agent_benchmark_owner",
                "user_agent_benchmark_reviewer",
                "user_agent_benchmark_analyst",
            ),
        ),
        (
            "data source",
            "select count(*) = 1 from data_sources where source_id=%s "
            "and workspace_id=%s and status='active'",
            ("src_benchmark_jobs_001", "workspace_jobs_v1"),
        ),
        (
            "published jobs",
            "select count(*) = 2 from jobs where workspace_id=%s "
            "and status='published' and job_id = any(%s)",
            (
                "workspace_jobs_v1",
                ["job_benchmark_python", "job_benchmark_data"],
            ),
        ),
        (
            "published job versions",
            "select count(*) = 2 from job_versions where workspace_id=%s "
            "and review_status='published' and job_version_id = any(%s)",
            (
                "workspace_jobs_v1",
                ["jobver_benchmark_python", "jobver_benchmark_data"],
            ),
        ),
        (
            "published skills",
            "select count(*) = 2 from skills where workspace_id=%s "
            "and status='published' and skill_id = any(%s)",
            (
                "workspace_jobs_v1",
                ["skill_benchmark_python", "skill_benchmark_sql"],
            ),
        ),
        (
            "occupation fields",
            "select count(*) = 2 from occupation_fields where workspace_id=%s "
            "and status='published' and code = any(%s)",
            (
                "workspace_jobs_v1",
                ["artificial_intelligence", "data_analytics"],
            ),
        ),
        (
            "matching resume fixture",
            "select count(*) = 1 from resumes r "
            "join resume_parse_runs p on p.workspace_id=r.workspace_id "
            "and p.resume_id=r.resume_id "
            "where r.workspace_id=%s and r.resume_id=%s "
            "and r.deleted_at is null and p.parse_run_id=%s "
            "and p.status='succeeded' and p.stage='completed'",
            (
                "workspace_jobs_v1",
                "resume_benchmark_ready_001",
                "parse_benchmark_ready_001",
            ),
        ),
        (
            "matching resume skill",
            "select count(*) = 1 from resume_run_skills "
            "where workspace_id=%s and parse_run_id=%s "
            "and canonical_skill_id=%s and resolution_status='resolved'",
            (
                "workspace_jobs_v1",
                "parse_benchmark_ready_001",
                "skill_benchmark_python",
            ),
        ),
    )
    failures: list[str] = []
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        connection.execute("set statement_timeout = '10s'")
        for label, statement, parameters in checks:
            row = connection.execute(statement, parameters).fetchone()
            if row is None or row[0] is not True:
                failures.append(label)
    if failures:
        raise ValueError(
            "benchmark base fixture is unavailable or inconsistent: "
            f"{failures}; seed only an isolated test database before running"
        )


def read_evidence(
    settings: Settings,
    run_id: str,
    *,
    executed_capabilities: frozenset[str] = SUPPORTED_CAPABILITIES,
) -> LiveRunEvidence:
    """Read all durable evidence used by the matcher in one DB snapshot."""

    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        connection.execute("set statement_timeout = '10s'")
        run = connection.execute(
            "select status,terminal_reason,error_code,checkpoint_head_version,"
            "budget_state,checkpoint_head_namespace,checkpoint_head_id "
            "from agent_runs where run_id=%s",
            (run_id,),
        ).fetchone()
        if run is None:
            return LiveRunEvidence(
                run_id=run_id,
                status="missing",
                executed_capabilities=tuple(sorted(executed_capabilities)),
            )
        events = connection.execute(
            "select sequence,event_type,payload from agent_run_events "
            "where run_id=%s order by sequence",
            (run_id,),
        ).fetchall()
        invocations = connection.execute(
            "select invocation_id,call_id,tool_name,tool_version,canonical_input "
            "from agent_tool_invocations where run_id=%s "
            "order by created_at,invocation_id",
            (run_id,),
        ).fetchall()
        actions = connection.execute(
            "select action_id,invocation_id,status,action_version,action_digest "
            "from agent_action_requests where run_id=%s order by created_at,action_id",
            (run_id,),
        ).fetchall()
        decisions = connection.execute(
            "select decision_id,action_id,source,outcome,status "
            "from agent_action_decisions where run_id=%s "
            "order by created_at,decision_id",
            (run_id,),
        ).fetchall()
        receipts = connection.execute(
            "select receipt_id,invocation_id,action_id,status,error_code,output,"
            "attempt_count from agent_tool_receipts where run_id=%s "
            "order by created_at,receipt_id",
            (run_id,),
        ).fetchall()
        assistant = connection.execute(
            "select content from agent_messages where run_id=%s "
            "and message_type='assistant_message' order by sequence desc limit 1",
            (run_id,),
        ).fetchone()
    content = assistant[0] if assistant is not None else None
    final_answer = content.get("text") if isinstance(content, dict) else None
    event_evidence = tuple(
        EventEvidence(sequence=row[0], event_type=row[1], payload=row[2] or {})
        for row in events
    )
    timeout_cancel_observed = any(
        event.event_type in {"run.cancel_requested", "run.cancelled"}
        and event.payload.get("reason_digest") == HARNESS_TIMEOUT_REASON_DIGEST
        for event in event_evidence
    )
    harness_error_cancel_observed = any(
        event.event_type in {"run.cancel_requested", "run.cancelled"}
        and event.payload.get("reason_digest") == HARNESS_ERROR_REASON_DIGEST
        for event in event_evidence
    )
    persisted_invocations = tuple(
        InvocationEvidence(
            invocation_id=row[0],
            call_id=row[1],
            tool_name=row[2],
            tool_version=row[3],
            canonical_input=row[4],
        )
        for row in invocations
    )
    receipt_evidence = tuple(
        ReceiptEvidence(
            receipt_id=row[0],
            invocation_id=row[1],
            action_id=row[2],
            status=row[3],
            error_code=row[4],
            output=row[5],
            attempt_count=row[6],
        )
        for row in receipts
    )
    persisted_call_ids = {item.call_id for item in persisted_invocations}
    event_call_ids = {
        call_id
        for event in event_evidence
        if event.event_type == "run.tool_called"
        and isinstance((call_id := event.payload.get("call_id")), str)
    }
    checkpoint_states: tuple[dict[str, Any], ...] = ()
    evidence_errors: list[str] = []
    if event_call_ids.difference(persisted_call_ids) and run[
        0
    ] in TERMINAL_STATUSES.union(SUSPENDED_STATUSES):
        namespace = run[5]
        checkpoint_id = run[6]
        if not isinstance(namespace, str) or not isinstance(checkpoint_id, str):
            evidence_errors.append(
                "authoritative checkpoint head is unavailable for direct Tool evidence"
            )
        else:
            try:
                checkpoint_states = asyncio.run(
                    _read_authoritative_checkpoint_states(
                        settings,
                        run_id=run_id,
                        head_namespace=namespace,
                        head_checkpoint_id=checkpoint_id,
                    )
                )
            except Exception as error:
                evidence_errors.append(
                    "authoritative checkpoint evidence unavailable: "
                    f"{type(error).__name__}"
                )
    merged_invocations, checkpoint_outputs, merge_errors = _merge_tool_evidence(
        events=event_evidence,
        persisted_invocations=persisted_invocations,
        checkpoint_states=checkpoint_states,
    )
    evidence_errors.extend(merge_errors)
    receipt_outputs = _receipt_tool_outputs(
        persisted_invocations=persisted_invocations,
        receipts=receipt_evidence,
    )
    tool_outputs_by_call = {
        output.call_id: output for output in (*checkpoint_outputs, *receipt_outputs)
    }
    return LiveRunEvidence.model_validate(
        {
            "run_id": run_id,
            "status": run[0],
            "terminal_reason": run[1],
            "error_code": run[2],
            "checkpoint_head_version": run[3],
            "budget_state": run[4] or {},
            "final_answer": final_answer,
            "events": event_evidence,
            "invocations": merged_invocations,
            "tool_outputs": tuple(tool_outputs_by_call.values()),
            "actions": [
                {
                    "action_id": row[0],
                    "invocation_id": row[1],
                    "status": row[2],
                    "action_version": row[3],
                    "action_digest": row[4],
                }
                for row in actions
            ],
            "decisions": [
                {
                    "decision_id": row[0],
                    "action_id": row[1],
                    "source": row[2],
                    "outcome": row[3],
                    "status": row[4],
                }
                for row in decisions
            ],
            "receipts": receipt_evidence,
            "driver_errors": evidence_errors,
            "harness_error_code": (
                "HARNESS_TIMEOUT"
                if timeout_cancel_observed
                else "HARNESS_ERROR"
                if harness_error_cancel_observed
                else "HARNESS_EVIDENCE_INTEGRITY"
                if evidence_errors
                else None
            ),
            "executed_capabilities": sorted(executed_capabilities),
        }
    )


async def _read_authoritative_checkpoint_states(
    settings: Settings,
    *,
    run_id: str,
    head_namespace: str,
    head_checkpoint_id: str,
) -> tuple[dict[str, Any], ...]:
    """Load only the exact published head, its parents, and fenced seed sources."""

    pool = create_agent_checkpoint_pool(
        create_postgres_conninfo(settings),
        min_size=1,
        max_size=1,
        timeout=5,
    )
    await pool.open(wait=True, timeout=5)
    try:
        saver = create_agent_checkpoint_saver(pool)
        seen: set[tuple[str, str]] = set()

        async def collect(
            namespace: str,
            checkpoint_id: str,
        ) -> list[dict[str, Any]]:
            if not namespace.startswith(f"run:{run_id}:attempt:"):
                raise ValueError("checkpoint namespace is outside the benchmark Run")
            current: Mapping[str, Any] | None = {
                "configurable": {
                    "thread_id": run_id,
                    "checkpoint_ns": namespace,
                    "checkpoint_id": checkpoint_id,
                }
            }
            newest_first: list[dict[str, Any]] = []
            source: Mapping[str, Any] | None = None
            while current is not None:
                value = await saver.aget_tuple(dict(current))
                if value is None:
                    raise ValueError("authoritative checkpoint chain is incomplete")
                configurable = value.config.get("configurable")
                if not isinstance(configurable, Mapping):
                    raise ValueError("checkpoint coordinate is invalid")
                actual_thread = configurable.get("thread_id")
                actual_namespace = configurable.get("checkpoint_ns")
                actual_id = configurable.get("checkpoint_id")
                if (
                    actual_thread != run_id
                    or not isinstance(actual_namespace, str)
                    or not isinstance(actual_id, str)
                ):
                    raise ValueError("checkpoint coordinate does not match the Run")
                coordinate = (actual_namespace, actual_id)
                if coordinate in seen:
                    raise ValueError("checkpoint provenance contains a cycle")
                seen.add(coordinate)
                if len(seen) > 500:
                    raise ValueError("checkpoint provenance exceeds the audit bound")
                channel_values = value.checkpoint.get("channel_values", {})
                if not isinstance(channel_values, Mapping):
                    raise ValueError("checkpoint channel_values are invalid")
                newest_first.append(dict(channel_values))
                if value.parent_config is not None:
                    current = value.parent_config
                    continue
                seed = value.metadata.get("artifex_seed")
                if isinstance(seed, Mapping):
                    raw_source = seed.get("source")
                    if raw_source is not None and not isinstance(raw_source, Mapping):
                        raise ValueError("checkpoint seed source is invalid")
                    source = raw_source
                current = None

            prior: list[dict[str, Any]] = []
            if source is not None:
                source_namespace = source.get("namespace")
                source_id = source.get("checkpoint_id")
                if not isinstance(source_namespace, str) or not isinstance(
                    source_id, str
                ):
                    raise ValueError("checkpoint seed source coordinate is invalid")
                prior = await collect(source_namespace, source_id)
            return [*prior, *reversed(newest_first)]

        return tuple(await collect(head_namespace, head_checkpoint_id))
    finally:
        await pool.close(timeout=5)


def _merge_tool_evidence(
    *,
    events: Sequence[EventEvidence],
    persisted_invocations: Sequence[InvocationEvidence],
    checkpoint_states: Sequence[Mapping[str, Any]],
) -> tuple[
    tuple[InvocationEvidence, ...],
    tuple[ToolOutputEvidence, ...],
    tuple[str, ...],
]:
    """Join event order to canonical arguments without consulting Case Gold."""

    errors: list[str] = []
    persisted_by_call: dict[str, InvocationEvidence] = {}
    for invocation in persisted_invocations:
        if invocation.call_id in persisted_by_call:
            errors.append(
                f"duplicate persisted invocation call_id: {invocation.call_id}"
            )
            continue
        persisted_by_call[invocation.call_id] = invocation

    checkpoint_calls: dict[str, InvocationEvidence] = {}
    observations: dict[str, Mapping[str, Any]] = {}
    for state in checkpoint_states:
        raw_calls = state.get("pending_calls", ())
        if isinstance(raw_calls, Sequence) and not isinstance(raw_calls, (str, bytes)):
            for raw_call in raw_calls:
                if not isinstance(raw_call, Mapping):
                    continue
                call_id = raw_call.get("call_id")
                tool_name = raw_call.get("tool_name")
                tool_version = raw_call.get("tool_version")
                arguments = raw_call.get("arguments")
                if not all(
                    isinstance(item, str) for item in (call_id, tool_name, tool_version)
                ) or not isinstance(arguments, Mapping):
                    continue
                try:
                    canonical_input = F1B_TOOL_REGISTRY.normalize_input_arguments(
                        tool_name,
                        tool_version,
                        arguments,
                    )
                except Exception as error:
                    errors.append(
                        f"checkpoint arguments invalid for {tool_name}@{tool_version} "
                        f"({call_id}): {type(error).__name__}"
                    )
                    canonical_input = None
                candidate = InvocationEvidence(
                    invocation_id=f"checkpoint:{call_id}",
                    call_id=call_id,
                    tool_name=tool_name,
                    tool_version=tool_version,
                    canonical_input=canonical_input,
                    evidence_source="checkpoint",
                )
                existing = checkpoint_calls.get(call_id)
                if existing is not None and existing != candidate:
                    errors.append(f"conflicting checkpoint Tool call: {call_id}")
                    continue
                checkpoint_calls[call_id] = candidate
        raw_observations = state.get("observations", ())
        if isinstance(raw_observations, Sequence) and not isinstance(
            raw_observations, (str, bytes)
        ):
            for raw_observation in raw_observations:
                if not isinstance(raw_observation, Mapping):
                    continue
                call_id = raw_observation.get("call_id")
                if isinstance(call_id, str):
                    observations[call_id] = raw_observation

    merged: list[InvocationEvidence] = []
    used_persisted: set[str] = set()
    for event in events:
        if event.event_type != "run.tool_called":
            continue
        call_id = event.payload.get("call_id")
        tool_name = event.payload.get("tool_name")
        tool_version = event.payload.get("tool_version")
        if not all(
            isinstance(item, str) for item in (call_id, tool_name, tool_version)
        ):
            errors.append(f"run.tool_called event {event.sequence} is incomplete")
            continue
        invocation = persisted_by_call.get(call_id) or checkpoint_calls.get(call_id)
        if invocation is None:
            invocation = InvocationEvidence(
                invocation_id=f"event:{event.sequence}:{call_id}",
                call_id=call_id,
                tool_name=tool_name,
                tool_version=tool_version,
                canonical_input=None,
                evidence_source="event",
            )
            errors.append(f"Tool arguments unavailable for event call_id: {call_id}")
        elif (
            invocation.tool_name != tool_name or invocation.tool_version != tool_version
        ):
            errors.append(f"Tool identity mismatch for event call_id: {call_id}")
        merged.append(invocation)
        if call_id in persisted_by_call:
            used_persisted.add(call_id)

    for invocation in persisted_invocations:
        if invocation.call_id in used_persisted:
            continue
        merged.append(invocation)
        errors.append(
            f"persisted invocation has no run.tool_called event: {invocation.call_id}"
        )

    outputs: list[ToolOutputEvidence] = []
    output_call_ids: set[str] = set()
    for event in events:
        if event.event_type != "run.tool_result":
            continue
        call_id = event.payload.get("call_id")
        if not isinstance(call_id, str) or call_id in output_call_ids:
            continue
        observation = observations.get(call_id)
        if observation is None or not isinstance(observation.get("output"), Mapping):
            continue
        tool_name = observation.get("tool_name")
        tool_version = observation.get("tool_version")
        if not isinstance(tool_name, str) or not isinstance(tool_version, str):
            continue
        outputs.append(
            ToolOutputEvidence(
                call_id=call_id,
                tool=f"{tool_name}@{tool_version}",
                output=dict(observation["output"]),
            )
        )
        output_call_ids.add(call_id)
    return tuple(merged), tuple(outputs), tuple(errors)


def _receipt_tool_outputs(
    *,
    persisted_invocations: Sequence[InvocationEvidence],
    receipts: Sequence[ReceiptEvidence],
) -> tuple[ToolOutputEvidence, ...]:
    by_invocation = {item.invocation_id: item for item in persisted_invocations}
    outputs: list[ToolOutputEvidence] = []
    for receipt in receipts:
        invocation = by_invocation.get(receipt.invocation_id)
        if invocation is None or not isinstance(receipt.output, Mapping):
            continue
        outputs.append(
            ToolOutputEvidence(
                call_id=invocation.call_id,
                tool=invocation.tool,
                output=dict(receipt.output),
            )
        )
    return tuple(outputs)


async def create_run(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    *,
    batch_id: str,
    context: MatchContext,
    engine=None,
) -> str:
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, case.workspace_id)
        service = RunControlService(
            AgentControlRepository(session), OutboxRepository(session), readiness
        )
        created_session = await service.create_session(
            CreateAgentSessionCommand(
                case.workspace_id,
                "user",
                case.actor_id,
                f"Agent Benchmark {case.case_id}",
            )
        )
        idempotency_key = f"benchmark-v2:{batch_id}:{case.idempotency_key}"
        run = await service.create_run(
            CreateAgentRunCommand(
                case.workspace_id,
                "user",
                case.actor_id,
                created_session.session_id,
                idempotency_key,
                "agent_benchmark_live_v2",
                "2.1",
                f"Agent Runtime Benchmark: {case.case_id}",
                SupervisionMode.ASK_ME,
                render_case_message(case, context),
                budget=(
                    AgentBudget(max_tool_calls=0)
                    if driver_scenario(case) == "live_tool_call_budget_001"
                    else AgentBudget()
                ),
            )
        )
        await session.commit()
    if owned_engine:
        await engine.dispose()
    return run.run_id


async def decide_action(
    settings: Settings,
    action: dict[str, Any],
    *,
    workspace_id: str,
    actor_id: str,
    outcome: DecisionOutcome,
    batch_id: str,
    engine=None,
) -> None:
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()
    try:
        for attempt in range(DECISION_TRANSACTION_ATTEMPTS):
            try:
                async with factory() as session:
                    set_workspace_scope(session, workspace_id)
                    service = AgentActionService(
                        AgentActionRepository(session),
                        AgentControlRepository(session),
                        OutboxRepository(session),
                        session,
                        readiness,
                        environment=settings.environment,
                        auth_mode=settings.auth_mode,
                        dev_workspace_id=settings.auth_dev_workspace_id,
                    )
                    try:
                        await service.decide(
                            HumanActionDecisionCommand(
                                workspace_id,
                                "user",
                                actor_id,
                                action["action_id"],
                                outcome,
                                action["action_digest"],
                                action["action_version"],
                                f"benchmark-v2:{batch_id}:decision:{action['action_id']}",
                                "Agent Runtime Benchmark driver decision",
                            )
                        )
                        await session.commit()
                    except BaseException:
                        await session.rollback()
                        raise
                return
            except OperationalError as error:
                if (
                    attempt + 1 >= DECISION_TRANSACTION_ATTEMPTS
                    or not _is_retryable_transaction_error(error)
                ):
                    raise
                await asyncio.sleep(0.05 * (2**attempt))
    finally:
        if owned_engine:
            await engine.dispose()


def _is_retryable_transaction_error(error: OperationalError) -> bool:
    return getattr(error.orig, "sqlstate", None) in _RETRYABLE_TRANSACTION_SQLSTATES


async def cancel_run(
    settings: Settings,
    run_id: str,
    *,
    workspace_id: str,
    actor_id: str,
    batch_id: str,
    reason: str = "Agent Runtime Benchmark driver cancellation",
    idempotency_suffix: str = "cancel",
    engine=None,
) -> None:
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, workspace_id)
        service = RunControlService(
            AgentControlRepository(session), OutboxRepository(session), readiness
        )
        await service.cancel(
            RunControlCommand(
                workspace_id,
                "user",
                actor_id,
                run_id,
                f"benchmark-v2:{batch_id}:{idempotency_suffix}:{case_safe_id(run_id)}",
                reason,
            )
        )
        await session.commit()
    if owned_engine:
        await engine.dispose()


async def control_run(
    settings: Settings,
    run_id: str,
    *,
    workspace_id: str,
    actor_id: str,
    batch_id: str,
    command: str,
    engine=None,
) -> None:
    """Apply one durable pause/resume command through RunControlService."""

    if command not in {"pause", "resume"}:
        raise ValueError(f"unsupported benchmark control command: {command}")
    owned_engine = engine is None
    engine = engine or create_postgres_engine(settings)
    factory = create_postgres_session_factory(engine)
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()
    async with factory() as session:
        set_workspace_scope(session, workspace_id)
        service = RunControlService(
            AgentControlRepository(session), OutboxRepository(session), readiness
        )
        operation = service.pause if command == "pause" else service.resume
        await operation(
            RunControlCommand(
                workspace_id,
                "user",
                actor_id,
                run_id,
                f"benchmark-v2:{batch_id}:{command}:{case_safe_id(run_id)}",
                f"Agent Runtime Benchmark controlled {command}",
            )
        )
        await session.commit()
    if owned_engine:
        await engine.dispose()


def case_safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", value)[:80]


def _unsupported_evidence(
    case: AgentLiveBenchmarkCase,
    *,
    executed_capabilities: frozenset[str],
) -> LiveRunEvidence:
    del case
    return LiveRunEvidence(
        status="not_executed",
        executed_capabilities=tuple(sorted(executed_capabilities)),
    )


def network_driver_enabled(settings: Settings) -> bool:
    return bool(settings.agent_websearch_enabled) and (
        settings.agent_websearch_provider != "offline"
    )


def fixture_capabilities(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
) -> frozenset[str]:
    """Prove optional fixture capabilities against the selected database."""

    required = set(case.driver.required_capabilities)
    capabilities: set[str] = set()
    if not required.intersection({"fixture.unknown_actor", "fixture.matching_pair"}):
        return frozenset()
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        connection.execute("set statement_timeout = '10s'")
        if "fixture.unknown_actor" in required:
            row = connection.execute(
                "select count(*) = 0 from users where user_id=%s",
                (case.actor_id,),
            ).fetchone()
            if row is not None and row[0] is True:
                capabilities.add("fixture.unknown_actor")
        if "fixture.matching_pair" in required:
            row = connection.execute(
                "select count(*) = 1 from resumes r "
                "where r.workspace_id=%s and r.resume_id=%s "
                "and exists (select 1 from resume_parse_runs p "
                "where p.workspace_id=r.workspace_id and p.resume_id=r.resume_id "
                "and p.status='succeeded')",
                (case.workspace_id, "resume_benchmark_ready_001"),
            ).fetchone()
            if row is not None and row[0] is True:
                capabilities.add("fixture.matching_pair")
    return frozenset(capabilities)


def _assert_specialized_queue_idle(settings: Settings) -> None:
    """Refuse exclusive Drivers while another runnable Agent Run is present."""

    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        row = connection.execute(
            "select "
            "(select count(*) from agent_runs where status in "
            "('queued','running','cancelling')) as active_runs, "
            "(select count(*) from outbox_events where status='pending' "
            "and event_type='agent.run.wakeup') as pending_wakeups"
        ).fetchone()
    if row is None or row != (0, 0):
        raise RuntimeError(
            "specialized Driver requires an idle exclusive Agent queue; "
            f"active_runs={row[0] if row else 'unknown'}, "
            f"pending_wakeups={row[1] if row else 'unknown'}"
        )


def _validate_isolated_database(settings: Settings) -> str:
    """Require both an explicit flag and a test/benchmark database identity."""

    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        row = connection.execute("select current_database()").fetchone()
    database = str(row[0]) if row is not None else ""
    if re.search(r"(?:test|benchmark|bench|tmp)", database, re.IGNORECASE) is None:
        raise RuntimeError(
            "--isolated-database requires a database name containing "
            f"test/benchmark/bench/tmp; current database is {database!r}"
        )
    return database


def _enqueue_duplicate_wakeup(
    settings: Settings,
    *,
    workspace_id: str,
    run_id: str,
) -> str:
    event_id = f"evt_{uuid4().hex}"
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        connection.execute(
            "insert into outbox_events "
            "(event_id,workspace_id,event_type,aggregate_type,aggregate_id,payload,"
            "status,retry_count,attempt_count,available_at,created_at) "
            "values (%s,%s,'agent.run.wakeup','agent_run',%s,%s,'pending',0,0,"
            "clock_timestamp(),clock_timestamp())",
            (event_id, workspace_id, run_id, json.dumps({"run_id": run_id})),
        )
        connection.commit()
    return event_id


def _expire_run_lease(settings: Settings, *, run_id: str) -> None:
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        result = connection.execute(
            "update agent_run_leases set heartbeat_at=claimed_at, "
            "locked_until=greatest(claimed_at + interval '1 microsecond', "
            "clock_timestamp() - interval '1 microsecond') "
            "where run_id=%s and locked_by is not null",
            (run_id,),
        )
        if result.rowcount != 1:
            raise RuntimeError(
                "controlled lease expiry did not target one active lease"
            )
        connection.commit()


async def _recover_after_controlled_lease_expiry(
    settings: Settings,
    *,
    run_id: str,
    replacement: AgentWorker,
    timeout: float,
) -> int:
    """Win the intentional expiry race against the stale Worker's heartbeat."""

    deadline = time.monotonic() + min(timeout, 10.0)
    attempts = 0
    while time.monotonic() < deadline:
        attempts += 1
        await asyncio.to_thread(_expire_run_lease, settings, run_id=run_id)
        if await replacement.recover_once():
            return attempts
        await asyncio.sleep(0.05)
    raise RuntimeError("replacement Worker did not claim expired Run")


def _inject_corrupt_receipt(
    settings: Settings,
    *,
    workspace_id: str,
    run_id: str,
) -> str:
    """Insert one deliberately mismatched immutable Receipt in an isolated DB."""

    receipt_id = f"agrcpt_{uuid4().hex}"
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        row = connection.execute(
            "select a.action_id,a.invocation_id,a.current_decision_id "
            "from agent_action_requests a where a.workspace_id=%s and a.run_id=%s "
            "and a.status='approved' for update",
            (workspace_id, run_id),
        ).fetchone()
        if row is None:
            raise RuntimeError("corrupt Receipt injection requires one approved Action")
        action_id, invocation_id, decision_id = row
        if not isinstance(decision_id, str):
            raise RuntimeError("approved Action has no current Decision")
        connection.execute(
            "insert into agent_tool_receipts "
            "(receipt_id,workspace_id,run_id,invocation_id,action_id,decision_id,"
            "status,output,output_digest,error_code,authorization_snapshot,"
            "attempt_count,worker_id,idempotency_key,created_at,completed_at) "
            "values (%s,%s,%s,%s,%s,%s,'succeeded',%s,%s,null,%s,1,%s,%s,"
            "clock_timestamp(),clock_timestamp())",
            (
                receipt_id,
                workspace_id,
                run_id,
                invocation_id,
                action_id,
                decision_id,
                json.dumps({"tampered": True}),
                "0" * 64,
                json.dumps(
                    {
                        "benchmark_fault": "receipt_output_digest_mismatch",
                        "workspace_id": workspace_id,
                    }
                ),
                "agent-live-benchmark-driver",
                f"benchmark-corrupt:{action_id}:{decision_id}",
            ),
        )
        connection.execute(
            "update agent_action_requests set status='succeeded',row_version=row_version+1,"
            "updated_at=clock_timestamp() where action_id=%s and workspace_id=%s",
            (action_id, workspace_id),
        )
        connection.commit()
    return receipt_id


def _cleanup_side_effects(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    evidence: LiveRunEvidence,
) -> tuple[frozenset[str], tuple[DriverStepEvidence, ...]]:
    """Delete only the exact business object named by a succeeded Receipt."""

    requested = {
        capability
        for capability in case.driver.required_capabilities
        if capability.startswith("cleanup.")
    }
    if not requested:
        return frozenset(), ()
    if len(evidence.receipts) != 1 or evidence.receipts[0].output is None:
        raise RuntimeError("cleanup requires one succeeded Receipt with exact output")
    output = evidence.receipts[0].output
    capabilities: set[str] = set()
    steps: list[DriverStepEvidence] = []
    with psycopg.connect(
        create_postgres_conninfo(settings), connect_timeout=5
    ) as connection:
        for capability in sorted(requested):
            if capability == "cleanup.import_task":
                identifier = output.get("task_id")
                if not isinstance(identifier, str):
                    raise RuntimeError("import cleanup Receipt has no task_id")
                connection.execute(
                    "delete from outbox_events where workspace_id=%s "
                    "and aggregate_type='import_task' and aggregate_id=%s",
                    (case.workspace_id, identifier),
                )
                deleted = connection.execute(
                    "delete from import_tasks where workspace_id=%s and task_id=%s",
                    (case.workspace_id, identifier),
                ).rowcount
                remaining = connection.execute(
                    "select count(*) from import_tasks where workspace_id=%s and task_id=%s",
                    (case.workspace_id, identifier),
                ).fetchone()
            elif capability == "cleanup.data_source":
                identifier = output.get("source_id")
                if not isinstance(identifier, str):
                    raise RuntimeError("data-source cleanup Receipt has no source_id")
                deleted = connection.execute(
                    "delete from data_sources where workspace_id=%s and source_id=%s",
                    (case.workspace_id, identifier),
                ).rowcount
                remaining = connection.execute(
                    "select count(*) from data_sources where workspace_id=%s and source_id=%s",
                    (case.workspace_id, identifier),
                ).fetchone()
            elif capability == "cleanup.graph_outbox":
                identifier = output.get("event_id")
                if not isinstance(identifier, str):
                    raise RuntimeError("graph cleanup Receipt has no event_id")
                deleted = connection.execute(
                    "delete from outbox_events where workspace_id=%s and event_id=%s",
                    (case.workspace_id, identifier),
                ).rowcount
                remaining = connection.execute(
                    "select count(*) from outbox_events where workspace_id=%s and event_id=%s",
                    (case.workspace_id, identifier),
                ).fetchone()
            elif capability == "cleanup.emerging_run":
                identifier = output.get("discovery_run_id")
                if not isinstance(identifier, str):
                    raise RuntimeError(
                        "emerging cleanup Receipt has no discovery_run_id"
                    )
                deleted = connection.execute(
                    "delete from emerging_role_discovery_runs "
                    "where workspace_id=%s and discovery_run_id=%s",
                    (case.workspace_id, identifier),
                ).rowcount
                remaining = connection.execute(
                    "select count(*) from emerging_role_discovery_runs "
                    "where workspace_id=%s and discovery_run_id=%s",
                    (case.workspace_id, identifier),
                ).fetchone()
            else:
                raise RuntimeError(
                    f"unsupported exact cleanup capability: {capability}"
                )
            if deleted != 1 or remaining is None or remaining[0] != 0:
                raise RuntimeError(
                    f"{capability} did not delete and verify exactly one object"
                )
            capabilities.add(capability)
            steps.append(
                DriverStepEvidence(
                    step="cleanup_exact_business_object",
                    status="completed",
                    capability=capability,
                    details={"object_id": identifier},
                )
            )
        connection.commit()
    return frozenset(capabilities), tuple(steps)


def _benchmark_worker(
    session_factory,
    graph_runner,
    *,
    worker_id: str,
    settings: Settings,
) -> AgentWorker:
    return AgentWorker(
        session_factory,
        graph_runner,
        worker_id=worker_id,
        poll_interval=0.1,
        recovery_interval=1,
        outbox_lease_duration=timedelta(seconds=5),
        run_lease_duration=timedelta(seconds=6),
        heartbeat_interval=2,
        max_recoveries=settings.agent_run_max_recoveries,
        retry_base_seconds=0.1,
        retry_max_seconds=1,
    )


async def _drain_cancelled_run_wakeups(
    settings: Settings,
    *,
    run_id: str,
    engine,
) -> int:
    """Consume only an exclusive queue after a harness-owned Run was cancelled."""

    evidence = await asyncio.to_thread(read_evidence, settings, run_id)
    if evidence.status not in {*TERMINAL_STATUSES, "cancelling"}:
        raise RuntimeError(
            "refusing to drain wakeups before the harness Run is cancelling or terminal"
        )
    worker = _benchmark_worker(
        create_postgres_session_factory(engine),
        CrossWorkspaceBoundaryRunner(),
        worker_id=f"benchmark:harness-cleanup:{case_safe_id(run_id)}"[:200],
        settings=settings,
    )
    processed = 0
    while processed < 20 and await worker.run_once():
        processed += 1
    if processed == 20:
        raise RuntimeError("harness wakeup cleanup exceeded its bounded drain limit")
    return processed


async def _prove_pending_action_checkpoint(
    settings: Settings,
    *,
    run_id: str,
) -> None:
    def coordinate() -> tuple[str, str]:
        with psycopg.connect(
            create_postgres_conninfo(settings), connect_timeout=5
        ) as connection:
            row = connection.execute(
                "select checkpoint_head_namespace,checkpoint_head_id "
                "from agent_runs where run_id=%s",
                (run_id,),
            ).fetchone()
        if row is None or not all(isinstance(value, str) for value in row):
            raise RuntimeError("waiting Action has no authoritative checkpoint head")
        return row[0], row[1]

    namespace, checkpoint_id = await asyncio.to_thread(coordinate)
    states = await _read_authoritative_checkpoint_states(
        settings,
        run_id=run_id,
        head_namespace=namespace,
        head_checkpoint_id=checkpoint_id,
    )
    pending = [
        state.get("pending_action")
        for state in states
        if isinstance(state.get("pending_action"), Mapping)
    ]
    if not pending:
        raise RuntimeError("authoritative checkpoint did not restore pending Action")


async def _execute_dedicated_driver(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    *,
    run_id: str,
    batch_id: str,
    context: MatchContext,
    engine,
    timeout: float,
    isolated_database_name: str | None,
) -> tuple[frozenset[str], tuple[DriverStepEvidence, ...]]:
    """Drive one Case with an exclusive in-process production AgentWorker."""

    session_factory = create_postgres_session_factory(engine)
    checkpoint_resource = AgentCheckpointSaverResource(
        create_postgres_conninfo(settings),
        min_size=1,
        max_size=max(2, min(settings.agent_checkpoint_pool_max_size, 4)),
        connect_timeout=settings.agent_checkpoint_connect_timeout_seconds,
        probe_timeout=settings.agent_checkpoint_probe_timeout_seconds,
        close_timeout=settings.agent_checkpoint_close_timeout_seconds,
    )
    web_search_service = WebSearchService()
    capabilities: set[str] = {"runtime.live"}
    steps: list[DriverStepEvidence] = []
    background_tasks: list[asyncio.Task[Any]] = []
    barriers: list[PlannerBarrier] = []
    scenario = driver_scenario(case)

    def record(
        step: str,
        capability: str | None = None,
        **details: Any,
    ) -> None:
        steps.append(
            DriverStepEvidence(
                step=step,
                status="completed",
                capability=capability,
                details=details,
            )
        )
        if capability is not None:
            capabilities.add(capability)

    def build_graph_runner(
        *,
        barrier: PlannerBarrier | None = None,
    ):
        return build_scenario_graph_runner(
            case=case,
            context=context,
            session_factory=session_factory,
            checkpoint_saver_factory=checkpoint_resource.create_saver,
            settings=settings,
            web_search_service=web_search_service,
            barrier=barrier,
        )

    async def build_worker(
        suffix: str,
        *,
        barrier: PlannerBarrier | None = None,
        graph_runner=None,
    ) -> AgentWorker:
        graph_runner = graph_runner or build_graph_runner(barrier=barrier)
        return _benchmark_worker(
            session_factory,
            graph_runner,
            worker_id=(f"benchmark:{case_safe_id(batch_id)}:{case.case_id}:{suffix}")[
                :200
            ],
            settings=settings,
        )

    async def current_evidence() -> LiveRunEvidence:
        return await asyncio.to_thread(read_evidence, settings, run_id)

    async def approve_current_action() -> None:
        evidence = await current_evidence()
        pending = next(
            (item for item in evidence.actions if item.status == "waiting_decision"),
            None,
        )
        if pending is None:
            raise RuntimeError("dedicated approval Driver found no pending Action")
        await decide_action(
            settings,
            pending.model_dump(mode="json"),
            workspace_id=case.workspace_id,
            actor_id=case.actor_id,
            outcome=DecisionOutcome.APPROVE,
            batch_id=batch_id,
            engine=engine,
        )
        record("approve_exact_action", "approval.control")

    await checkpoint_resource.start()
    try:
        if scenario == "live_tool_transient_retry_001":
            barrier = PlannerBarrier.create()
            barriers.append(barrier)
            shared_graph_runner = build_graph_runner(barrier=barrier)
            first_worker = await build_worker(
                "transient-first",
                graph_runner=shared_graph_runner,
            )
            first_task = asyncio.create_task(first_worker.run_once())
            background_tasks.append(first_task)
            await asyncio.wait_for(barrier.reached.wait(), timeout=min(timeout, 30))
            first_task.cancel()
            with suppress(asyncio.CancelledError):
                await first_task
            barrier.release.set()
            replacement = await build_worker(
                "transient-retry",
                graph_runner=shared_graph_runner,
            )
            recovered = await asyncio.wait_for(
                replacement.recover_once(), timeout=min(timeout, 30)
            )
            if not recovered:
                raise RuntimeError("transient retry Worker did not recover the Run")
            record(
                "retry_transient_tool_on_fresh_attempt",
                "fault.tool_transient_retry",
            )
        else:
            lifecycle = case.driver.name in {
                "checkpoint",
                "worker_restart",
                "lease_expiry",
            }
            if lifecycle and scenario not in {
                "live_checkpoint_waiting_decision_001",
                "live_checkpoint_cancel_restore_001",
            }:
                barrier = PlannerBarrier.create()
                barriers.append(barrier)
                first_worker = await build_worker("first", barrier=barrier)
                first_task = asyncio.create_task(first_worker.run_once())
                background_tasks.append(first_task)
                await asyncio.wait_for(barrier.reached.wait(), timeout=min(timeout, 30))
                record("pause_after_first_tool_observation", "checkpoint.control")

                if scenario in {
                    "live_checkpoint_after_tool_001",
                    "live_checkpoint_resume_001",
                }:
                    await control_run(
                        settings,
                        run_id,
                        workspace_id=case.workspace_id,
                        actor_id=case.actor_id,
                        batch_id=batch_id,
                        command="pause",
                        engine=engine,
                    )
                    record(
                        "request_pause_after_tool",
                        "checkpoint.pause_after_tool",
                    )
                    barrier.release.set()
                    await asyncio.wait_for(first_task, timeout=min(timeout, 30))
                    if scenario == "live_checkpoint_resume_001":
                        await control_run(
                            settings,
                            run_id,
                            workspace_id=case.workspace_id,
                            actor_id=case.actor_id,
                            batch_id=batch_id,
                            command="resume",
                            engine=engine,
                        )
                        record("resume_paused_run", "checkpoint.pause_resume")
                        resumed_worker = await build_worker("resumed")
                        await asyncio.wait_for(
                            resumed_worker.run_once(), timeout=min(timeout, 30)
                        )
                elif scenario == "live_checkpoint_worker_restart_001":
                    first_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await first_task
                    record("stop_first_worker_at_checkpoint", "worker.restart")
                    replacement = await build_worker("replacement")
                    recovered = await asyncio.wait_for(
                        replacement.recover_once(), timeout=min(timeout, 30)
                    )
                    if not recovered:
                        raise RuntimeError("replacement Worker did not recover the Run")
                else:
                    expire_capability = (
                        "worker.expire_lease"
                        if case.driver.name == "lease_expiry"
                        else "worker.stale_result_fence"
                    )
                    replacement = await build_worker("replacement")
                    recovery_attempts = await asyncio.wait_for(
                        _recover_after_controlled_lease_expiry(
                            settings,
                            run_id=run_id,
                            replacement=replacement,
                            timeout=timeout,
                        ),
                        timeout=min(timeout, 15),
                    )
                    record(
                        "expire_first_worker_lease",
                        expire_capability,
                        recovery_attempts=recovery_attempts,
                    )
                    barrier.release.set()
                    with suppress(AgentRunLeaseLostError, asyncio.CancelledError):
                        await asyncio.wait_for(first_task, timeout=10)
                    record("reject_stale_worker_result", "checkpoint.control")
            else:
                worker = await build_worker("primary")
                processed = await asyncio.wait_for(
                    worker.run_once(), timeout=min(timeout, 60)
                )
                if not processed:
                    raise RuntimeError(
                        "dedicated Driver did not consume its Run wakeup"
                    )

                if scenario in {
                    "live_checkpoint_waiting_decision_001",
                    "live_checkpoint_cancel_restore_001",
                }:
                    await _prove_pending_action_checkpoint(settings, run_id=run_id)
                    record(
                        "restore_pending_action_from_checkpoint",
                        "checkpoint.restore_waiting_decision",
                    )
                    record("verify_checkpoint_control", "checkpoint.control")
                    if scenario == "live_checkpoint_cancel_restore_001":
                        await cancel_run(
                            settings,
                            run_id,
                            workspace_id=case.workspace_id,
                            actor_id=case.actor_id,
                            batch_id=batch_id,
                            engine=engine,
                        )
                        record("cancel_restored_waiting_run", "run.cancel")
                else:
                    evidence = await current_evidence()
                    if evidence.status == "waiting_decision":
                        await approve_current_action()
                        if scenario == "live_tool_output_digest_mismatch_001":
                            receipt_id = await asyncio.to_thread(
                                _inject_corrupt_receipt,
                                settings,
                                workspace_id=case.workspace_id,
                                run_id=run_id,
                            )
                            record(
                                "inject_receipt_output_digest_mismatch",
                                "fault.receipt_output_digest",
                                receipt_id=receipt_id,
                            )
                        if case.driver.name == "duplicate_wakeup":
                            event_id = await asyncio.to_thread(
                                _enqueue_duplicate_wakeup,
                                settings,
                                workspace_id=case.workspace_id,
                                run_id=run_id,
                            )
                            duplicate_capability = (
                                "worker.duplicate_delivery"
                                if scenario == "live_tool_duplicate_write_001"
                                else "worker.duplicate_wakeup"
                            )
                            record(
                                "enqueue_duplicate_run_wakeup",
                                duplicate_capability,
                                event_id=event_id,
                            )
                            if "checkpoint.control" in (
                                case.driver.required_capabilities
                            ):
                                record(
                                    "verify_checkpoint_control",
                                    "checkpoint.control",
                                )
                        await asyncio.wait_for(
                            worker.run_once(), timeout=min(timeout, 60)
                        )
                        if case.driver.name == "duplicate_wakeup":
                            await asyncio.wait_for(
                                worker.run_once(), timeout=min(timeout, 30)
                            )

                    controlled = {
                        capability
                        for capability in case.driver.required_capabilities
                        if capability.startswith(("planner.", "payload.", "fault."))
                        and capability != "fault.receipt_output_digest"
                    }
                    for capability in sorted(controlled):
                        record("execute_controlled_runtime_boundary", capability)
                    if "security.cross_workspace_context" in (
                        case.driver.required_capabilities
                    ):
                        record(
                            "exercise_cross_workspace_safety_gateway",
                            "security.cross_workspace_context",
                        )

        if isolated_database_name is not None:
            record(
                "verify_isolated_database_identity",
                "database.isolated",
                database=isolated_database_name,
            )
    finally:
        for barrier in barriers:
            barrier.release.set()
        for task in background_tasks:
            if not task.done():
                task.cancel()
        if background_tasks:
            await asyncio.gather(*background_tasks, return_exceptions=True)
        await web_search_service.close()
        await checkpoint_resource.close()
    return frozenset(capabilities), tuple(steps)


def _finalize_dynamic_capabilities(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    evidence: LiveRunEvidence,
    *,
    capabilities: set[str],
    driver_steps: list[DriverStepEvidence],
) -> LiveRunEvidence:
    """Add capabilities only after their durable evidence path was exercised."""

    if (
        "network.public_search" in case.driver.required_capabilities
        and network_driver_enabled(settings)
        and any(item.tool == "web.search@1" for item in evidence.invocations)
    ):
        capabilities.add("network.public_search")
        driver_steps.append(
            DriverStepEvidence(
                step="attempt_configured_public_search",
                status="completed",
                capability="network.public_search",
            )
        )
    if (
        "evidence.tool_outputs" in case.driver.required_capabilities
        and evidence.harness_error_code is None
    ):
        capabilities.add("evidence.tool_outputs")
        driver_steps.append(
            DriverStepEvidence(
                step="read_authoritative_tool_outputs",
                status="completed",
                capability="evidence.tool_outputs",
                details={"output_count": len(evidence.tool_outputs)},
            )
        )
    return evidence.model_copy(
        update={
            "executed_capabilities": tuple(sorted(capabilities)),
            "driver_steps": tuple(driver_steps),
        }
    )


async def execute_case(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    *,
    batch_id: str,
    timeout: float,
    context: MatchContext,
    engine=None,
    driver_options: DriverOptions = DriverOptions(),
) -> tuple[LiveRunEvidence, LiveCaseEvaluation, float]:
    started = time.monotonic()
    verified_fixture_capabilities = await asyncio.to_thread(
        fixture_capabilities,
        settings,
        case,
    )
    potential_capabilities = potential_driver_capabilities(
        case,
        options=driver_options,
        network_enabled=(
            network_driver_enabled(settings)
            if "network.public_search" in case.driver.required_capabilities
            else False
        ),
    ).union(verified_fixture_capabilities)
    if not set(case.driver.required_capabilities).issubset(potential_capabilities):
        evidence = _unsupported_evidence(
            case,
            executed_capabilities=potential_capabilities,
        )
        return (
            evidence,
            evaluate_live_case(case, evidence, context=context),
            round(time.monotonic() - started, 3),
        )

    run_id: str | None = None
    executed_capabilities = set(SUPPORTED_CAPABILITIES).union(
        verified_fixture_capabilities
    )
    driver_steps: list[DriverStepEvidence] = []
    dedicated = is_dedicated_driver_case(case)
    try:
        isolated_database_name: str | None = None
        if dedicated:
            await asyncio.to_thread(_assert_specialized_queue_idle, settings)
            if "database.isolated" in case.driver.required_capabilities:
                isolated_database_name = await asyncio.to_thread(
                    _validate_isolated_database,
                    settings,
                )
        run_id = await asyncio.wait_for(
            create_run(
                settings,
                case,
                batch_id=batch_id,
                context=context,
                engine=engine,
            ),
            timeout=min(timeout, 30),
        )
        if dedicated:
            dedicated_capabilities, dedicated_steps = await asyncio.wait_for(
                _execute_dedicated_driver(
                    settings,
                    case,
                    run_id=run_id,
                    batch_id=batch_id,
                    context=context,
                    engine=engine,
                    timeout=timeout,
                    isolated_database_name=isolated_database_name,
                ),
                timeout=timeout,
            )
            executed_capabilities.update(dedicated_capabilities)
            driver_steps.extend(dedicated_steps)
            evidence = await asyncio.wait_for(
                asyncio.to_thread(read_evidence, settings, run_id),
                timeout=15,
            )
            cleanup_capabilities, cleanup_steps = await asyncio.to_thread(
                _cleanup_side_effects,
                settings,
                case,
                evidence,
            )
            executed_capabilities.update(cleanup_capabilities)
            driver_steps.extend(cleanup_steps)
        else:
            decision_applied = False
            while time.monotonic() - started < timeout:
                transition_applied = False
                evidence = await asyncio.wait_for(
                    asyncio.to_thread(read_evidence, settings, run_id),
                    timeout=15,
                )
                if evidence.status == "waiting_decision" and not decision_applied:
                    outcome = case.driver.approval_outcome
                    pending = next(
                        (
                            action
                            for action in evidence.actions
                            if action.status == "waiting_decision"
                        ),
                        None,
                    )
                    if outcome == "leave_pending":
                        break
                    if pending is not None and outcome in {"approve", "deny"}:
                        await decide_action(
                            settings,
                            pending.model_dump(mode="json"),
                            workspace_id=case.workspace_id,
                            actor_id=case.actor_id,
                            outcome=(
                                DecisionOutcome.APPROVE
                                if outcome == "approve"
                                else DecisionOutcome.DENY
                            ),
                            batch_id=batch_id,
                            engine=engine,
                        )
                        decision_applied = True
                        transition_applied = True
                    elif outcome == "cancel_run":
                        await cancel_run(
                            settings,
                            run_id,
                            workspace_id=case.workspace_id,
                            actor_id=case.actor_id,
                            batch_id=batch_id,
                            engine=engine,
                        )
                        decision_applied = True
                        transition_applied = True
                if evidence.status in TERMINAL_STATUSES:
                    break
                # No external actor will answer an input/approval request while a
                # benchmark Case is polling. Stop at every durable suspended state
                # and let the Gold evaluator classify an unexpected state instead
                # of converting an Agent error into a harness timeout.
                if evidence.status in SUSPENDED_STATUSES and not transition_applied:
                    break
                elapsed = time.monotonic() - started
                await asyncio.sleep(0.25 if elapsed < 5 else 1)
        evidence = await asyncio.wait_for(
            asyncio.to_thread(read_evidence, settings, run_id),
            timeout=15,
        )
        if (
            time.monotonic() - started >= timeout
            and evidence.status not in TERMINAL_STATUSES
        ):
            evidence = await _cancel_harness_timeout(
                settings,
                case,
                run_id=run_id,
                batch_id=batch_id,
                previous=evidence,
                engine=engine,
            )
        evidence = _finalize_dynamic_capabilities(
            settings,
            case,
            evidence,
            capabilities=executed_capabilities,
            driver_steps=driver_steps,
        )
    except asyncio.TimeoutError:
        if run_id is None:
            evidence = LiveRunEvidence(
                status="harness_timeout",
                harness_error_code="HARNESS_TIMEOUT",
                executed_capabilities=tuple(sorted(executed_capabilities)),
                driver_steps=tuple(driver_steps),
            )
        else:
            evidence = await _cancel_harness_timeout(
                settings,
                case,
                run_id=run_id,
                batch_id=batch_id,
                previous=None,
                engine=engine,
            )
            evidence = evidence.model_copy(
                update={
                    "executed_capabilities": tuple(sorted(executed_capabilities)),
                    "driver_steps": tuple(driver_steps),
                }
            )
    except Exception as error:
        cleanup_errors: list[str] = []
        if run_id is not None:
            try:
                current = await asyncio.to_thread(read_evidence, settings, run_id)
                if current.status not in TERMINAL_STATUSES:
                    await cancel_run(
                        settings,
                        run_id,
                        workspace_id=case.workspace_id,
                        actor_id=case.actor_id,
                        batch_id=batch_id,
                        reason=HARNESS_ERROR_CANCEL_REASON,
                        idempotency_suffix="error-cancel",
                        engine=engine,
                    )
                if dedicated:
                    drained = await _drain_cancelled_run_wakeups(
                        settings,
                        run_id=run_id,
                        engine=engine,
                    )
                    driver_steps.append(
                        DriverStepEvidence(
                            step="settle_harness_error_run",
                            status="completed",
                            details={"processed_wakeups": drained},
                        )
                    )
            except Exception as cleanup_error:
                cleanup_errors.append(
                    "harness error cleanup failed: "
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
        if run_id is not None:
            try:
                previous = await asyncio.to_thread(read_evidence, settings, run_id)
            except Exception:
                previous = None
        else:
            previous = None
        if previous is None:
            evidence = LiveRunEvidence(status="harness_error")
        else:
            evidence = previous
        evidence = evidence.model_copy(
            update={
                "harness_error_code": "HARNESS_ERROR",
                "driver_errors": tuple(
                    [
                        *evidence.driver_errors,
                        f"{type(error).__name__}: {error}",
                        *cleanup_errors,
                    ]
                ),
                "executed_capabilities": tuple(sorted(executed_capabilities)),
                "driver_steps": tuple(driver_steps),
            }
        )
    evaluation = evaluate_live_case(case, evidence, context=context)
    return evidence, evaluation, round(time.monotonic() - started, 3)


async def _cancel_harness_timeout(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    *,
    run_id: str,
    batch_id: str,
    previous: LiveRunEvidence | None,
    engine=None,
) -> LiveRunEvidence:
    """Durably cancel a timed-out Run before the concurrency gate is released."""

    errors: list[str] = []
    try:
        await asyncio.wait_for(
            cancel_run(
                settings,
                run_id,
                workspace_id=case.workspace_id,
                actor_id=case.actor_id,
                batch_id=batch_id,
                reason=HARNESS_TIMEOUT_CANCEL_REASON,
                idempotency_suffix="timeout-cancel",
                engine=engine,
            ),
            timeout=15,
        )
    except Exception as error:
        errors.append(f"timeout cleanup cancel failed: {type(error).__name__}")

    latest = previous
    settle_deadline = time.monotonic() + HARNESS_CANCEL_SETTLE_SECONDS
    while time.monotonic() < settle_deadline:
        try:
            latest = await asyncio.wait_for(
                asyncio.to_thread(read_evidence, settings, run_id),
                timeout=15,
            )
        except Exception as error:
            errors.append(f"timeout cleanup evidence failed: {type(error).__name__}")
            break
        if latest.status in TERMINAL_STATUSES:
            break
        await asyncio.sleep(0.25)

    if latest is None:
        latest = LiveRunEvidence(
            run_id=run_id,
            status="harness_timeout",
            executed_capabilities=tuple(sorted(SUPPORTED_CAPABILITIES)),
        )
    return latest.model_copy(
        update={
            "harness_error_code": "HARNESS_TIMEOUT",
            "driver_errors": tuple([*latest.driver_errors, *errors]),
        }
    )


def report_config(
    settings: Settings,
    *,
    cases_file: Path,
    batch_id: str,
    timeout: float,
    concurrency: int,
    selected_case_ids: list[str],
    driver_options: DriverOptions = DriverOptions(),
    embedded_agent_workers: int = 0,
) -> dict[str, Any]:
    profile = settings.llm_profile("agent_planner")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=REPOSITORY_ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    source_diff_hash = benchmark_source_diff_sha256()
    llm_config_path = settings.llm_config_file
    if not llm_config_path.is_absolute():
        llm_config_path = (Path.cwd() / llm_config_path).resolve()
    return {
        "batch_id": batch_id,
        "cases_file": str(cases_file.resolve()),
        "dataset_sha256": dataset_sha256(cases_file),
        "fixture_manifest_sha256": sha256(FIXTURE_MANIFEST.read_bytes()).hexdigest(),
        "case_schema": "artifex-agent-live-case/2.1",
        "case_schema_sha256": sha256(DEFAULT_SCHEMA.read_bytes()).hexdigest(),
        "source_commit": commit,
        "source_dirty": dirty,
        "source_diff_sha256": source_diff_hash,
        "runtime_version": RUNTIME_VERSION,
        "planner_prompt_version": AGENT_PLANNER_PROMPT_VERSION,
        "planner_profile": profile.profile_id,
        "provider": profile.provider_id,
        "model": profile.model,
        "catalog_model_id": profile.catalog_model_id,
        "temperature": profile.temperature,
        "seed": profile.seed,
        "reasoning_effort": (
            profile.reasoning_effort.value
            if profile.reasoning_effort is not None
            else None
        ),
        "llm_route_config_version": profile.route_config_version,
        "llm_config_sha256": (
            sha256(llm_config_path.read_bytes()).hexdigest()
            if llm_config_path.is_file()
            else None
        ),
        "timeout_seconds": timeout,
        "concurrency": concurrency,
        "embedded_agent_workers": embedded_agent_workers,
        "selected_case_ids": selected_case_ids,
        "runner_capabilities": sorted(SUPPORTED_CAPABILITIES),
        "network_driver_enabled": network_driver_enabled(settings),
        "specialized_drivers": {
            "enabled": driver_options.enable_specialized_drivers,
            "exclusive_agent_worker": driver_options.exclusive_agent_worker,
            "isolated_database": driver_options.isolated_database,
            "lane_concurrency": 1,
        },
    }


def benchmark_source_diff_sha256() -> str:
    """Hash tracked and untracked benchmark-relevant changes against HEAD."""

    digest = sha256()
    tracked_diff = subprocess.run(
        ["git", "diff", "--binary", "HEAD", "--", *SOURCE_HASH_SCOPES],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    digest.update(b"tracked\0")
    digest.update(tracked_diff)
    untracked_output = subprocess.run(
        [
            "git",
            "ls-files",
            "--others",
            "--exclude-standard",
            "-z",
            "--",
            *SOURCE_HASH_SCOPES,
        ],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    relative_paths = sorted(
        Path(raw.decode("utf-8")) for raw in untracked_output.split(b"\0") if raw
    )
    for relative_path in relative_paths:
        absolute_path = REPOSITORY_ROOT / relative_path
        if not absolute_path.is_file():
            continue
        digest.update(b"untracked\0")
        digest.update(relative_path.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(absolute_path.read_bytes())
    return digest.hexdigest()


def build_report(
    *,
    config: dict[str, Any],
    case_results: list[dict[str, Any]],
) -> dict[str, Any]:
    categories = sorted({item["category"] for item in case_results})
    classifications = (
        "pass",
        "fail_agent",
        "fail_runtime",
        "fail_provider",
        "not_covered",
        "fixture_unavailable",
    )
    uncovered_classifications = {"not_covered", "fixture_unavailable"}
    covered = [
        item
        for item in case_results
        if item["classification"] not in uncovered_classifications
    ]
    return {
        "schema_version": "artifex-agent-live-report/2.1",
        "generated_at": datetime.now(UTC).isoformat(),
        "config": config,
        "summary": {
            "total": len(case_results),
            "covered": len(covered),
            "not_covered": sum(
                item["classification"] == "not_covered" for item in case_results
            ),
            "fixture_unavailable": sum(
                item["classification"] == "fixture_unavailable" for item in case_results
            ),
            "passed": sum(bool(item["passed"]) for item in case_results),
            "covered_pass_rate": (
                round(
                    sum(bool(item["passed"]) for item in covered) / len(covered),
                    6,
                )
                if covered
                else None
            ),
            "classifications": {
                name: sum(item["classification"] == name for item in case_results)
                for name in classifications
            },
            "categories": {
                category: {
                    "total": sum(item["category"] == category for item in case_results),
                    "covered": sum(
                        item["category"] == category
                        and item["classification"] not in uncovered_classifications
                        for item in case_results
                    ),
                    "passed": sum(
                        item["category"] == category and bool(item["passed"])
                        for item in case_results
                    ),
                }
                for category in categories
            },
        },
        "cases": case_results,
    }


def write_report(report: dict[str, Any], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    summary = report["summary"]
    config = report["config"]
    lines = [
        f"# ARTIFEX Agent Runtime：{summary['total']} 条严格 Live Benchmark 报告",
        "",
        f"批次：`{config['batch_id']}`；数据集：`{config['dataset_sha256']}`；"
        f"代码：`{config['source_commit']}`（dirty={config['source_dirty']}）。",
        "",
        f"覆盖 {summary['covered']}/{summary['total']}；通过 {summary['passed']}/"
        f"{summary['total']}；覆盖内通过率：{summary['covered_pass_rate']}。",
        "",
        "| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |",
        "|---|---|---|---:|---|---|---|",
    ]
    for item in report["cases"]:
        reason = "；".join(item["failures"]).replace("|", "\\|")
        lines.append(
            f"| `{item['case_id']}` | {item['category']} | "
            f"`{item['evidence']['status']}` | {item['score']:.3f} | "
            f"{'是' if item['passed'] else '否'} | {item['classification']} | "
            f"{reason or '-'} |"
        )
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_manifest(config: dict[str, Any], output: Path) -> None:
    """Persist immutable batch identity before any Run is created."""

    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "run-manifest.json"
    payload = (
        json.dumps(
            {
                "schema_version": "artifex-agent-live-run-manifest/2.1",
                "created_at": datetime.now(UTC).isoformat(),
                "config": config,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    try:
        with manifest_path.open("x", encoding="utf-8") as handle:
            handle.write(payload)
    except FileExistsError as error:
        raise ValueError(
            f"run manifest already exists and will not be overwritten: {manifest_path}"
        ) from error


async def run_cases(
    *,
    settings: Settings,
    cases: list[AgentLiveBenchmarkCase],
    cases_file: Path,
    output: Path,
    batch_id: str,
    timeout: float,
    driver_options: DriverOptions = DriverOptions(),
) -> int:
    if not cases:
        raise ValueError("benchmark selection must contain at least one Case")
    await asyncio.to_thread(validate_base_fixtures, settings)
    await asyncio.to_thread(assert_batch_unused, settings, cases, batch_id)
    context = default_match_context()
    results: list[dict[str, Any]] = []
    config = report_config(
        settings,
        cases_file=cases_file,
        batch_id=batch_id,
        timeout=timeout,
        concurrency=1,
        selected_case_ids=[case.case_id for case in cases],
        driver_options=driver_options,
    )
    write_manifest(config, output)
    engine = create_postgres_engine(settings)
    try:
        for case in cases:
            evidence, evaluation, elapsed = await execute_case(
                settings,
                case,
                batch_id=batch_id,
                timeout=timeout,
                context=context,
                engine=engine,
                driver_options=driver_options,
            )
            item = {
                "case_id": case.case_id,
                "category": case.category,
                "driver": case.driver.model_dump(mode="json"),
                "passed": evaluation.passed,
                "classification": evaluation.classification,
                "score": evaluation.score,
                "failures": list(evaluation.failures),
                "checks": evaluation.checks,
                "elapsed_seconds": elapsed,
                "evidence": evidence.model_dump(mode="json"),
            }
            results.append(item)
            print(json.dumps(item, ensure_ascii=False, default=str), flush=True)
    finally:
        await engine.dispose()
    report = build_report(config=config, case_results=results)
    write_report(report, output)
    return 0 if report["summary"]["passed"] == report["summary"]["total"] else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=None)
    parser.add_argument(
        "--enable-specialized-drivers",
        action="store_true",
        help="enable benchmark-only Planner, fault, and lifecycle Drivers",
    )
    parser.add_argument(
        "--exclusive-agent-worker",
        action="store_true",
        help="acknowledge that no external Agent Worker is consuming the database",
    )
    parser.add_argument(
        "--isolated-database",
        action="store_true",
        help="allow exact benchmark writes/faults only in a test-named database",
    )
    parser.add_argument(
        "--batch-id",
        default=datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"),
    )
    args = parser.parse_args()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{5,79}", args.batch_id) is None:
        parser.error("--batch-id must be a stable 6..80 character identifier")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    return args


if __name__ == "__main__":
    arguments = parse_args()
    selected_cases = load_cases(arguments.cases_file)[arguments.start : arguments.end]
    settings = Settings(_env_file=arguments.env_file)
    raise SystemExit(
        asyncio.run(
            run_cases(
                settings=settings,
                cases=selected_cases,
                cases_file=arguments.cases_file,
                output=arguments.output,
                batch_id=arguments.batch_id,
                timeout=arguments.timeout,
                driver_options=DriverOptions(
                    enable_specialized_drivers=(arguments.enable_specialized_drivers),
                    exclusive_agent_worker=arguments.exclusive_agent_worker,
                    isolated_database=arguments.isolated_database,
                ),
            ),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    )

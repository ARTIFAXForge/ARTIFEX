"""Run the strict Agent Runtime live benchmark with bounded concurrency."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
import re
from typing import AsyncIterator

from artifex.agent.checkpoint_postgres import AgentCheckpointSaverResource
from artifex.agent.planner import StructuredAgentTurnPlanner
from artifex.agent.runtime import DurableAgentGraphRunner, F1B_TOOL_REGISTRY
from artifex.agent.worker import AgentWorker
from artifex.agent_benchmark.live import AgentLiveBenchmarkCase
from artifex.agent_benchmark.drivers import (
    DriverOptions,
    is_dedicated_driver_case,
)
from artifex.core.settings import Settings
from artifex.llm import (
    LLMCapacityLimiter,
    build_llm_model_settings,
    create_llm_runtime,
)
from artifex.storage.postgres import (
    create_postgres_conninfo,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.websearch import build_web_search_service
from tools.run_agent_benchmark_v2 import (
    DEFAULT_CASES,
    REPOSITORY_ROOT,
    _validate_isolated_database,
    assert_batch_unused,
    build_report,
    default_match_context,
    execute_case,
    load_cases,
    report_config,
    validate_base_fixtures,
    write_manifest,
    write_report,
)


DEFAULT_OUTPUT = REPOSITORY_ROOT / "outputs/agent-runtime-v2-100-parallel"


async def preflight_benchmark_runtime(
    settings: Settings,
    cases: list[AgentLiveBenchmarkCase],
    *,
    driver_options: DriverOptions,
    embedded_agent_workers: int,
) -> None:
    """Validate destructive-lane identity and checkpoint readiness before manifest."""

    requires_isolated_database = any(
        "database.isolated" in case.driver.required_capabilities for case in cases
    )
    if driver_options.isolated_database and requires_isolated_database:
        await asyncio.to_thread(_validate_isolated_database, settings)

    requires_checkpoint_runtime = embedded_agent_workers > 0 or (
        driver_options.enable_specialized_drivers
        and driver_options.exclusive_agent_worker
        and any(is_dedicated_driver_case(case) for case in cases)
    )
    if not requires_checkpoint_runtime:
        return

    checkpoint_resource = AgentCheckpointSaverResource(
        create_postgres_conninfo(settings),
        min_size=1,
        max_size=2,
        connect_timeout=settings.agent_checkpoint_connect_timeout_seconds,
        probe_timeout=settings.agent_checkpoint_probe_timeout_seconds,
        close_timeout=settings.agent_checkpoint_close_timeout_seconds,
    )
    await checkpoint_resource.start()
    await checkpoint_resource.close()


@asynccontextmanager
async def embedded_agent_worker_pool(
    settings: Settings,
    *,
    engine,
    worker_count: int,
) -> AsyncIterator[None]:
    """Run a bounded production Worker/Runtime pool for ordinary live Cases."""

    if worker_count == 0:
        yield
        return
    profile = settings.llm_profile("agent_planner")
    runtime = create_llm_runtime(profile)
    limiter = LLMCapacityLimiter(min(worker_count, settings.llm_concurrency))
    planner = StructuredAgentTurnPlanner(
        runtime,
        limiter,
        timeout_seconds=profile.timeout_seconds,
        retries=profile.max_retries,
        model_settings=build_llm_model_settings(profile),
        reasoning_settings_factory=lambda effort: build_llm_model_settings(
            profile,
            reasoning_effort=effort,
        ),
        tool_registry=F1B_TOOL_REGISTRY,
    )
    checkpoint_resource = AgentCheckpointSaverResource(
        create_postgres_conninfo(settings),
        min_size=1,
        max_size=max(2, min(settings.agent_checkpoint_pool_max_size, worker_count + 1)),
        connect_timeout=settings.agent_checkpoint_connect_timeout_seconds,
        probe_timeout=settings.agent_checkpoint_probe_timeout_seconds,
        close_timeout=settings.agent_checkpoint_close_timeout_seconds,
    )
    web_search_service = build_web_search_service(settings)
    workers: list[AgentWorker] = []
    tasks: list[asyncio.Task[None]] = []
    await checkpoint_resource.start()
    try:
        graph_runner = DurableAgentGraphRunner(
            create_postgres_session_factory(engine),
            checkpoint_resource.create_saver,
            planner,
            settings,
            web_search_service=web_search_service,
        )
        for index in range(worker_count):
            worker = AgentWorker(
                create_postgres_session_factory(engine),
                graph_runner,
                worker_id=f"benchmark:embedded:{index + 1:02d}",
                poll_interval=settings.agent_worker_poll_interval_seconds,
                recovery_interval=settings.agent_recovery_sweep_interval_seconds,
                run_lease_duration=timedelta(seconds=settings.agent_run_lease_seconds),
                heartbeat_interval=settings.agent_run_lease_renew_interval_seconds,
                max_recoveries=settings.agent_run_max_recoveries,
                retry_base_seconds=settings.agent_retry_base_seconds,
                retry_max_seconds=settings.agent_retry_max_seconds,
            )
            workers.append(worker)
            tasks.append(
                asyncio.create_task(
                    worker.run(),
                    name=f"agent-benchmark-embedded-worker:{index + 1}",
                )
            )
        await asyncio.sleep(0)
        failed = next((task for task in tasks if task.done()), None)
        if failed is not None:
            await failed
        yield
    finally:
        for worker in workers:
            worker.stop()
        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=False),
                    timeout=10,
                )
            except TimeoutError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.close()
        await web_search_service.close()
        await checkpoint_resource.close()


async def run_one(
    settings: Settings,
    case: AgentLiveBenchmarkCase,
    *,
    batch_id: str,
    timeout: float,
    gate: asyncio.Semaphore,
    engine,
    driver_options: DriverOptions,
) -> dict:
    async with gate:
        evidence, evaluation, elapsed = await execute_case(
            settings,
            case,
            batch_id=batch_id,
            timeout=timeout,
            context=default_match_context(),
            engine=engine,
            driver_options=driver_options,
        )
        return {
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


async def run_parallel(
    *,
    settings: Settings,
    cases: list[AgentLiveBenchmarkCase],
    cases_file: Path,
    output: Path,
    batch_id: str,
    timeout: float,
    concurrency: int,
    driver_options: DriverOptions = DriverOptions(),
    embedded_agent_workers: int = 0,
) -> int:
    if not cases:
        raise ValueError("benchmark selection must contain at least one Case")
    await asyncio.to_thread(validate_base_fixtures, settings)
    await asyncio.to_thread(assert_batch_unused, settings, cases, batch_id)
    await preflight_benchmark_runtime(
        settings,
        cases,
        driver_options=driver_options,
        embedded_agent_workers=embedded_agent_workers,
    )
    gate = asyncio.Semaphore(concurrency)
    config = report_config(
        settings,
        cases_file=cases_file,
        batch_id=batch_id,
        timeout=timeout,
        concurrency=concurrency,
        selected_case_ids=[case.case_id for case in cases],
        driver_options=driver_options,
        embedded_agent_workers=embedded_agent_workers,
    )
    write_manifest(config, output)
    engine = create_postgres_engine(settings)
    try:
        ordinary_cases = [case for case in cases if not is_dedicated_driver_case(case)]
        dedicated_cases = [case for case in cases if is_dedicated_driver_case(case)]
        async with embedded_agent_worker_pool(
            settings,
            engine=engine,
            worker_count=embedded_agent_workers,
        ):
            ordinary_results = await asyncio.gather(
                *(
                    run_one(
                        settings,
                        case,
                        batch_id=batch_id,
                        timeout=timeout,
                        gate=gate,
                        engine=engine,
                        driver_options=driver_options,
                    )
                    for case in ordinary_cases
                )
            )
        dedicated_results = []
        for case in dedicated_cases:
            dedicated_results.append(
                await run_one(
                    settings,
                    case,
                    batch_id=batch_id,
                    timeout=timeout,
                    gate=asyncio.Semaphore(1),
                    engine=engine,
                    driver_options=driver_options,
                )
            )
    finally:
        await engine.dispose()
    result_by_case = {
        item["case_id"]: item for item in [*ordinary_results, *dedicated_results]
    }
    ordered_results = [result_by_case[case.case_id] for case in cases]
    report = build_report(config=config, case_results=ordered_results)
    write_report(report, output)
    return 0 if report["summary"]["passed"] == report["summary"]["total"] else 1


def select_cases(
    cases: list[AgentLiveBenchmarkCase],
    case_ids: list[str] | None,
) -> list[AgentLiveBenchmarkCase]:
    """Select stable Case IDs while preserving canonical dataset order."""

    if not case_ids:
        return cases
    requested = set(case_ids)
    known = {case.case_id for case in cases}
    missing = sorted(requested - known)
    if missing:
        raise ValueError(f"unknown benchmark Case IDs: {missing}")
    return [case for case in cases if case.case_id in requested]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES)
    parser.add_argument(
        "--case-id",
        action="append",
        dest="case_ids",
        help="run only this stable Case ID; repeat for multiple Cases",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument(
        "--embedded-agent-workers",
        type=int,
        default=0,
        help="start this many in-process production Agent Workers for ordinary Cases",
    )
    parser.add_argument("--enable-specialized-drivers", action="store_true")
    parser.add_argument("--exclusive-agent-worker", action="store_true")
    parser.add_argument("--isolated-database", action="store_true")
    parser.add_argument(
        "--batch-id",
        default=datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"),
    )
    args = parser.parse_args()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{5,79}", args.batch_id) is None:
        parser.error("--batch-id must be a stable 6..80 character identifier")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.concurrency < 1:
        parser.error("--concurrency must be positive")
    if not 0 <= args.embedded_agent_workers <= 64:
        parser.error("--embedded-agent-workers must be between 0 and 64")
    return args


if __name__ == "__main__":
    arguments = parse_args()
    raise SystemExit(
        asyncio.run(
            run_parallel(
                settings=Settings(_env_file=arguments.env_file),
                cases=select_cases(
                    load_cases(arguments.cases_file),
                    arguments.case_ids,
                ),
                cases_file=arguments.cases_file,
                output=arguments.output,
                batch_id=arguments.batch_id,
                timeout=arguments.timeout,
                concurrency=arguments.concurrency,
                embedded_agent_workers=arguments.embedded_agent_workers,
                driver_options=DriverOptions(
                    enable_specialized_drivers=(arguments.enable_specialized_drivers),
                    exclusive_agent_worker=arguments.exclusive_agent_worker,
                    isolated_database=arguments.isolated_database,
                ),
            )
        )
    )

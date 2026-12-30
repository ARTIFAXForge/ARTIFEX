"""Background worker that executes queued acceptance runs.

One run = one phase (jd / resume / matching) over the frozen XH-202621 inputs,
optionally sampled, with a per-run model choice.  The worker leases a pending
row, drives :func:`run_acceptance` in-process while persisting per-case
progress, grades the phase with the frozen scorer and writes the verdict back.

Long work never happens inside an HTTP request; the row is the durable state
and the runner's state files make a retried attempt resume instead of redoing
finished cases.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection
from contextlib import suppress
from datetime import UTC, datetime
import os
from pathlib import Path
import socket
from typing import Any
from uuid import uuid4

from loguru import logger

from artifex.core.async_wait import cancel_and_wait, wait_for_any_event
from artifex.core.settings import Settings
from artifex.evaluation.acceptance.runner import (
    AcceptancePhaseProgress,
    AcceptanceRunOptions,
    _read_jsonl,
    run_acceptance,
)
from artifex.evaluation.acceptance.scoring import (
    AcceptancePhaseScore,
    score_acceptance_phase,
)
from artifex.models.evaluation import EvaluationAcceptanceRunStatus
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceClaim,
    EvaluationAcceptanceRepository,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


AcceptanceRunner = Callable[..., Awaitable[dict[str, Any]]]
AcceptanceScorer = Callable[..., AcceptancePhaseScore]
_MAX_STORED_DIAGNOSTICS = 500
_MAX_STORED_FAILURES = 500
# Numeric report entries that are counts rather than rates; the page renders
# ``metrics`` as percentages, so they must not be mixed in.
_NON_RATE_METRICS = frozenset({"sample_count", "failure_count"})


class AcceptanceLeaseLostError(RuntimeError):
    """The run's lease moved to another worker attempt while this one worked."""


class EvaluationAcceptanceWorker:
    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        runner: AcceptanceRunner = run_acceptance,
        scorer: AcceptanceScorer = score_acceptance_phase,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._runner = runner
        self._scorer = scorer
        self._poll_interval = settings.evaluation_acceptance_poll_interval_seconds
        self._lease_seconds = settings.evaluation_acceptance_lease_seconds
        self._lease_renew_interval = (
            settings.evaluation_acceptance_lease_renew_interval_seconds
        )
        self._max_attempts = settings.evaluation_acceptance_max_attempts
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:evaluation-acceptance:"
            f"{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()
        self._wakeup_event = asyncio.Event()

    def notify_work_available(self) -> None:
        wakeup = getattr(self, "_wakeup_event", None)
        if wakeup is not None:
            wakeup.set()

    async def run(self) -> None:
        logger.info(
            "Evaluation acceptance worker started: worker_id={}", self._worker_id
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Evaluation acceptance worker iteration failed")
                    processed = False
                if not processed:
                    await wait_for_any_event(
                        self._stop_event,
                        getattr(self, "_wakeup_event", None),
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Evaluation acceptance worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        await self._requeue_expired()
        claim = await self._claim_next()
        if claim is None:
            return False
        await self._process(claim)
        return True

    async def _requeue_expired(self) -> None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            async with session.begin():
                requeued, failed = await EvaluationAcceptanceRepository(
                    session
                ).requeue_expired(max_attempts=self._max_attempts)
        if requeued or failed:
            logger.warning(
                "Evaluation acceptance runs with expired leases: requeued={} failed={}",
                requeued,
                failed,
            )

    async def _claim_next(self) -> EvaluationAcceptanceClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            async with session.begin():
                return await EvaluationAcceptanceRepository(session).claim_next(
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                )

    async def _process(self, claim: EvaluationAcceptanceClaim) -> None:
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._heartbeat(claim, lease_lost),
            name=f"evaluation-acceptance-heartbeat:{claim.run_id}",
        )
        processing = asyncio.create_task(
            self._execute(claim),
            name=f"evaluation-acceptance-run:{claim.run_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (processing, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not processing.done():
                logger.warning(
                    "Evaluation acceptance run abandoned after lease ownership changed: "
                    "run_id={}, worker_id={}, attempt_count={}",
                    claim.run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            with suppress(TimeoutError):
                await asyncio.shield(
                    asyncio.wait_for(self._release_claim(claim), timeout=5)
                )
            raise
        except AcceptanceLeaseLostError:
            logger.warning(
                "Evaluation acceptance run lost its lease mid-run: run_id={}",
                claim.run_id,
            )
        except Exception as error:
            logger.opt(exception=error).error(
                "Evaluation acceptance run failed: run_id={} phase={}",
                claim.run_id,
                claim.phase,
            )
            await self._save_failure(claim, error)
        finally:
            await _cancel_tasks(processing, heartbeat, lost_waiter)

    def _build_options(self, claim: EvaluationAcceptanceClaim) -> AcceptanceRunOptions:
        settings = self._settings
        phase = claim.phase
        return AcceptanceRunOptions(
            dataset_dir=Path(settings.evaluation_acceptance_dataset_dir).expanduser(),
            run_dir=Path(claim.run_dir),
            phases=(phase,),
            field_catalog=Path(settings.evaluation_acceptance_field_catalog).expanduser(),
            jd_profile_scenario=settings.evaluation_acceptance_jd_profile_scenario,
            resume_profile_scenario=(
                settings.evaluation_acceptance_resume_profile_scenario
            ),
            model=claim.requested_model,
            jd_limit=claim.sample_limit if phase == "jd" else None,
            resume_limit=claim.sample_limit if phase == "resume" else None,
            matching_limit=claim.sample_limit if phase == "matching" else None,
            derive_resume_cases_from_matching=phase == "matching",
            jd_concurrency=claim.concurrency,
            resume_concurrency=claim.concurrency,
            jd_max_output_tokens=settings.evaluation_acceptance_jd_max_output_tokens,
            resume_max_output_tokens=(
                settings.evaluation_acceptance_resume_max_output_tokens
            ),
            # A retried attempt keeps finished cases and redoes only failed ones.
            retry_failed=claim.attempt_count > 1,
            extra_context={
                "evaluation_acceptance_run_id": claim.run_id,
                "workspace_id": claim.workspace_id,
                "attempt_count": claim.attempt_count,
            },
        )

    async def _execute(self, claim: EvaluationAcceptanceClaim) -> None:
        options = self._build_options(claim)
        progress: dict[str, dict[str, int]] = {}

        async def on_progress(event: AcceptancePhaseProgress) -> None:
            progress[event.phase] = {
                "finished": event.finished,
                "total": event.total,
                "succeeded": event.succeeded,
                "failed": event.failed,
            }
            await self._write_progress(claim, progress)

        context = await self._runner(
            options,
            settings=self._settings,
            on_progress=on_progress,
        )
        case_ids = _scored_case_ids(context, claim.phase)
        score = await asyncio.to_thread(
            self._scorer,
            options.dataset_dir,
            options.run_dir,
            claim.phase,
            case_ids=case_ids,
        )
        report = _persisted_report(score, options.run_dir, claim.phase, context)
        await self._finish(claim, context, score, report, progress)

    async def _write_progress(
        self,
        claim: EvaluationAcceptanceClaim,
        progress: dict[str, dict[str, int]],
    ) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                repository = EvaluationAcceptanceRepository(session)
                run = await repository.lock_owned(
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                if run is None:
                    raise AcceptanceLeaseLostError(claim.run_id)
                repository.apply_progress(run, progress)

    async def _finish(
        self,
        claim: EvaluationAcceptanceClaim,
        context: dict[str, Any],
        score: AcceptancePhaseScore,
        report: dict[str, Any],
        progress: dict[str, dict[str, int]],
    ) -> None:
        effective_models = context.get("effective_models") or {}
        effective_phase = "jd" if claim.phase == "jd" else "resume"
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                repository = EvaluationAcceptanceRepository(session)
                run = await repository.lock_owned(
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                if run is None:
                    raise AcceptanceLeaseLostError(claim.run_id)
                if progress:
                    repository.apply_progress(run, progress)
                metrics = {
                    key: value
                    for key, value in score.metrics.items()
                    if key not in _NON_RATE_METRICS
                }
                run.metrics = metrics
                run.thresholds = {score.metric_name: score.threshold}
                run.primary_metric = score.metric_name
                run.metric_policy_version = score.policy_version
                run.passed = score.passed
                run.report = report
                run.prediction_sha256 = dict(context.get("prediction_sha256") or {})
                profiles = context.get("profiles") or {}
                if isinstance(profiles.get(effective_phase), dict):
                    run.llm_profile = dict(profiles[effective_phase])
                if effective_models.get(effective_phase):
                    run.effective_model = str(effective_models[effective_phase])
                run.status = EvaluationAcceptanceRunStatus.SUCCEEDED.value
                run.error_message = None
                run.finished_at = datetime.now(UTC)
                run.locked_by = None
                run.locked_until = None

    async def _save_failure(
        self,
        claim: EvaluationAcceptanceClaim,
        error: BaseException,
    ) -> None:
        message = f"{type(error).__name__}: {error}"[:4000]
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                run = await EvaluationAcceptanceRepository(session).lock_owned(
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                if run is None:
                    return
                run.status = EvaluationAcceptanceRunStatus.FAILED.value
                run.error_message = message
                run.finished_at = datetime.now(UTC)
                run.locked_by = None
                run.locked_until = None

    async def _release_claim(self, claim: EvaluationAcceptanceClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                await EvaluationAcceptanceRepository(session).release(
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )

    async def _heartbeat(
        self,
        claim: EvaluationAcceptanceClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._session_factory() as session:
                    set_workspace_scope(session, claim.workspace_id)
                    async with session.begin():
                        renewed = await EvaluationAcceptanceRepository(
                            session
                        ).renew_lease(
                            run_id=claim.run_id,
                            worker_id=self._worker_id,
                            attempt_count=claim.attempt_count,
                            lease_seconds=self._lease_seconds,
                        )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Evaluation acceptance lease renewal failed: run_id={}",
                    claim.run_id,
                )
                continue
            if not renewed:
                lease_lost.set()
                return


def _scored_case_ids(context: dict[str, Any], phase: str) -> Collection[str] | None:
    case_ids = context.get("case_ids")
    if isinstance(case_ids, dict) and isinstance(case_ids.get(phase), list):
        return [str(value) for value in case_ids[phase]]
    return None


def _prediction_errors(run_dir: Path, phase: str) -> dict[str, dict[str, str]]:
    """``case_id -> {error_type, error}`` for cases whose inference failed."""
    path = run_dir / f"{phase}_predictions.jsonl"
    if not path.is_file():
        return {}
    errors: dict[str, dict[str, str]] = {}
    for record in _read_jsonl(path):
        metadata = record.get("metadata")
        if not isinstance(metadata, dict) or metadata.get("status") == "succeeded":
            continue
        errors[str(record.get("case_id"))] = {
            "error_type": str(metadata.get("error_type") or "PredictionFailed"),
            "error": str(metadata.get("error") or "")[:1000],
        }
    return errors


def _persisted_report(
    score: AcceptancePhaseScore,
    run_dir: Path,
    phase: str,
    context: dict[str, Any],
) -> dict[str, Any]:
    """The scorer's phase report, enriched with inference errors and bounded in size."""
    report = dict(score.report)
    errors = _prediction_errors(run_dir, phase)
    failures: list[dict[str, Any]] = []
    for item in report.get("failures") or []:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        detail = errors.get(str(entry.get("case_id")))
        if detail is not None:
            entry.update(detail)
        failures.append(entry)
    report["failures"] = failures[:_MAX_STORED_FAILURES]
    report["failures_truncated"] = len(failures) > _MAX_STORED_FAILURES
    report["unmapped_diagnostics"] = score.unmapped_diagnostics[:_MAX_STORED_DIAGNOSTICS]
    report["unmapped_count"] = len(score.unmapped_diagnostics)
    report["scored_case_ids"] = list(_scored_case_ids(context, phase) or [])
    report["inference_counts"] = dict((context.get("counts") or {}).get(phase) or {})
    report["dataset_id"] = score.dataset_id
    report["dataset_version"] = score.dataset_version
    report["policy_version"] = score.policy_version
    return report


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


__all__ = [
    "AcceptanceLeaseLostError",
    "EvaluationAcceptanceWorker",
]

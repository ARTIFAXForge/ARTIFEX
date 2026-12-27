from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from typing import Literal, Sequence
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.job_comprehensive_quality import StatusObservationInput
from artifex.ingestion.job_status import RefreshEnrollment, StatusRefreshPolicy
from artifex.models.data_source import DataSource
from artifex.models.job_comprehensive_quality import (
    JobStatusObservation,
    JobStatusRefreshState,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres.sql_dialect import is_mysql, mysql_null_ordering


DISCOVERY_LISTING_STATUS_POLICY_VERSION = "discovery-listing-status-v1"
DISCOVERY_LISTING_MONITORED_REASON = "DISCOVERY_LISTING_MONITORED"


@dataclass(frozen=True, slots=True)
class JobTemporalContext:
    raw_posting_id: str
    published_at: datetime | None
    collected_at: datetime
    source_type: str
    latest_observation: JobStatusObservation | None


@dataclass(frozen=True, slots=True)
class DiscoveryListingObservation:
    raw_posting_id: str
    source_id: str
    source_job_key: str
    crawl_run_id: str
    endpoint_id: str
    observed_status: Literal["active", "inactive"]
    observed_at: datetime
    listing_url: str | None = None
    listing_scan_complete: bool = False


@dataclass(frozen=True, slots=True)
class StatusRefreshClaim:
    workspace_id: str
    raw_posting_id: str
    worker_id: str
    attempt_count: int
    locked_until: datetime
    refresh_attempt_id: str
    source_url: str
    etag: str | None
    last_modified: str | None
    external_id: str
    title: str
    company: str | None
    previous_status: str | None
    previous_observed_at: datetime | None
    pending_status: str | None
    pending_status_count: int
    pending_status_first_seen_at: datetime | None
    reclaimed: bool
    previous_observation_id: str | None = None
    previous_body_digest: str | None = None
    previous_confidence: float | None = None
    previous_classification_policy_version: str | None = None
    previous_machine_reason_code: str | None = None
    previous_matched_posting_identity: str | None = None
    previous_requested_url: str | None = None
    previous_final_url: str | None = None


class JobStatusRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest_observation(
        self,
        raw_posting_id: str,
        *,
        observed_at_lte: datetime | None = None,
    ) -> JobStatusObservation | None:
        statement = select(JobStatusObservation).where(
            JobStatusObservation.raw_posting_id == raw_posting_id
        )
        if observed_at_lte is not None:
            statement = statement.where(
                JobStatusObservation.observed_at <= observed_at_lte
            )
        return await self._session.scalar(
            statement.order_by(
                JobStatusObservation.observed_at.desc(),
                JobStatusObservation.created_at.desc(),
                JobStatusObservation.observation_id.desc(),
            ).limit(1)
        )

    async def get_temporal_context(
        self,
        raw_posting_id: str,
        *,
        query_as_of: datetime,
    ) -> JobTemporalContext | None:
        row = (
            await self._session.execute(
                select(
                    RawJobPosting.raw_posting_id,
                    RawJobPosting.published_at,
                    RawJobPosting.collected_at,
                    DataSource.source_type,
                )
                .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
                .where(RawJobPosting.raw_posting_id == raw_posting_id)
            )
        ).one_or_none()
        if row is None:
            return None
        return JobTemporalContext(
            raw_posting_id=row.raw_posting_id,
            published_at=row.published_at,
            collected_at=row.collected_at,
            source_type=row.source_type,
            latest_observation=await self.get_latest_observation(
                raw_posting_id,
                observed_at_lte=query_as_of,
            ),
        )

    async def record_discovery_observations(
        self,
        *,
        workspace_id: str,
        observations: Sequence[DiscoveryListingObservation],
        now: datetime,
    ) -> int:
        if not observations:
            return 0

        values: list[dict[str, object]] = []
        for observation in observations:
            if (
                observation.observed_status == "inactive"
                and not observation.listing_scan_complete
            ):
                raise ValueError("只有完整岗位列表扫描才能判定自动导入岗位不在招")
            identity = "\x1f".join(
                (
                    workspace_id,
                    observation.raw_posting_id,
                    observation.crawl_run_id,
                    observation.observed_status,
                )
            )
            identity_digest = sha256(identity.encode()).hexdigest()
            payload = {
                "source_id": observation.source_id,
                "source_job_key": observation.source_job_key[:1024],
                "crawl_run_id": observation.crawl_run_id,
                "endpoint_id": observation.endpoint_id,
                "listing_url": (
                    observation.listing_url[:2048]
                    if observation.listing_url is not None
                    else None
                ),
                "listing_presence": observation.observed_status == "active",
                "listing_scan_complete": observation.listing_scan_complete,
            }
            evidence = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            values.append(
                {
                    "workspace_id": workspace_id,
                    "observation_id": f"jobobs_{identity_digest[:24]}",
                    "refresh_attempt_id": f"discovery_{identity_digest[:32]}",
                    "raw_posting_id": observation.raw_posting_id,
                    "observed_status": observation.observed_status,
                    "observed_at": observation.observed_at,
                    "evidence_type": "page_marker",
                    "evidence_digest": sha256(evidence.encode()).hexdigest(),
                    "evidence_payload": payload,
                    "source_snapshot_ref": payload["listing_url"],
                    "classification_policy_version": (
                        DISCOVERY_LISTING_STATUS_POLICY_VERSION
                    ),
                    "confidence": Decimal(
                        "1.0000"
                        if observation.observed_status == "active"
                        else "0.9500"
                    ),
                    "observation_origin": "realtime",
                }
            )
        inserted_rows: Sequence[object] = ()
        if is_mysql(self._session):
            attempt_ids = [str(item["refresh_attempt_id"]) for item in values]
            existing_attempt_ids = set(
                (
                    await self._session.scalars(
                        select(JobStatusObservation.refresh_attempt_id).where(
                            JobStatusObservation.workspace_id == workspace_id,
                            JobStatusObservation.refresh_attempt_id.in_(attempt_ids),
                        )
                    )
                ).all()
            )
            await self._session.execute(
                mysql_insert(JobStatusObservation)
                .prefix_with("IGNORE")
                .values(values)
            )
            inserted_attempt_ids = {
                str(item["refresh_attempt_id"])
                for item in values
                if str(item["refresh_attempt_id"]) not in existing_attempt_ids
            }
            inserted_raw_posting_ids = {
                str(item["raw_posting_id"])
                for item in values
                if str(item["refresh_attempt_id"]) in inserted_attempt_ids
            }
        else:
            result = await self._session.execute(
                postgres_insert(JobStatusObservation)
                .values(values)
                .on_conflict_do_nothing(
                    constraint="uq_job_status_observations_refresh_attempt"
                )
                .returning(JobStatusObservation.raw_posting_id)
            )
            inserted_rows = result.scalars().all()
            inserted_raw_posting_ids = set(inserted_rows)
        if inserted_raw_posting_ids:
            # The observation insert and this transition share one transaction.
            # An idempotent replay therefore cannot fence a newer refresh lease.
            await self._session.execute(
                update(JobStatusRefreshState)
                .where(
                    JobStatusRefreshState.workspace_id == workspace_id,
                    JobStatusRefreshState.raw_posting_id.in_(
                        inserted_raw_posting_ids
                    ),
                )
                .values(
                    refreshability="disabled",
                    normalized_source_url=None,
                    status="suspended",
                    next_refresh_at=None,
                    pending_status=None,
                    pending_status_count=0,
                    pending_status_first_seen_at=None,
                    locked_by=None,
                    locked_until=None,
                    refresh_attempt_id=None,
                    disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
                    updated_at=now,
                )
            )
        if is_mysql(self._session):
            return len(inserted_attempt_ids)
        return len(inserted_rows)

    async def upsert_refresh_state(
        self,
        *,
        workspace_id: str,
        raw_posting_id: str,
        enrollment: RefreshEnrollment,
        now: datetime,
    ) -> JobStatusRefreshState:
        state = await self._session.scalar(
            select(JobStatusRefreshState)
            .where(JobStatusRefreshState.raw_posting_id == raw_posting_id)
            .with_for_update()
        )
        if state is None:
            state = JobStatusRefreshState(
                workspace_id=workspace_id,
                raw_posting_id=raw_posting_id,
                refreshability=enrollment.refreshability,
                normalized_source_url=enrollment.normalized_source_url,
                status=enrollment.status,
                next_refresh_at=enrollment.next_refresh_at,
                last_attempt_at=None,
                last_success_at=None,
                last_http_status=None,
                consecutive_failures=0,
                last_error_code=None,
                pending_status=None,
                pending_status_count=0,
                pending_status_first_seen_at=None,
                etag=None,
                last_modified=None,
                locked_by=None,
                locked_until=None,
                attempt_count=0,
                refresh_attempt_id=None,
                disabled_reason=enrollment.disabled_reason,
                updated_at=now,
            )
            self._session.add(state)
            return state

        if state.normalized_source_url == enrollment.normalized_source_url and (
            (
                enrollment.disabled_reason == DISCOVERY_LISTING_MONITORED_REASON
                and state.disabled_reason == DISCOVERY_LISTING_MONITORED_REASON
                and state.refreshability == enrollment.refreshability
                and state.status == enrollment.status
                and state.next_refresh_at == enrollment.next_refresh_at
            )
            or (
                enrollment.disabled_reason != DISCOVERY_LISTING_MONITORED_REASON
                and state.disabled_reason != DISCOVERY_LISTING_MONITORED_REASON
            )
        ):
            return state

        state.refreshability = enrollment.refreshability
        state.normalized_source_url = enrollment.normalized_source_url
        state.status = enrollment.status
        state.next_refresh_at = enrollment.next_refresh_at
        state.last_http_status = None
        state.consecutive_failures = 0
        state.last_error_code = None
        state.pending_status = None
        state.pending_status_count = 0
        state.pending_status_first_seen_at = None
        state.etag = None
        state.last_modified = None
        state.locked_by = None
        state.locked_until = None
        state.refresh_attempt_id = None
        state.disabled_reason = enrollment.disabled_reason
        state.updated_at = now
        return state

    async def claim_due(
        self,
        *,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
    ) -> StatusRefreshClaim | None:
        state = await self._session.scalar(
            select(JobStatusRefreshState)
            .where(
                JobStatusRefreshState.refreshability == "eligible",
                or_(
                    and_(
                        JobStatusRefreshState.status.in_(("pending", "waiting")),
                        JobStatusRefreshState.next_refresh_at.is_not(None),
                        JobStatusRefreshState.next_refresh_at <= now,
                    ),
                    and_(
                        JobStatusRefreshState.status == "running",
                        JobStatusRefreshState.locked_until.is_not(None),
                        JobStatusRefreshState.locked_until <= now,
                    ),
                ),
            )
            .order_by(
                *(
                    (
                        *mysql_null_ordering(
                            JobStatusRefreshState.next_refresh_at,
                            descending=True,
                        ),
                        JobStatusRefreshState.raw_posting_id.asc(),
                    )
                    if is_mysql(self._session)
                    else (
                        JobStatusRefreshState.next_refresh_at.asc().nullsfirst(),
                        JobStatusRefreshState.raw_posting_id.asc(),
                    )
                )
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if state is None:
            return None
        if not state.normalized_source_url:
            raise RuntimeError("eligible 刷新状态缺少 URL")

        reclaimed = state.status == "running"
        posting = await self._session.get(RawJobPosting, state.raw_posting_id)
        if posting is None:
            return None
        previous = await self.get_latest_observation(
            state.raw_posting_id,
            observed_at_lte=now,
        )
        previous_evidence = (
            previous.evidence_payload
            if previous is not None and isinstance(previous.evidence_payload, dict)
            else {}
        )
        refresh_attempt_id = state.refresh_attempt_id or f"jdrfr_{uuid4().hex}"
        state.status = "running"
        state.locked_by = worker_id
        state.locked_until = locked_until
        state.attempt_count = int(state.attempt_count or 0) + 1
        state.refresh_attempt_id = refresh_attempt_id
        state.last_attempt_at = now
        state.updated_at = now
        return StatusRefreshClaim(
            workspace_id=state.workspace_id,
            raw_posting_id=state.raw_posting_id,
            worker_id=worker_id,
            attempt_count=state.attempt_count,
            locked_until=locked_until,
            refresh_attempt_id=refresh_attempt_id,
            source_url=state.normalized_source_url,
            etag=state.etag,
            last_modified=state.last_modified,
            external_id=posting.external_id,
            title=posting.title,
            company=posting.company,
            previous_status=(previous.observed_status if previous else None),
            previous_observed_at=(previous.observed_at if previous else None),
            pending_status=state.pending_status,
            pending_status_count=state.pending_status_count,
            pending_status_first_seen_at=state.pending_status_first_seen_at,
            reclaimed=reclaimed,
            previous_observation_id=(previous.observation_id if previous else None),
            previous_body_digest=_optional_evidence_text(
                previous_evidence,
                "body_digest",
            ),
            previous_confidence=(
                float(previous.confidence)
                if previous is not None and previous.confidence is not None
                else None
            ),
            previous_classification_policy_version=(
                previous.classification_policy_version if previous else None
            ),
            previous_machine_reason_code=_optional_evidence_text(
                previous_evidence,
                "machine_reason_code",
            ),
            previous_matched_posting_identity=_optional_evidence_text(
                previous_evidence,
                "matched_posting_identity",
            ),
            previous_requested_url=_optional_evidence_text(
                previous_evidence,
                "requested_url",
            ),
            previous_final_url=_optional_evidence_text(
                previous_evidence,
                "final_url",
            ),
        )

    async def renew_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(JobStatusRefreshState)
            .where(
                JobStatusRefreshState.raw_posting_id == claim.raw_posting_id,
                JobStatusRefreshState.status == "running",
                JobStatusRefreshState.locked_by == claim.worker_id,
                JobStatusRefreshState.attempt_count == claim.attempt_count,
                JobStatusRefreshState.refresh_attempt_id
                == claim.refresh_attempt_id,
                JobStatusRefreshState.locked_until > now,
            )
            .values(locked_until=locked_until, updated_at=now)
        )
        return result.rowcount == 1

    async def complete_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        observation: JobStatusObservation,
        next_refresh_at: datetime,
        now: datetime,
        http_status: int,
        etag: str | None,
        last_modified: str | None,
        pending_status: str | None,
        pending_status_count: int,
        pending_status_first_seen_at: datetime | None,
    ) -> bool:
        state = await self._lock_active_claim(claim, now=now)
        if state is None:
            return False
        values = {
            column.name: getattr(observation, column.name)
            for column in JobStatusObservation.__table__.columns
            if column.name != "created_at"
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(JobStatusObservation)
                .prefix_with("IGNORE")
                .values(**values)
            )
        else:
            await self._session.execute(
                postgres_insert(JobStatusObservation)
                .values(**values)
                .on_conflict_do_nothing(
                    constraint="uq_job_status_observations_refresh_attempt"
                )
            )
        state.status = "waiting"
        state.next_refresh_at = next_refresh_at
        state.last_success_at = observation.observed_at
        state.last_http_status = http_status
        state.consecutive_failures = 0
        state.last_error_code = None
        state.pending_status = pending_status
        state.pending_status_count = pending_status_count
        state.pending_status_first_seen_at = pending_status_first_seen_at
        state.etag = etag
        state.last_modified = last_modified
        state.locked_by = None
        state.locked_until = None
        state.refresh_attempt_id = None
        state.disabled_reason = None
        state.updated_at = now
        return True

    async def record_retryable_failure(
        self,
        claim: StatusRefreshClaim,
        *,
        now: datetime,
        error_code: str,
        http_status: int | None,
        policy: StatusRefreshPolicy,
    ) -> tuple[int, bool] | None:
        state = await self._lock_active_claim(claim, now=now)
        if state is None:
            return None
        state.consecutive_failures = int(state.consecutive_failures or 0) + 1
        state.last_error_code = error_code
        state.last_http_status = http_status
        state.locked_by = None
        state.locked_until = None
        state.updated_at = now
        paused = state.consecutive_failures >= policy.max_consecutive_failures
        if paused:
            state.refreshability = "paused"
            state.status = "suspended"
            state.next_refresh_at = None
            state.disabled_reason = "MAX_CONSECUTIVE_FAILURES"
        else:
            state.status = "waiting"
            state.next_refresh_at = policy.retry_at(
                state.consecutive_failures,
                now=now,
            )
        return state.consecutive_failures, paused

    async def suspend_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        now: datetime,
        error_code: str,
        http_status: int | None,
    ) -> bool:
        state = await self._lock_active_claim(claim, now=now)
        if state is None:
            return False
        state.refreshability = "disabled"
        state.status = "suspended"
        state.next_refresh_at = None
        state.last_error_code = error_code
        state.last_http_status = http_status
        state.disabled_reason = error_code
        state.locked_by = None
        state.locked_until = None
        state.updated_at = now
        return True

    async def release_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        now: datetime,
    ) -> bool:
        state = await self._session.scalar(
            select(JobStatusRefreshState)
            .where(
                JobStatusRefreshState.raw_posting_id == claim.raw_posting_id,
                JobStatusRefreshState.status == "running",
                JobStatusRefreshState.locked_by == claim.worker_id,
                JobStatusRefreshState.attempt_count == claim.attempt_count,
                JobStatusRefreshState.refresh_attempt_id
                == claim.refresh_attempt_id,
            )
            .with_for_update()
        )
        if state is None:
            return False
        state.status = "waiting"
        state.next_refresh_at = now
        state.locked_by = None
        state.locked_until = None
        state.updated_at = now
        return True

    async def _lock_active_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        now: datetime,
    ) -> JobStatusRefreshState | None:
        return await self._session.scalar(
            select(JobStatusRefreshState)
            .where(
                JobStatusRefreshState.raw_posting_id == claim.raw_posting_id,
                JobStatusRefreshState.status == "running",
                JobStatusRefreshState.locked_by == claim.worker_id,
                JobStatusRefreshState.attempt_count == claim.attempt_count,
                JobStatusRefreshState.refresh_attempt_id
                == claim.refresh_attempt_id,
                JobStatusRefreshState.locked_until > now,
            )
            .with_for_update()
        )


def status_observation_input(
    observation: JobStatusObservation | None,
) -> StatusObservationInput | None:
    if observation is None:
        return None
    return StatusObservationInput(
        observation_id=observation.observation_id,
        observed_status=observation.observed_status,
        observed_at=observation.observed_at,
        confidence=(
            float(observation.confidence)
            if observation.confidence is not None
            else None
        ),
    )


def _optional_evidence_text(payload: dict[str, object], key: str) -> str | None:
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


def observation_confidence(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


__all__ = [
    "DISCOVERY_LISTING_MONITORED_REASON",
    "DISCOVERY_LISTING_STATUS_POLICY_VERSION",
    "DiscoveryListingObservation",
    "JobStatusRepository",
    "JobTemporalContext",
    "StatusRefreshClaim",
    "observation_confidence",
    "status_observation_input",
]

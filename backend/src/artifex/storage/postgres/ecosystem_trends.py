"""PostgreSQL boundary for global ecosystem evidence, snapshots, and caches."""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any, Iterable
import zlib

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evolution.ecosystem_schema import (
    EcosystemEvidence,
    SourceCollectionResult,
    TrendTopicSignal,
)
from artifex.evolution.ecosystem_sources import SourceHttpResponse
from artifex.models.ecosystem_trend import (
    EcosystemSemanticCache,
    EcosystemSourceResponseCache,
    EcosystemTrendEvidence,
    EcosystemTrendScanEvidence,
    EcosystemTrendScanRun,
    EcosystemTrendTopicEvidence,
    EcosystemTrendTopicSnapshot,
)
from artifex.models.extraction import Evidence


TAXONOMY_VERSION = "ecosystem-topics/1.1"
SOURCE_POLICY_VERSION = "ecosystem-sources/1.2"


def _stable_id(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode()).hexdigest()[:32]
    return f"{prefix}_{digest}"


def source_cache_key(source_type: str, request_url: str) -> str:
    return sha256(f"{source_type}\x1f{request_url}".encode()).hexdigest()


class EcosystemTrendRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest_scan_run(self) -> EcosystemTrendScanRun | None:
        return await self._session.scalar(
            select(EcosystemTrendScanRun)
            .where(EcosystemTrendScanRun.status.in_(("succeeded", "partial")))
            .order_by(
                EcosystemTrendScanRun.finished_at.desc().nullslast(),
                EcosystemTrendScanRun.created_at.desc(),
            )
            .limit(1)
        )

    async def load_latest_signals(self) -> tuple[TrendTopicSignal, ...]:
        latest = await self.latest_scan_run()
        if latest is None:
            return ()
        rows = (
            await self._session.scalars(
                select(EcosystemTrendTopicSnapshot)
                .where(EcosystemTrendTopicSnapshot.scan_run_id == latest.scan_run_id)
                .order_by(EcosystemTrendTopicSnapshot.topic_id)
            )
        ).all()
        return tuple(_signal_from_payload(dict(row.signal_payload)) for row in rows)

    async def claim_scheduled_scan(
        self,
        *,
        scan_run_id: str,
        started_at: datetime,
        requested_sources: Iterable[str],
    ) -> bool:
        previous = await self.latest_scan_run()
        statement = (
            postgres_insert(EcosystemTrendScanRun)
            .values(
                scan_run_id=scan_run_id,
                previous_scan_run_id=(
                    previous.scan_run_id if previous is not None else None
                ),
                status="running",
                taxonomy_version=TAXONOMY_VERSION,
                source_policy_version=SOURCE_POLICY_VERSION,
                requested_sources=sorted(set(requested_sources)),
                source_results=[],
                evidence_count=0,
                matched_evidence_count=0,
                topic_count=0,
                fetch_request_count=0,
                web_request_count=0,
                cache_hit_count=0,
                llm_request_count=0,
                llm_tokens=0,
                duration_ms=0,
                stage_timings_ms={},
                started_at=started_at,
            )
            .on_conflict_do_nothing(index_elements=[EcosystemTrendScanRun.scan_run_id])
            .returning(EcosystemTrendScanRun.scan_run_id)
        )
        return (await self._session.scalar(statement)) is not None

    async def fail_scan(
        self,
        *,
        scan_run_id: str,
        finished_at: datetime,
        duration_ms: int,
        stage_timings_ms: dict[str, int] | None = None,
        error_code: str,
        error_message: str,
    ) -> None:
        run = await self._session.get(EcosystemTrendScanRun, scan_run_id)
        if run is None:
            return
        run.status = "failed"
        run.finished_at = finished_at
        run.duration_ms = max(0, duration_ms)
        run.stage_timings_ms = dict(stage_timings_ms or {})
        run.error_code = error_code[:100]
        run.error_message = error_message[:2000]
        await self._session.flush()

    async def get_evidence(self, evidence_id: str) -> EcosystemEvidence | None:
        row = await self._session.get(EcosystemTrendEvidence, evidence_id)
        return _evidence_from_row(row) if row is not None else None

    async def get_evidence_batch(
        self,
        evidence_ids: Iterable[str],
    ) -> tuple[EcosystemEvidence, ...]:
        """Load one bounded evidence set without an N-query role-review loop."""
        ordered_ids = tuple(dict.fromkeys(evidence_ids))
        if not ordered_ids:
            return ()
        rows = (
            await self._session.scalars(
                select(EcosystemTrendEvidence).where(
                    EcosystemTrendEvidence.evidence_id.in_(ordered_ids)
                )
            )
        ).all()
        by_id = {row.evidence_id: row for row in rows}
        return tuple(
            _evidence_from_row(by_id[evidence_id])
            for evidence_id in ordered_ids
            if evidence_id in by_id
        )

    async def get_job_evidence_batch(
        self,
        evidence_ids: Iterable[str],
    ) -> dict[str, str]:
        """Load workspace-scoped extracted JD spans for one bounded review."""
        ordered_ids = tuple(dict.fromkeys(evidence_ids))
        if not ordered_ids:
            return {}
        rows = (
            await self._session.execute(
                select(Evidence.evidence_id, Evidence.text_span).where(
                    Evidence.evidence_id.in_(ordered_ids)
                )
            )
        ).all()
        by_id = {str(evidence_id): str(text_span) for evidence_id, text_span in rows}
        return {
            evidence_id: by_id[evidence_id]
            for evidence_id in ordered_ids
            if evidence_id in by_id
        }

    async def save_scan(
        self,
        *,
        scan_run_id: str,
        started_at: datetime,
        finished_at: datetime,
        results: Iterable[SourceCollectionResult],
        evidence: Iterable[EcosystemEvidence],
        signals: Iterable[TrendTopicSignal],
        duration_ms: int,
        stage_timings_ms: dict[str, int] | None = None,
        llm_request_count: int = 0,
        llm_tokens: int = 0,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> EcosystemTrendScanRun:
        result_values = tuple(results)
        evidence_values = tuple(evidence)
        signal_values = tuple(signals)
        previous = await self.latest_scan_run()
        incomplete_count = sum(item.status != "succeeded" for item in result_values)
        if not evidence_values:
            status = "failed"
        elif incomplete_count:
            status = "partial"
        else:
            status = "succeeded"
        run = await self._session.get(EcosystemTrendScanRun, scan_run_id)
        if run is None:
            run = EcosystemTrendScanRun(
                scan_run_id=scan_run_id,
                previous_scan_run_id=(
                    previous.scan_run_id if previous is not None else None
                ),
                status=status,
                taxonomy_version=TAXONOMY_VERSION,
                source_policy_version=SOURCE_POLICY_VERSION,
                requested_sources=sorted(item.source_type for item in result_values),
                source_results=[],
                started_at=started_at,
            )
            self._session.add(run)
        run.status = status
        run.source_results = [item.to_dict() for item in result_values]
        run.evidence_count = len(evidence_values)
        run.matched_evidence_count = len(
            {value for signal in signal_values for value in signal.evidence_ids}
        )
        run.topic_count = len(signal_values)
        fetch_request_count = sum(item.request_count for item in result_values)
        cache_hit_count = sum(item.cache_hit_count for item in result_values)
        run.fetch_request_count = fetch_request_count
        run.web_request_count = max(0, fetch_request_count - cache_hit_count)
        run.cache_hit_count = cache_hit_count
        run.llm_request_count = llm_request_count
        run.llm_tokens = llm_tokens
        run.duration_ms = max(0, duration_ms)
        run.stage_timings_ms = dict(stage_timings_ms or {})
        run.error_code = error_code
        run.error_message = error_message
        run.finished_at = finished_at
        await self._session.flush()

        if evidence_values:
            evidence_insert = postgres_insert(EcosystemTrendEvidence).values(
                [_evidence_values(item) for item in evidence_values]
            )
            await self._session.execute(
                evidence_insert.on_conflict_do_update(
                    index_elements=[EcosystemTrendEvidence.evidence_id],
                    set_={
                        "last_seen_at": func.greatest(
                            EcosystemTrendEvidence.last_seen_at,
                            evidence_insert.excluded.last_seen_at,
                        )
                    },
                )
            )
            await self._session.execute(
                postgres_insert(EcosystemTrendScanEvidence)
                .values(
                    [
                        {"scan_run_id": scan_run_id, "evidence_id": item.evidence_id}
                        for item in evidence_values
                    ]
                )
                .on_conflict_do_nothing()
            )

        snapshot_ids = {
            signal.topic_id: _stable_id("eco_topic", scan_run_id, signal.topic_id)
            for signal in signal_values
        }
        if signal_values:
            await self._session.execute(
                postgres_insert(EcosystemTrendTopicSnapshot).values(
                    [
                        {
                            "topic_snapshot_id": snapshot_ids[signal.topic_id],
                            "scan_run_id": scan_run_id,
                            "topic_id": signal.topic_id,
                            "lifecycle_state": signal.lifecycle_state,
                            "confidence": signal.confidence,
                            "signal_payload": signal.to_dict(),
                        }
                        for signal in signal_values
                    ]
                )
            )
            topic_evidence_values = [
                {
                    "topic_snapshot_id": snapshot_ids[signal.topic_id],
                    "evidence_id": evidence_id,
                }
                for signal in signal_values
                for evidence_id in signal.evidence_ids
            ]
            if topic_evidence_values:
                await self._session.execute(
                    postgres_insert(EcosystemTrendTopicEvidence)
                    .values(topic_evidence_values)
                    .on_conflict_do_nothing()
                )
        await self._session.flush()
        return run

    async def get_cached_response(
        self,
        *,
        source_type: str,
        request_url: str,
        now: datetime,
    ) -> SourceHttpResponse | None:
        row = await self._session.get(
            EcosystemSourceResponseCache,
            source_cache_key(source_type, request_url),
        )
        if row is None or row.expires_at <= now:
            return None
        return SourceHttpResponse(
            url=row.final_url,
            status_code=row.status_code,
            content_type=row.content_type,
            body=_cache_body(row),
            fetched_at=row.fetched_at,
            from_cache=True,
        )

    async def load_active_cached_responses(
        self,
        *,
        now: datetime,
        limit: int = 2_000,
    ) -> dict[str, SourceHttpResponse]:
        rows = (
            await self._session.scalars(
                select(EcosystemSourceResponseCache)
                .where(EcosystemSourceResponseCache.expires_at > now)
                .order_by(EcosystemSourceResponseCache.expires_at.desc())
                .limit(limit)
            )
        ).all()
        return {
            row.cache_key: SourceHttpResponse(
                url=row.final_url,
                status_code=row.status_code,
                content_type=row.content_type,
                body=_cache_body(row),
                fetched_at=row.fetched_at,
                from_cache=True,
            )
            for row in rows
        }

    async def put_cached_response(
        self,
        *,
        source_type: str,
        request_url: str,
        response: SourceHttpResponse,
        cache_ttl_seconds: float,
    ) -> None:
        await self.put_cached_responses(
            ((source_type, request_url, response, cache_ttl_seconds),)
        )

    async def put_cached_responses(
        self,
        values: Iterable[tuple[str, str, SourceHttpResponse, float]],
    ) -> None:
        rows = []
        for source_type, request_url, response, cache_ttl_seconds in values:
            digest = sha256(response.body).hexdigest()
            expires_at = response.fetched_at + timedelta(seconds=cache_ttl_seconds)
            rows.append(
                {
                    "cache_key": source_cache_key(source_type, request_url),
                    "source_type": source_type,
                    "request_url": request_url,
                    "final_url": response.url,
                    "status_code": response.status_code,
                    "content_type": response.content_type,
                    "body": zlib.compress(response.body, level=6),
                    "body_encoding": "zlib",
                    "content_digest": digest,
                    "fetched_at": response.fetched_at,
                    "expires_at": expires_at,
                }
            )
        if not rows:
            return
        cache_insert = postgres_insert(EcosystemSourceResponseCache).values(rows)
        await self._session.execute(
            cache_insert.on_conflict_do_update(
                index_elements=[EcosystemSourceResponseCache.cache_key],
                set_={
                    "final_url": cache_insert.excluded.final_url,
                    "status_code": cache_insert.excluded.status_code,
                    "content_type": cache_insert.excluded.content_type,
                    "body": cache_insert.excluded.body,
                    "body_encoding": cache_insert.excluded.body_encoding,
                    "content_digest": cache_insert.excluded.content_digest,
                    "fetched_at": cache_insert.excluded.fetched_at,
                    "expires_at": cache_insert.excluded.expires_at,
                    "updated_at": func.now(),
                },
            )
        )

    async def get_semantic_cache(
        self,
        *,
        purpose: str,
        input_digest: str,
        prompt_version: str,
        model_name: str,
    ) -> dict[str, Any] | None:
        row = await self._session.scalar(
            select(EcosystemSemanticCache).where(
                EcosystemSemanticCache.purpose == purpose,
                EcosystemSemanticCache.input_digest == input_digest,
                EcosystemSemanticCache.prompt_version == prompt_version,
                EcosystemSemanticCache.model_name == model_name,
            )
        )
        return dict(row.result_payload) if row is not None else None

    async def put_semantic_cache(
        self,
        *,
        cache_key: str,
        purpose: str,
        input_digest: str,
        prompt_version: str,
        model_name: str,
        result_payload: dict[str, Any],
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
    ) -> None:
        await self._session.execute(
            postgres_insert(EcosystemSemanticCache)
            .values(
                cache_key=cache_key,
                purpose=purpose,
                input_digest=input_digest,
                prompt_version=prompt_version,
                model_name=model_name,
                result_payload=result_payload,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
            )
            .on_conflict_do_nothing(constraint="uq_ecosystem_semantic_cache_identity")
        )


def _evidence_values(item: EcosystemEvidence) -> dict[str, Any]:
    return {
        "evidence_id": item.evidence_id,
        "source_type": item.source_type,
        "source_role": item.source_role,
        "source_item_id": item.source_item_id,
        "url": item.url,
        "canonical_url": item.canonical_url,
        "title": item.title,
        "raw_text": item.raw_text,
        "published_at": item.published_at,
        "collected_at": item.collected_at,
        "time_window": item.time_window,
        "rank": item.rank,
        "metrics": item.metrics,
        "canonical_entity": item.canonical_entity,
        "entity_type": item.entity_type,
        "tags": list(item.tags),
        "language": item.language,
        "source_weight": item.source_weight,
        "content_digest": item.content_digest,
        "first_seen_at": item.collected_at,
        "last_seen_at": item.collected_at,
    }


def _cache_body(row: EcosystemSourceResponseCache) -> bytes:
    if row.body_encoding != "zlib":
        raise ValueError(f"unsupported ecosystem cache encoding: {row.body_encoding}")
    return zlib.decompress(bytes(row.body))


def _signal_from_payload(value: dict[str, Any]) -> TrendTopicSignal:
    return TrendTopicSignal(
        topic_id=str(value["topic_id"]),
        topic_name=str(value["topic_name"]),
        capability_id=str(value["capability_id"]),
        capability_name=str(value["capability_name"]),
        lifecycle_state=str(value["lifecycle_state"]),  # type: ignore[arg-type]
        weekly_score=float(value["weekly_score"]),
        monthly_score=float(value["monthly_score"]),
        quarterly_score=float(value["quarterly_score"]),
        momentum=float(value["momentum"]),
        confidence=float(value["confidence"]),
        independent_event_count=int(value["independent_event_count"]),
        source_count=int(value["source_count"]),
        source_role_count=int(value["source_role_count"]),
        practice_source_count=int(value["practice_source_count"]),
        entity_count=int(value["entity_count"]),
        evidence_ids=tuple(str(item) for item in value["evidence_ids"]),
        event_ids=tuple(str(item) for item in value["event_ids"]),
        source_types=tuple(value["source_types"]),  # type: ignore[arg-type]
        source_roles=tuple(value["source_roles"]),  # type: ignore[arg-type]
        entities=tuple(str(item) for item in value["entities"]),
        first_seen_at=datetime.fromisoformat(str(value["first_seen_at"])),
        last_seen_at=datetime.fromisoformat(str(value["last_seen_at"])),
        reason_codes=tuple(str(item) for item in value.get("reason_codes", ())),
    )


def _evidence_from_row(row: EcosystemTrendEvidence) -> EcosystemEvidence:
    return EcosystemEvidence(
        source_type=row.source_type,  # type: ignore[arg-type]
        source_role=row.source_role,  # type: ignore[arg-type]
        source_item_id=row.source_item_id,
        url=row.url,
        title=row.title,
        raw_text=row.raw_text,
        published_at=row.published_at,
        collected_at=row.collected_at,
        time_window=row.time_window,  # type: ignore[arg-type]
        rank=row.rank,
        metrics=dict(row.metrics),
        canonical_entity=row.canonical_entity,
        entity_type=row.entity_type,
        tags=tuple(row.tags),
        language=row.language,
        source_weight=float(row.source_weight),
    )


__all__ = [
    "EcosystemTrendRepository",
    "SOURCE_POLICY_VERSION",
    "TAXONOMY_VERSION",
    "source_cache_key",
]

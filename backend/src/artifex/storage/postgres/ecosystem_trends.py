"""PostgreSQL boundary for global ecosystem evidence, snapshots, and caches."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any, Iterable
import unicodedata
import zlib

from sqlalchemy import Float, Integer, func, or_, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evolution.ecosystem_discovery import (
    SEMANTIC_SCHEMA_VERSION,
    TopicDiscoveryReport,
    discover_topics,
)
from artifex.evolution.ecosystem_schema import (
    EvidenceEntity,
    EvidenceSemanticAnalysis,
    EcosystemEvidence,
    SourceCollectionResult,
    TrendScoreBreakdown,
    TrendTopicSignal,
)
from artifex.evolution.ecosystem_skill_candidates import (
    build_ecosystem_skill_candidates,
)
from artifex.evolution.ecosystem_sources import SourceHttpResponse
from artifex.evolution.ecosystem_topics import TOPIC_DEFINITIONS, TopicDefinition
from artifex.models.ecosystem_trend import (
    EcosystemSemanticCache,
    EcosystemSourceResponseCache,
    EcosystemTrendEvidence,
    EcosystemTrendEvidenceSemantic,
    EcosystemTrendNoveltyCandidate,
    EcosystemTrendScanEvidence,
    EcosystemTrendScanRun,
    EcosystemTrendTopic,
    EcosystemTrendTopicAlias,
    EcosystemTrendTopicEvidence,
    EcosystemTrendTopicSnapshot,
)
from artifex.storage.postgres.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRepository,
)
from artifex.models.extraction import Evidence
from artifex.storage.postgres.sql_dialect import is_mysql, mysql_null_ordering


TAXONOMY_VERSION = "ecosystem-topics/open-world-2.1"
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
                *(
                    (
                        *mysql_null_ordering(
                            EcosystemTrendScanRun.finished_at,
                            descending=True,
                        ),
                        EcosystemTrendScanRun.created_at.desc(),
                    )
                    if is_mysql(self._session)
                    else (
                        EcosystemTrendScanRun.finished_at.desc().nullslast(),
                        EcosystemTrendScanRun.created_at.desc(),
                    )
                )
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

    async def search_signals(
        self,
        *,
        scan_run_id: str,
        lifecycle_state: str | None,
        name_query: str | None,
        limit: int,
    ) -> tuple[tuple[TrendTopicSignal, ...], int]:
        """Filter and rank one snapshot in PostgreSQL before decoding payloads."""

        filters = [EcosystemTrendTopicSnapshot.scan_run_id == scan_run_id]
        if lifecycle_state is not None:
            filters.append(
                EcosystemTrendTopicSnapshot.lifecycle_state == lifecycle_state
            )
        if name_query is not None:
            normalized = _normalize_alias(name_query)
            escaped = (
                normalized.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            alias_match = (
                select(EcosystemTrendTopicAlias.alias_id)
                .where(
                    EcosystemTrendTopicAlias.topic_id
                    == EcosystemTrendTopicSnapshot.topic_id,
                    EcosystemTrendTopicAlias.normalized_alias.ilike(
                        pattern,
                        escape="\\",
                    ),
                )
                .exists()
            )
            payload = EcosystemTrendTopicSnapshot.signal_payload
            filters.append(
                or_(
                    EcosystemTrendTopic.normalized_name.ilike(
                        pattern,
                        escape="\\",
                    ),
                    func.lower(payload["topic_name"].astext).ilike(
                        pattern,
                        escape="\\",
                    ),
                    func.lower(payload["capability_name"].astext).ilike(
                        pattern,
                        escape="\\",
                    ),
                    func.lower(payload["canonical_name"].astext).ilike(
                        pattern,
                        escape="\\",
                    ),
                    alias_match,
                )
            )

        base = (
            select(EcosystemTrendTopicSnapshot)
            .join(
                EcosystemTrendTopic,
                EcosystemTrendTopic.topic_id == EcosystemTrendTopicSnapshot.topic_id,
            )
            .where(*filters)
        )
        total = await self._session.scalar(
            select(func.count()).select_from(base.subquery())
        )
        payload = EcosystemTrendTopicSnapshot.signal_payload
        rows = (
            await self._session.scalars(
                base.order_by(
                    EcosystemTrendTopicSnapshot.confidence.desc(),
                    payload["momentum"].astext.cast(Float).desc(),
                    payload["independent_event_count"].astext.cast(Integer).desc(),
                    EcosystemTrendTopicSnapshot.topic_id,
                ).limit(limit)
            )
        ).all()
        return (
            tuple(_signal_from_payload(dict(row.signal_payload)) for row in rows),
            int(total or 0),
        )

    async def load_topic_definitions(self) -> tuple[TopicDefinition, ...]:
        """Rehydrate the durable registry while preserving seeded role guards."""

        rows = (
            await self._session.scalars(
                select(EcosystemTrendTopic).order_by(
                    EcosystemTrendTopic.created_at,
                    EcosystemTrendTopic.topic_id,
                )
            )
        ).all()
        if not rows:
            return TOPIC_DEFINITIONS
        aliases = (
            await self._session.scalars(
                select(EcosystemTrendTopicAlias).order_by(
                    EcosystemTrendTopicAlias.topic_id,
                    EcosystemTrendTopicAlias.alias,
                )
            )
        ).all()
        aliases_by_topic: dict[str, list[str]] = {}
        for alias in aliases:
            aliases_by_topic.setdefault(alias.topic_id, []).append(alias.alias)
        seeds = {item.topic_id: item for item in TOPIC_DEFINITIONS}
        resolved: dict[str, TopicDefinition] = {}
        domains = {row.topic_id for row in rows if row.topic_type == "domain"}
        remaining = [row for row in rows if row.topic_type != "domain"]
        while remaining:
            ready = [
                row
                for row in remaining
                if row.parent_topic_id is None
                or row.parent_topic_id in domains
                or row.parent_topic_id in resolved
                or row.parent_topic_id in seeds
            ]
            if not ready:
                raise ValueError(
                    "ecosystem topic registry contains an unresolved parent"
                )
            for row in ready:
                remaining.remove(row)
                seed = seeds.get(row.topic_id)
                parent = resolved.get(row.parent_topic_id or "") or seeds.get(
                    row.parent_topic_id or ""
                )
                base = seed or TopicDefinition(
                    topic_id=row.topic_id,
                    topic_name=row.display_name,
                    capability_id=(
                        parent.capability_id
                        if parent is not None
                        else f"cap_{row.topic_id}"
                    ),
                    capability_name=(
                        parent.capability_name
                        if parent is not None
                        else row.display_name
                    ),
                    aliases=(),
                    impacts=parent.impacts if parent is not None else (),
                )
                resolved[row.topic_id] = replace(
                    base,
                    topic_name=row.display_name,
                    canonical_name=row.canonical_name,
                    aliases=tuple(
                        dict.fromkeys(
                            (*base.aliases, *aliases_by_topic.get(row.topic_id, ()))
                        )
                    ),
                    description=row.description,
                    topic_type=row.topic_type,
                    parent_topic_id=row.parent_topic_id,
                    ecosystems=tuple(row.ecosystems),
                    categories=tuple(row.categories),
                    concepts=tuple(row.concepts),
                    use_cases=tuple(row.use_cases),
                    embedding=tuple(float(value) for value in row.embedding),
                    discovery_method=row.discovery_method,
                    created_by=row.created_by,
                    discovery_confidence=float(row.confidence),
                )
        return tuple(
            sorted(
                (
                    *resolved.values(),
                    *(
                        item
                        for item in TOPIC_DEFINITIONS
                        if item.topic_id not in resolved
                    ),
                ),
                key=lambda item: item.topic_id,
            )
        )

    async def load_pending_novelty_evidence(
        self,
        *,
        now: datetime,
        limit: int = 2_000,
        max_age_days: int = 90,
    ) -> tuple[EcosystemEvidence, ...]:
        """Recall still-unresolved evidence across independent scan windows."""

        if limit < 1 or max_age_days < 1:
            raise ValueError("novelty recall bounds must be positive")
        latest = select(
            EcosystemTrendNoveltyCandidate.evidence_id.label("evidence_id"),
            EcosystemTrendNoveltyCandidate.status.label("status"),
            func.row_number()
            .over(
                partition_by=EcosystemTrendNoveltyCandidate.evidence_id,
                order_by=(
                    EcosystemTrendNoveltyCandidate.created_at.desc(),
                    EcosystemTrendNoveltyCandidate.candidate_id.desc(),
                ),
            )
            .label("recency_rank"),
        ).subquery()
        rows = (
            await self._session.scalars(
                select(EcosystemTrendEvidence)
                .join(
                    latest, latest.c.evidence_id == EcosystemTrendEvidence.evidence_id
                )
                .where(
                    latest.c.recency_rank == 1,
                    latest.c.status.in_(("pending", "ambiguous")),
                    EcosystemTrendEvidence.last_seen_at
                    >= now - timedelta(days=max_age_days),
                )
                .order_by(
                    EcosystemTrendEvidence.last_seen_at.desc(),
                    EcosystemTrendEvidence.evidence_id,
                )
                .limit(limit)
            )
        ).all()
        return tuple(_evidence_from_row(row) for row in rows)

    async def claim_scheduled_scan(
        self,
        *,
        scan_run_id: str,
        started_at: datetime,
        requested_sources: Iterable[str],
    ) -> bool:
        previous = await self.latest_scan_run()
        scan_values = {
            "scan_run_id": scan_run_id,
            "previous_scan_run_id": (
                previous.scan_run_id if previous is not None else None
            ),
            "status": "running",
            "taxonomy_version": TAXONOMY_VERSION,
            "source_policy_version": SOURCE_POLICY_VERSION,
            "requested_sources": sorted(set(requested_sources)),
            "source_results": [],
            "evidence_count": 0,
            "matched_evidence_count": 0,
            "topic_count": 0,
            "fetch_request_count": 0,
            "web_request_count": 0,
            "cache_hit_count": 0,
            "llm_request_count": 0,
            "llm_tokens": 0,
            "duration_ms": 0,
            "stage_timings_ms": {},
            "started_at": started_at,
        }
        if is_mysql(self._session):
            result = await self._session.execute(
                mysql_insert(EcosystemTrendScanRun)
                .prefix_with("IGNORE")
                .values(**scan_values)
            )
            return int(result.rowcount or 0) == 1
        statement = (
            postgres_insert(EcosystemTrendScanRun)
            .values(**scan_values)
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

    async def get_evidence_semantic(
        self, evidence_id: str
    ) -> EvidenceSemanticAnalysis | None:
        row = await self._session.get(EcosystemTrendEvidenceSemantic, evidence_id)
        if row is None:
            return None
        return EvidenceSemanticAnalysis(
            evidence_id=row.evidence_id,
            entities=tuple(
                EvidenceEntity(
                    name=str(item["name"]),
                    entity_type=str(item["entity_type"]),
                    confidence=float(item["confidence"]),
                )
                for item in row.entities
            ),
            concepts=tuple(row.concepts),
            ecosystems=tuple(row.ecosystems),
            categories=tuple(row.categories),
            use_cases=tuple(row.use_cases),
            embedding=tuple(float(value) for value in row.embedding),
            embedding_model=row.embedding_model,
            resolution_state=row.resolution_state,  # type: ignore[arg-type]
            novelty_hint=float(row.novelty_hint),
            quality_score=float(row.quality_score),
            source_quality_score=float(row.source_quality_score),
            matched_topic_ids=tuple(row.matched_topic_ids),
            strong_singleton=row.strong_singleton,
            reason_codes=tuple(row.reason_codes),
        )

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
        discovery: TopicDiscoveryReport | None = None,
        stage_timings_ms: dict[str, int] | None = None,
        llm_request_count: int = 0,
        llm_tokens: int = 0,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> EcosystemTrendScanRun:
        result_values = tuple(results)
        evidence_values = tuple(evidence)
        signal_values = tuple(signals)
        discovery_values = discovery or discover_topics(
            evidence_values,
            now=finished_at,
            previous_signals=signal_values,
        )
        previous = await self.latest_scan_run()
        incomplete_count = sum(item.status != "succeeded" for item in result_values)
        if not evidence_values:
            status = "failed"
        elif incomplete_count or error_code is not None:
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
        current_evidence_ids = {item.evidence_id for item in evidence_values}
        run.matched_evidence_count = len(
            {
                value
                for signal in signal_values
                for value in signal.evidence_ids
                if value in current_evidence_ids
            }
        )
        run.topic_count = len(signal_values)
        run.novel_evidence_count = sum(
            item.status in {"pending", "promoted", "ambiguous"}
            for item in discovery_values.novelty_candidates
            if item.evidence_id in current_evidence_ids
        )
        run.ambiguous_evidence_count = sum(
            item.resolution_state == "ambiguous"
            for item in discovery_values.analyses
            if item.evidence_id in current_evidence_ids
        )
        run.noise_evidence_count = sum(
            item.resolution_state == "noise"
            for item in discovery_values.analyses
            if item.evidence_id in current_evidence_ids
        )
        run.discovered_topic_count = sum(
            item.created_by != "seed" for item in signal_values
        )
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
            evidence_rows = [_evidence_values(item) for item in evidence_values]
            scan_evidence_rows = [
                {"scan_run_id": scan_run_id, "evidence_id": item.evidence_id}
                for item in evidence_values
            ]
            if is_mysql(self._session):
                evidence_insert = mysql_insert(EcosystemTrendEvidence).values(
                    evidence_rows
                )
                await self._session.execute(
                    evidence_insert.on_duplicate_key_update(
                        last_seen_at=func.greatest(
                            EcosystemTrendEvidence.last_seen_at,
                            evidence_insert.inserted.last_seen_at,
                        )
                    )
                )
                await self._session.execute(
                    mysql_insert(EcosystemTrendScanEvidence)
                    .prefix_with("IGNORE")
                    .values(scan_evidence_rows)
                )
            else:
                evidence_insert = postgres_insert(EcosystemTrendEvidence).values(
                    evidence_rows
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
                    .values(scan_evidence_rows)
                    .on_conflict_do_nothing()
                )

        await self._save_topic_registry(
            definitions=discovery_values.registry_definitions,
            signals=signal_values,
            observed_at=finished_at,
        )
        await EcosystemSkillCandidateRepository(self._session).upsert(
            build_ecosystem_skill_candidates(
                signal_values,
                definitions=discovery_values.registry_definitions,
            )
        )
        await self._save_evidence_semantics(discovery_values)
        await self._save_novelty_candidates(
            scan_run_id=scan_run_id,
            discovery=discovery_values,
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
                if is_mysql(self._session):
                    await self._session.execute(
                        mysql_insert(EcosystemTrendTopicEvidence)
                        .prefix_with("IGNORE")
                        .values(topic_evidence_values)
                    )
                else:
                    await self._session.execute(
                        postgres_insert(EcosystemTrendTopicEvidence)
                        .values(topic_evidence_values)
                        .on_conflict_do_nothing()
                    )
        await self._session.flush()
        return run

    async def _save_topic_registry(
        self,
        *,
        definitions: Iterable[TopicDefinition],
        signals: Iterable[TrendTopicSignal],
        observed_at: datetime,
    ) -> None:
        signals_by_id = {item.topic_id: item for item in signals}
        aliases: list[dict[str, Any]] = []
        for definition in definitions:
            signal = signals_by_id.get(definition.topic_id)
            topic_values = {
                "topic_id": definition.topic_id,
                "canonical_name": definition.canonical_name or definition.topic_name,
                "normalized_name": _normalize_alias(
                    definition.canonical_name or definition.topic_name
                ),
                "display_name": definition.topic_name,
                "description": definition.description,
                "topic_type": definition.topic_type,
                "parent_topic_id": definition.parent_topic_id,
                "embedding": list(definition.embedding),
                "ecosystems": list(definition.ecosystems),
                "categories": list(definition.categories),
                "concepts": list(definition.concepts),
                "use_cases": list(definition.use_cases),
                "lifecycle_state": (
                    signal.lifecycle_state if signal is not None else "stable"
                ),
                "confidence": (
                    signal.confidence
                    if signal is not None
                    else definition.discovery_confidence
                ),
                "created_by": definition.created_by,
                "discovery_method": definition.discovery_method,
                "first_seen_at": (
                    signal.first_seen_at if signal is not None else observed_at
                ),
                "last_seen_at": (
                    signal.last_seen_at if signal is not None else observed_at
                ),
            }
            if is_mysql(self._session):
                insert = mysql_insert(EcosystemTrendTopic).values(**topic_values)
                await self._session.execute(
                    insert.on_duplicate_key_update(
                        canonical_name=insert.inserted.canonical_name,
                        normalized_name=insert.inserted.normalized_name,
                        display_name=insert.inserted.display_name,
                        description=insert.inserted.description,
                        topic_type=insert.inserted.topic_type,
                        parent_topic_id=insert.inserted.parent_topic_id,
                        embedding=insert.inserted.embedding,
                        ecosystems=insert.inserted.ecosystems,
                        categories=insert.inserted.categories,
                        concepts=insert.inserted.concepts,
                        use_cases=insert.inserted.use_cases,
                        lifecycle_state=insert.inserted.lifecycle_state,
                        confidence=insert.inserted.confidence,
                        first_seen_at=func.least(
                            EcosystemTrendTopic.first_seen_at,
                            insert.inserted.first_seen_at,
                        ),
                        last_seen_at=func.greatest(
                            EcosystemTrendTopic.last_seen_at,
                            insert.inserted.last_seen_at,
                        ),
                        updated_at=func.now(),
                    )
                )
            else:
                insert = postgres_insert(EcosystemTrendTopic).values(**topic_values)
                await self._session.execute(
                    insert.on_conflict_do_update(
                        index_elements=[EcosystemTrendTopic.topic_id],
                        set_={
                            "canonical_name": insert.excluded.canonical_name,
                            "normalized_name": insert.excluded.normalized_name,
                            "display_name": insert.excluded.display_name,
                            "description": insert.excluded.description,
                            "topic_type": insert.excluded.topic_type,
                            "parent_topic_id": insert.excluded.parent_topic_id,
                            "embedding": insert.excluded.embedding,
                            "ecosystems": insert.excluded.ecosystems,
                            "categories": insert.excluded.categories,
                            "concepts": insert.excluded.concepts,
                            "use_cases": insert.excluded.use_cases,
                            "lifecycle_state": insert.excluded.lifecycle_state,
                            "confidence": insert.excluded.confidence,
                            "first_seen_at": func.least(
                                EcosystemTrendTopic.first_seen_at,
                                insert.excluded.first_seen_at,
                            ),
                            "last_seen_at": func.greatest(
                                EcosystemTrendTopic.last_seen_at,
                                insert.excluded.last_seen_at,
                            ),
                            "updated_at": func.now(),
                        },
                    )
                )
            for alias in dict.fromkeys(
                (definition.topic_name, definition.canonical_name, *definition.aliases)
            ):
                if not alias:
                    continue
                normalized = _normalize_alias(alias)
                aliases.append(
                    {
                        "alias_id": _stable_id(
                            "eco_alias", definition.topic_id, normalized
                        ),
                        "topic_id": definition.topic_id,
                        "alias": alias,
                        "normalized_alias": normalized,
                        "alias_type": (
                            "seed" if definition.created_by == "seed" else "learned"
                        ),
                        "source": definition.created_by,
                        "confidence": definition.discovery_confidence,
                    }
                )
        if aliases:
            unique_aliases = {
                (item["topic_id"], item["normalized_alias"]): item for item in aliases
            }
            alias_rows = list(unique_aliases.values())
            if is_mysql(self._session):
                await self._session.execute(
                    mysql_insert(EcosystemTrendTopicAlias)
                    .prefix_with("IGNORE")
                    .values(alias_rows)
                )
            else:
                await self._session.execute(
                    postgres_insert(EcosystemTrendTopicAlias)
                    .values(alias_rows)
                    .on_conflict_do_nothing(
                        constraint="uq_ecosystem_topic_aliases_topic_alias"
                    )
                )

    async def _save_evidence_semantics(self, discovery: TopicDiscoveryReport) -> None:
        if not discovery.analyses:
            return
        values = [
            {
                "evidence_id": item.evidence_id,
                "schema_version": SEMANTIC_SCHEMA_VERSION,
                "entities": [entity.to_dict() for entity in item.entities],
                "concepts": list(item.concepts),
                "ecosystems": list(item.ecosystems),
                "categories": list(item.categories),
                "use_cases": list(item.use_cases),
                "embedding": list(item.embedding),
                "embedding_model": item.embedding_model,
                "resolution_state": item.resolution_state,
                "novelty_hint": item.novelty_hint,
                "quality_score": item.quality_score,
                "source_quality_score": item.source_quality_score,
                "matched_topic_ids": list(item.matched_topic_ids),
                "strong_singleton": item.strong_singleton,
                "reason_codes": list(item.reason_codes),
            }
            for item in discovery.analyses
        ]
        if is_mysql(self._session):
            insert = mysql_insert(EcosystemTrendEvidenceSemantic).values(values)
            await self._session.execute(
                insert.on_duplicate_key_update(
                    **{
                        key: getattr(insert.inserted, key)
                        for key in values[0]
                        if key != "evidence_id"
                    }
                )
            )
        else:
            insert = postgres_insert(EcosystemTrendEvidenceSemantic).values(values)
            await self._session.execute(
                insert.on_conflict_do_update(
                    index_elements=[EcosystemTrendEvidenceSemantic.evidence_id],
                    set_={
                        key: getattr(insert.excluded, key)
                        for key in values[0]
                        if key != "evidence_id"
                    },
                )
            )

    async def _save_novelty_candidates(
        self, *, scan_run_id: str, discovery: TopicDiscoveryReport
    ) -> None:
        if not discovery.novelty_candidates:
            return
        novelty_rows = [
            {
                "candidate_id": _stable_id(
                    "eco_novel",
                    scan_run_id,
                    item.evidence_id,
                ),
                "scan_run_id": scan_run_id,
                "evidence_id": item.evidence_id,
                "cluster_id": item.cluster_id,
                "status": item.status,
                "proposed_topic_id": item.proposed_topic_id,
                "confidence": item.confidence,
                "discovery_method": item.discovery_method,
                "reason_codes": list(item.reason_codes),
            }
            for item in discovery.novelty_candidates
        ]
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(EcosystemTrendNoveltyCandidate)
                .prefix_with("IGNORE")
                .values(novelty_rows)
            )
        else:
            await self._session.execute(
                postgres_insert(EcosystemTrendNoveltyCandidate)
                .values(novelty_rows)
                .on_conflict_do_nothing(constraint="uq_ecosystem_novelty_scan_evidence")
            )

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
        if is_mysql(self._session):
            cache_insert = mysql_insert(EcosystemSourceResponseCache).values(rows)
            await self._session.execute(
                cache_insert.on_duplicate_key_update(
                    final_url=cache_insert.inserted.final_url,
                    status_code=cache_insert.inserted.status_code,
                    content_type=cache_insert.inserted.content_type,
                    body=cache_insert.inserted.body,
                    body_encoding=cache_insert.inserted.body_encoding,
                    content_digest=cache_insert.inserted.content_digest,
                    fetched_at=cache_insert.inserted.fetched_at,
                    expires_at=cache_insert.inserted.expires_at,
                    updated_at=func.now(),
                )
            )
        else:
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
        cache_values = {
            "cache_key": cache_key,
            "purpose": purpose,
            "input_digest": input_digest,
            "prompt_version": prompt_version,
            "model_name": model_name,
            "result_payload": result_payload,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(EcosystemSemanticCache)
                .prefix_with("IGNORE")
                .values(**cache_values)
            )
        else:
            await self._session.execute(
                postgres_insert(EcosystemSemanticCache)
                .values(**cache_values)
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
        canonical_name=str(value.get("canonical_name", value["topic_name"])),
        description=str(value.get("description", "")),
        topic_type=str(value.get("topic_type", "technology")),
        parent_topic_id=(
            str(value["parent_topic_id"])
            if value.get("parent_topic_id") is not None
            else None
        ),
        aliases=tuple(str(item) for item in value.get("aliases", ())),
        ecosystems=tuple(str(item) for item in value.get("ecosystems", ())),
        categories=tuple(str(item) for item in value.get("categories", ())),
        concepts=tuple(str(item) for item in value.get("concepts", ())),
        use_cases=tuple(str(item) for item in value.get("use_cases", ())),
        discovery_method=value.get("discovery_method", "seed"),  # type: ignore[arg-type]
        created_by=str(value.get("created_by", "seed")),
        score_breakdown=TrendScoreBreakdown(
            **{
                key: float(item)
                for key, item in dict(value.get("score_breakdown", {})).items()
                if key in TrendScoreBreakdown.__dataclass_fields__
            }
        ),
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


def _normalize_alias(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


__all__ = [
    "EcosystemTrendRepository",
    "SOURCE_POLICY_VERSION",
    "TAXONOMY_VERSION",
    "source_cache_key",
]

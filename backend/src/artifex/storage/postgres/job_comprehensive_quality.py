from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.job_comprehensive_quality import (
    PROVENANCE_DETECTOR_VERSION,
    ContentCorpusRecord,
    ContentRelationAssessment,
    QualityCorpusSnapshot,
)
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job_comprehensive_quality import (
    JobContentCorpusMember,
    JobContentCorpusSnapshot,
    JobContentRelation,
    JobEmbeddingProjectionState,
)
from artifex.models.raw_job_posting import RawJobPosting


_CONTENT_RELATION_INSERT_BATCH_SIZE = 200
_EMBEDDING_STATE_UPSERT_BATCH_SIZE = 500


@dataclass(frozen=True, slots=True)
class EmbeddingProjectionResult:
    raw_posting_id: str
    projection_hash: str
    projection_version: str
    embedding_model: str
    embedding_dimension: int
    qdrant_collection: str
    qdrant_point_id: str
    projection_status: str
    indexed_at: datetime | None
    last_error_code: str | None = None


class JobComprehensiveQualityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_workspace_corpus_records(
        self,
        *,
        created_before: datetime,
    ) -> tuple[ContentCorpusRecord, ...]:
        return await self._list_corpus_records(created_before=created_before)

    async def _list_corpus_records(
        self,
        *,
        created_before: datetime | None = None,
    ) -> tuple[ContentCorpusRecord, ...]:
        statement = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.title,
                RawJobPosting.company,
                RawJobPosting.location,
                RawJobPosting.published_at,
                RawJobPosting.collected_at,
                CleanedJobPosting.canonical_raw_posting_id,
                CleanedJobPosting.content_hash,
                CleanedJobPosting.cleaning_result,
            )
            .join(
                CleanedJobPosting,
                CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
            )
            .order_by(RawJobPosting.raw_posting_id)
        )
        if created_before is not None:
            statement = statement.where(CleanedJobPosting.created_at <= created_before)
        rows = await self._session.execute(statement)
        return tuple(
            ContentCorpusRecord(
                raw_posting_id=row.raw_posting_id,
                title=row.title,
                company=row.company,
                location=row.location,
                published_at=row.published_at,
                collected_at=row.collected_at,
                canonical_raw_posting_id=row.canonical_raw_posting_id,
                cleaned_content_hash=row.content_hash,
                cleaning_result=row.cleaning_result,
            )
            for row in rows.all()
        )

    async def ensure_corpus_snapshot(
        self,
        snapshot: JobContentCorpusSnapshot,
    ) -> bool:
        snapshot_values = {
            column.name: getattr(snapshot, column.name)
            for column in JobContentCorpusSnapshot.__table__.columns
            if column.name != "created_at"
        }
        inserted_snapshot_id = await self._session.scalar(
            postgres_insert(JobContentCorpusSnapshot)
            .values(**snapshot_values)
            .on_conflict_do_nothing(
                constraint="uq_job_content_corpus_snapshots_filter_policy"
            )
            .returning(JobContentCorpusSnapshot.corpus_snapshot_id)
        )
        return inserted_snapshot_id is not None

    async def _add_corpus_members(
        self,
        members: tuple[JobContentCorpusMember, ...],
    ) -> None:
        if not members:
            return
        member_values = [
            {
                column.name: getattr(member, column.name)
                for column in JobContentCorpusMember.__table__.columns
            }
            for member in members
        ]
        await self._session.execute(
            postgres_insert(JobContentCorpusMember)
            .values(member_values)
            .on_conflict_do_nothing()
        )

    async def ensure_corpus_and_relations(
        self,
        *,
        workspace_id: str,
        corpus: QualityCorpusSnapshot,
        relations: tuple[ContentRelationAssessment, ...],
    ) -> None:
        source_times = sorted(
            source_time
            for record in corpus.records
            for source_time in (record.published_at, record.collected_at)
            if source_time is not None
        )
        snapshot_created = await self.ensure_corpus_snapshot(
            JobContentCorpusSnapshot(
                corpus_snapshot_id=corpus.snapshot_id,
                workspace_id=workspace_id,
                corpus_scope="workspace",
                filter_definition=corpus.filter_definition,
                filter_digest=corpus.filter_digest,
                record_count=len(corpus.records),
                minimum_source_time=(source_times[0] if source_times else None),
                maximum_source_time=(source_times[-1] if source_times else None),
                detector_policy_version=PROVENANCE_DETECTOR_VERSION,
            ),
        )
        if snapshot_created:
            await self._add_corpus_members(
                tuple(
                    JobContentCorpusMember(
                        workspace_id=workspace_id,
                        corpus_snapshot_id=corpus.snapshot_id,
                        raw_posting_id=record.raw_posting_id,
                        cleaned_content_hash=record.cleaned_content_hash,
                        projection_hash=corpus.projections[
                            record.raw_posting_id
                        ].projection_hash,
                    )
                    for record in corpus.records
                )
            )
        await self.add_content_relations(
            workspace_id=workspace_id,
            relations=relations,
        )

    async def add_content_relations(
        self,
        *,
        workspace_id: str,
        relations: tuple[ContentRelationAssessment, ...],
    ) -> int:
        values_by_identity: dict[tuple[str, ...], dict[str, Any]] = {}
        for relation in relations:
            identity = (
                workspace_id,
                relation.left_raw_posting_id,
                relation.right_raw_posting_id,
                relation.detector_version,
                relation.corpus_snapshot_id,
            )
            values_by_identity[identity] = {
                "workspace_id": workspace_id,
                "relation_id": relation.relation_id,
                "left_raw_posting_id": relation.left_raw_posting_id,
                "right_raw_posting_id": relation.right_raw_posting_id,
                "relation_type": relation.relation_type,
                "relation_direction": relation.relation_direction,
                "candidate_source_raw_posting_id": (
                    relation.candidate_source_raw_posting_id
                ),
                "lineage_root_id": relation.lineage_root_id,
                "exact_hash_match": relation.exact_hash_match,
                "copied_span_ratio": Decimal(str(relation.copied_span_ratio)),
                "ngram_jaccard": Decimal(str(relation.ngram_jaccard)),
                "semantic_similarity": (
                    Decimal(str(relation.semantic_similarity))
                    if relation.semantic_similarity is not None
                    else None
                ),
                "template_overlap_ratio": Decimal(str(relation.template_overlap_ratio)),
                "metadata_consistency": Decimal(str(relation.metadata_consistency)),
                "chronology_confidence": Decimal(str(relation.chronology_confidence)),
                "directional_derivation_risk_score": (
                    Decimal(str(relation.directional_derivation_risk_score))
                    if relation.directional_derivation_risk_score is not None
                    else None
                ),
                "left_evidence_segment_ids": relation.left_evidence_segment_ids,
                "right_evidence_segment_ids": relation.right_evidence_segment_ids,
                "corpus_snapshot_id": relation.corpus_snapshot_id,
                "candidate_recall_mode": relation.candidate_recall_mode,
                "detector_version": relation.detector_version,
                "embedding_model_version": relation.embedding_model_version,
                "decision_source": relation.decision_source,
                "review_status": relation.review_status,
                "assessed_at": relation.assessed_at,
            }
        values = tuple(values_by_identity.values())
        inserted = 0
        for offset in range(0, len(values), _CONTENT_RELATION_INSERT_BATCH_SIZE):
            statement = (
                postgres_insert(JobContentRelation)
                .values(values[offset : offset + _CONTENT_RELATION_INSERT_BATCH_SIZE])
                .on_conflict_do_nothing(
                    constraint="uq_job_content_relations_pair_detector_corpus"
                )
                .returning(JobContentRelation.relation_id)
            )
            result = await self._session.execute(statement)
            inserted += len(result.scalars().all())
        return inserted

    async def upsert_embedding_projection_states(
        self,
        *,
        workspace_id: str,
        states: tuple[EmbeddingProjectionResult, ...],
    ) -> None:
        values_by_identity: dict[str, dict[str, Any]] = {}
        for state in states:
            state_identity = "\x1f".join(
                (
                    workspace_id,
                    state.raw_posting_id,
                    state.projection_version,
                    state.embedding_model,
                    str(state.embedding_dimension),
                )
            )
            values_by_identity[state_identity] = {
                "workspace_id": workspace_id,
                "projection_state_id": (
                    f"jdemb_{sha256(state_identity.encode()).hexdigest()[:24]}"
                ),
                "raw_posting_id": state.raw_posting_id,
                "projection_hash": state.projection_hash,
                "projection_version": state.projection_version,
                "embedding_model": state.embedding_model,
                "embedding_dimension": state.embedding_dimension,
                "qdrant_collection": state.qdrant_collection,
                "qdrant_point_id": state.qdrant_point_id,
                "projection_status": state.projection_status,
                "indexed_at": state.indexed_at,
                "last_error_code": state.last_error_code,
                "retry_count": 0,
            }
        values = tuple(values_by_identity.values())
        updated_at = datetime.now(UTC)
        for offset in range(0, len(values), _EMBEDDING_STATE_UPSERT_BATCH_SIZE):
            statement = postgres_insert(JobEmbeddingProjectionState).values(
                values[offset : offset + _EMBEDDING_STATE_UPSERT_BATCH_SIZE]
            )
            statement = statement.on_conflict_do_update(
                constraint="uq_job_embedding_projection_states_projection",
                set_={
                    "projection_hash": statement.excluded.projection_hash,
                    "qdrant_collection": statement.excluded.qdrant_collection,
                    "qdrant_point_id": statement.excluded.qdrant_point_id,
                    "projection_status": statement.excluded.projection_status,
                    "indexed_at": statement.excluded.indexed_at,
                    "last_error_code": statement.excluded.last_error_code,
                    "updated_at": updated_at,
                },
            )
            await self._session.execute(statement)

    async def list_relations_for_posting(
        self,
        raw_posting_id: str,
        *,
        page: int,
        page_size: int,
    ) -> tuple[tuple[JobContentRelation, ...], int]:
        filters = [
            or_(
                JobContentRelation.left_raw_posting_id == raw_posting_id,
                JobContentRelation.right_raw_posting_id == raw_posting_id,
            )
        ]
        total = await self._session.scalar(
            select(func.count()).select_from(JobContentRelation).where(*filters)
        )
        rows = await self._session.scalars(
            select(JobContentRelation)
            .where(*filters)
            .order_by(
                JobContentRelation.assessed_at.desc(),
                JobContentRelation.relation_id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return tuple(rows.all()), int(total or 0)


__all__ = [
    "EmbeddingProjectionResult",
    "JobComprehensiveQualityRepository",
]

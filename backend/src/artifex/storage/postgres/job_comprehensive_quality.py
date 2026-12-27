from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
import re
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.evaluation.job_comprehensive_quality import (
    PROVENANCE_DETECTOR_VERSION,
    ContentCorpusRecord,
    ContentProjection,
    ContentRelationAssessment,
    PROJECTION_VERSION,
    QualityCorpusSnapshot,
)
from artifex.models.import_task import CleanedJobPosting
from artifex.models.data_source import DataSource
from artifex.models.job_comprehensive_quality import (
    JobContentCorpusMember,
    JobContentCorpusSnapshot,
    JobContentLexicalIndexState,
    JobContentLexicalProjection,
    JobContentRelation,
    JobEmbeddingProjectionState,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres.sql_dialect import is_mysql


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


@dataclass(frozen=True, slots=True)
class LexicalIndexSnapshot:
    index_revision: int
    record_count: int
    minimum_source_time: datetime | None
    maximum_source_time: datetime | None


@dataclass(frozen=True, slots=True)
class LexicalCandidateRecall:
    candidates: tuple[ContentCorpusRecord, ...]
    index: LexicalIndexSnapshot


@dataclass(frozen=True, slots=True)
class ContentRelationPostingRecord:
    raw_posting_id: str
    source_id: str
    title: str
    company: str | None
    source_name: str
    source_type: str
    source_url: str | None
    published_at: datetime | None
    collected_at: datetime
    cleaning_result: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ContentRelationDetailRecord:
    relation: JobContentRelation
    current: ContentRelationPostingRecord
    counterpart: ContentRelationPostingRecord


class JobComprehensiveQualityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _list_corpus_records(
        self,
        *,
        created_before: datetime,
        raw_posting_ids: tuple[str, ...],
    ) -> tuple[ContentCorpusRecord, ...]:
        if not raw_posting_ids:
            return ()
        statement = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.source_id,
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
        statement = statement.where(
            CleanedJobPosting.created_at <= created_before,
            RawJobPosting.raw_posting_id.in_(raw_posting_ids),
        )
        rows = await self._session.execute(statement)
        return tuple(
            ContentCorpusRecord(
                raw_posting_id=row.raw_posting_id,
                source_id=row.source_id,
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

    async def list_corpus_records_by_ids(
        self,
        *,
        raw_posting_ids: tuple[str, ...],
        created_before: datetime,
    ) -> tuple[ContentCorpusRecord, ...]:
        return await self._list_corpus_records(
            created_before=created_before,
            raw_posting_ids=raw_posting_ids,
        )

    async def ensure_lexical_projection(
        self,
        *,
        workspace_id: str,
        record: ContentCorpusRecord,
        projection: ContentProjection,
        indexed_at: datetime,
    ) -> LexicalIndexSnapshot:
        state_identity = f"{workspace_id}\x1f{PROJECTION_VERSION}"
        state_id = f"jdlexstate_{sha256(state_identity.encode()).hexdigest()[:24]}"
        state_values = {
            "workspace_id": workspace_id,
            "lexical_index_state_id": state_id,
            "projection_version": PROJECTION_VERSION,
            "index_revision": 0,
            "record_count": 0,
        }
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(JobContentLexicalIndexState)
                .prefix_with("IGNORE")
                .values(**state_values)
            )
        else:
            await self._session.execute(
                postgres_insert(JobContentLexicalIndexState)
                .values(**state_values)
                .on_conflict_do_nothing(
                    constraint="uq_job_content_lexical_index_states_version"
                )
            )
        state = await self._session.scalar(
            select(JobContentLexicalIndexState)
            .where(
                JobContentLexicalIndexState.projection_version
                == PROJECTION_VERSION
            )
            .with_for_update()
        )
        if state is None:
            raise RuntimeError("JD lexical index state 初始化失败")
        existing = await self._session.scalar(
            select(JobContentLexicalProjection).where(
                JobContentLexicalProjection.raw_posting_id
                == record.raw_posting_id,
                JobContentLexicalProjection.projection_version
                == PROJECTION_VERSION,
            )
        )
        unchanged = (
            existing is not None
            and existing.cleaned_content_hash == record.cleaned_content_hash
            and existing.projection_hash == projection.projection_hash
        )
        if not unchanged:
            state.index_revision += 1
            if existing is None:
                state.record_count += 1
                projection_identity = "\x1f".join(
                    (workspace_id, record.raw_posting_id, PROJECTION_VERSION)
                )
                self._session.add(
                    JobContentLexicalProjection(
                        lexical_projection_id=(
                            "jdlex_"
                            f"{sha256(projection_identity.encode()).hexdigest()[:24]}"
                        ),
                        workspace_id=workspace_id,
                        raw_posting_id=record.raw_posting_id,
                        cleaned_content_hash=record.cleaned_content_hash,
                        projection_hash=projection.projection_hash,
                        projection_version=PROJECTION_VERSION,
                        projection_text=projection.projection_text,
                        index_revision=state.index_revision,
                        indexed_at=indexed_at,
                    )
                )
            else:
                existing.cleaned_content_hash = record.cleaned_content_hash
                existing.projection_hash = projection.projection_hash
                existing.projection_text = projection.projection_text
                existing.index_revision = state.index_revision
                existing.indexed_at = indexed_at
            source_times = tuple(
                value
                for value in (record.published_at, record.collected_at)
                if value is not None
            )
            if source_times:
                incoming_min = min(source_times)
                incoming_max = max(source_times)
                state.minimum_source_time = (
                    incoming_min
                    if state.minimum_source_time is None
                    else min(state.minimum_source_time, incoming_min)
                )
                state.maximum_source_time = (
                    incoming_max
                    if state.maximum_source_time is None
                    else max(state.maximum_source_time, incoming_max)
                )
            state.updated_at = indexed_at
            await self._session.flush()
        return _lexical_index_snapshot(state)

    async def recall_lexical_candidates(
        self,
        *,
        target: ContentCorpusRecord,
        projection: ContentProjection,
        created_before: datetime,
        candidate_limit: int,
        trigram_threshold: float,
    ) -> LexicalCandidateRecall:
        if candidate_limit < 1:
            raise ValueError("candidate_limit 必须为正数")
        if not 0 < trigram_threshold <= 1:
            raise ValueError("trigram_threshold 必须在 (0, 1] 范围内")
        if is_mysql(self._session):
            return await self._recall_lexical_candidates_mysql(
                target=target,
                projection=projection,
                created_before=created_before,
                candidate_limit=candidate_limit,
                trigram_threshold=trigram_threshold,
            )
        state_row = (
            await self._session.execute(
                select(
                    JobContentLexicalIndexState,
                    func.set_config(
                        "pg_trgm.similarity_threshold",
                        str(trigram_threshold),
                        True,
                    ).label("trigram_threshold"),
                ).where(
                    JobContentLexicalIndexState.projection_version
                    == PROJECTION_VERSION
                )
            )
        ).one_or_none()
        state = state_row[0] if state_row is not None else None
        if state is None:
            raise RuntimeError("JD lexical index state 不存在，请先执行数据库迁移")
        trigram_score = func.similarity(
            JobContentLexicalProjection.projection_text,
            projection.projection_text,
        )
        common_filters = (
            JobContentLexicalProjection.projection_version
            == PROJECTION_VERSION,
            JobContentLexicalProjection.index_revision
            <= state.index_revision,
            JobContentLexicalProjection.indexed_at <= created_before,
            JobContentLexicalProjection.raw_posting_id
            != target.raw_posting_id,
            RawJobPosting.source_id != target.source_id,
        )
        trigram_distance = JobContentLexicalProjection.projection_text.op("<->")(
            projection.projection_text
        )
        candidate_statement = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.source_id,
                RawJobPosting.title,
                RawJobPosting.company,
                RawJobPosting.location,
                RawJobPosting.published_at,
                RawJobPosting.collected_at,
                CleanedJobPosting.canonical_raw_posting_id,
                CleanedJobPosting.content_hash,
                CleanedJobPosting.cleaning_result,
                trigram_score.label("trigram_score"),
            )
            .select_from(JobContentLexicalProjection)
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.workspace_id
                    == JobContentLexicalProjection.workspace_id,
                    RawJobPosting.raw_posting_id
                    == JobContentLexicalProjection.raw_posting_id,
                ),
            )
            .join(
                CleanedJobPosting,
                and_(
                    CleanedJobPosting.workspace_id
                    == JobContentLexicalProjection.workspace_id,
                    CleanedJobPosting.raw_posting_id
                    == JobContentLexicalProjection.raw_posting_id,
                ),
            )
            .where(
                *common_filters,
                JobContentLexicalProjection.projection_text.op("%")(
                    projection.projection_text
                ),
                CleanedJobPosting.created_at <= created_before,
            )
            .order_by(trigram_distance)
            .limit(candidate_limit)
        )
        rows = (await self._session.execute(candidate_statement)).all()
        candidates = tuple(
            ContentCorpusRecord(
                raw_posting_id=row.raw_posting_id,
                source_id=row.source_id,
                title=row.title,
                company=row.company,
                location=row.location,
                published_at=row.published_at,
                collected_at=row.collected_at,
                canonical_raw_posting_id=row.canonical_raw_posting_id,
                cleaned_content_hash=row.content_hash,
                cleaning_result=row.cleaning_result,
            )
            for row in rows
            if float(row.trigram_score) >= trigram_threshold
        )
        return LexicalCandidateRecall(
            candidates=candidates,
            index=_lexical_index_snapshot(state),
        )

    async def _recall_lexical_candidates_mysql(
        self,
        *,
        target: ContentCorpusRecord,
        projection: ContentProjection,
        created_before: datetime,
        candidate_limit: int,
        trigram_threshold: float,
    ) -> LexicalCandidateRecall:
        state = await self._session.scalar(
            select(JobContentLexicalIndexState).where(
                JobContentLexicalIndexState.projection_version == PROJECTION_VERSION
            )
        )
        if state is None:
            raise RuntimeError("JD lexical index state 不存在，请先执行数据库迁移")
        rows = (
            await self._session.execute(
                select(
                    RawJobPosting.raw_posting_id,
                    RawJobPosting.source_id,
                    RawJobPosting.title,
                    RawJobPosting.company,
                    RawJobPosting.location,
                    RawJobPosting.published_at,
                    RawJobPosting.collected_at,
                    CleanedJobPosting.canonical_raw_posting_id,
                    CleanedJobPosting.content_hash,
                    CleanedJobPosting.cleaning_result,
                    JobContentLexicalProjection.projection_text,
                )
                .select_from(JobContentLexicalProjection)
                .join(
                    RawJobPosting,
                    and_(
                        RawJobPosting.workspace_id
                        == JobContentLexicalProjection.workspace_id,
                        RawJobPosting.raw_posting_id
                        == JobContentLexicalProjection.raw_posting_id,
                    ),
                )
                .join(
                    CleanedJobPosting,
                    and_(
                        CleanedJobPosting.workspace_id
                        == JobContentLexicalProjection.workspace_id,
                        CleanedJobPosting.raw_posting_id
                        == JobContentLexicalProjection.raw_posting_id,
                    ),
                )
                .where(
                    JobContentLexicalProjection.projection_version
                    == PROJECTION_VERSION,
                    JobContentLexicalProjection.index_revision
                    <= state.index_revision,
                    JobContentLexicalProjection.indexed_at <= created_before,
                    JobContentLexicalProjection.raw_posting_id
                    != target.raw_posting_id,
                    RawJobPosting.source_id != target.source_id,
                    CleanedJobPosting.created_at <= created_before,
                )
            )
        ).all()
        target_trigrams = _trigram_shingles(projection.projection_text)
        scored: list[tuple[float, Any]] = []
        for row in rows:
            similarity = _trigram_jaccard(
                target_trigrams,
                _trigram_shingles(row.projection_text),
            )
            if similarity >= trigram_threshold:
                scored.append((similarity, row))
        scored.sort(key=lambda item: (-item[0], item[1].raw_posting_id))
        candidates = tuple(
            ContentCorpusRecord(
                raw_posting_id=row.raw_posting_id,
                source_id=row.source_id,
                title=row.title,
                company=row.company,
                location=row.location,
                published_at=row.published_at,
                collected_at=row.collected_at,
                canonical_raw_posting_id=row.canonical_raw_posting_id,
                cleaned_content_hash=row.content_hash,
                cleaning_result=row.cleaning_result,
            )
            for _, row in scored[:candidate_limit]
        )
        return LexicalCandidateRecall(
            candidates=candidates,
            index=_lexical_index_snapshot(state),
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
        if is_mysql(self._session):
            result = await self._session.execute(
                mysql_insert(JobContentCorpusSnapshot)
                .prefix_with("IGNORE")
                .values(**snapshot_values)
            )
            return int(result.rowcount or 0) > 0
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
        if is_mysql(self._session):
            await self._session.execute(
                mysql_insert(JobContentCorpusMember)
                .prefix_with("IGNORE")
                .values(member_values)
            )
        else:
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
                record_count=corpus.record_count,
                minimum_source_time=(
                    corpus.minimum_source_time
                    if corpus.minimum_source_time is not None
                    else (source_times[0] if source_times else None)
                ),
                maximum_source_time=(
                    corpus.maximum_source_time
                    if corpus.maximum_source_time is not None
                    else (source_times[-1] if source_times else None)
                ),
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
            batch = values[offset : offset + _CONTENT_RELATION_INSERT_BATCH_SIZE]
            if is_mysql(self._session):
                result = await self._session.execute(
                    mysql_insert(JobContentRelation)
                    .prefix_with("IGNORE")
                    .values(batch)
                )
                inserted += max(int(result.rowcount or 0), 0)
                continue
            statement = (
                postgres_insert(JobContentRelation)
                .values(batch)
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
            batch = values[offset : offset + _EMBEDDING_STATE_UPSERT_BATCH_SIZE]
            if is_mysql(self._session):
                statement = mysql_insert(JobEmbeddingProjectionState).values(batch)
                statement = statement.on_duplicate_key_update(
                    projection_hash=statement.inserted.projection_hash,
                    qdrant_collection=statement.inserted.qdrant_collection,
                    qdrant_point_id=statement.inserted.qdrant_point_id,
                    projection_status=statement.inserted.projection_status,
                    indexed_at=statement.inserted.indexed_at,
                    last_error_code=statement.inserted.last_error_code,
                    updated_at=updated_at,
                )
                await self._session.execute(statement)
                continue
            statement = postgres_insert(JobEmbeddingProjectionState).values(batch)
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
        offset: int,
        limit: int,
    ) -> tuple[tuple[JobContentRelation, ...], int]:
        left_posting = aliased(RawJobPosting)
        right_posting = aliased(RawJobPosting)
        filters = [
            or_(
                JobContentRelation.left_raw_posting_id == raw_posting_id,
                JobContentRelation.right_raw_posting_id == raw_posting_id,
            ),
            left_posting.source_id != right_posting.source_id,
        ]
        joins = (
            (
                left_posting,
                and_(
                    left_posting.workspace_id == JobContentRelation.workspace_id,
                    left_posting.raw_posting_id
                    == JobContentRelation.left_raw_posting_id,
                ),
            ),
            (
                right_posting,
                and_(
                    right_posting.workspace_id == JobContentRelation.workspace_id,
                    right_posting.raw_posting_id
                    == JobContentRelation.right_raw_posting_id,
                ),
            ),
        )
        count_statement = select(func.count()).select_from(JobContentRelation)
        relation_statement = select(JobContentRelation)
        for target, condition in joins:
            count_statement = count_statement.join(target, condition)
            relation_statement = relation_statement.join(target, condition)
        total = await self._session.scalar(
            count_statement.where(*filters)
        )
        rows = await self._session.scalars(
            relation_statement
            .where(*filters)
            .order_by(
                JobContentRelation.assessed_at.desc(),
                JobContentRelation.relation_id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        return tuple(rows.all()), int(total or 0)

    async def list_relation_details_for_posting(
        self,
        raw_posting_id: str,
        *,
        offset: int,
        limit: int,
    ) -> tuple[tuple[ContentRelationDetailRecord, ...], int]:
        relations, total = await self.list_relations_for_posting(
            raw_posting_id,
            offset=offset,
            limit=limit,
        )
        posting_ids = {
            posting_id
            for relation in relations
            for posting_id in (
                relation.left_raw_posting_id,
                relation.right_raw_posting_id,
            )
        }
        if not posting_ids:
            return (), total

        rows = (
            await self._session.execute(
                select(
                    RawJobPosting.raw_posting_id,
                    RawJobPosting.source_id,
                    RawJobPosting.title,
                    RawJobPosting.company,
                    DataSource.name.label("source_name"),
                    DataSource.source_type,
                    RawJobPosting.source_url,
                    RawJobPosting.published_at,
                    RawJobPosting.collected_at,
                    CleanedJobPosting.cleaning_result,
                )
                .join(
                    DataSource,
                    and_(
                        DataSource.workspace_id == RawJobPosting.workspace_id,
                        DataSource.source_id == RawJobPosting.source_id,
                    ),
                )
                .join(
                    CleanedJobPosting,
                    and_(
                        CleanedJobPosting.workspace_id
                        == RawJobPosting.workspace_id,
                        CleanedJobPosting.raw_posting_id
                        == RawJobPosting.raw_posting_id,
                    ),
                )
                .where(RawJobPosting.raw_posting_id.in_(posting_ids))
            )
        ).all()
        postings = {
            row.raw_posting_id: ContentRelationPostingRecord(
                raw_posting_id=row.raw_posting_id,
                source_id=row.source_id,
                title=row.title,
                company=row.company,
                source_name=row.source_name,
                source_type=row.source_type,
                source_url=row.source_url,
                published_at=row.published_at,
                collected_at=row.collected_at,
                cleaning_result=row.cleaning_result,
            )
            for row in rows
        }
        details: list[ContentRelationDetailRecord] = []
        for relation in relations:
            current = postings.get(raw_posting_id)
            counterpart_id = (
                relation.right_raw_posting_id
                if relation.left_raw_posting_id == raw_posting_id
                else relation.left_raw_posting_id
            )
            counterpart = postings.get(counterpart_id)
            if current is None or counterpart is None:
                continue
            details.append(
                ContentRelationDetailRecord(
                    relation=relation,
                    current=current,
                    counterpart=counterpart,
                )
            )
        return tuple(details), total


_LEXICAL_SPACE_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+")


def _trigram_shingles(value: str) -> set[str]:
    normalized = _LEXICAL_SPACE_RE.sub(" ", value.lower())
    trigrams: set[str] = set()
    for word in normalized.split():
        padded = f"  {word} "
        trigrams.update(
            padded[index : index + 3] for index in range(len(padded) - 2)
        )
    return trigrams


def _trigram_jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 1.0


def _lexical_index_snapshot(
    state: JobContentLexicalIndexState,
) -> LexicalIndexSnapshot:
    return LexicalIndexSnapshot(
        index_revision=state.index_revision,
        record_count=state.record_count,
        minimum_source_time=state.minimum_source_time,
        maximum_source_time=state.maximum_source_time,
    )


__all__ = [
    "ContentRelationDetailRecord",
    "ContentRelationPostingRecord",
    "EmbeddingProjectionResult",
    "JobComprehensiveQualityRepository",
    "LexicalCandidateRecall",
    "LexicalIndexSnapshot",
]

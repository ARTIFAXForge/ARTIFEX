"""Append current-version JD quality evaluations from persisted extractions.

Run from ``backend/``. The default command is a read-only plan; ``--apply``
revalidates persisted LLM assessments and appends immutable evaluations without
re-extracting JDs. Pass ``--refresh-llm`` only when a fresh model call is needed::

    uv run python tools/rescore_jd_quality.py
    uv run python tools/rescore_jd_quality.py --apply --limit 1
    uv run python tools/rescore_jd_quality.py --apply --concurrency 4
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
import json
from statistics import mean
from typing import Any, Sequence

from pydantic import ValidationError
from sqlalchemy import select

from artifex.core.settings import Settings
from artifex.evaluation.job_comprehensive_quality import (
    PROJECTION_VERSION,
    RUBRIC_VERSION,
    SCORE_POLICY_VERSION,
    ContentCorpusRecord,
    JobComprehensiveEvaluationResult,
    QualityCorpusSnapshot,
    assess_content_independence,
    build_content_projection,
    build_quality_corpus_snapshot,
    compose_comprehensive_evaluation,
    evaluate_temporal_quality,
)
from artifex.evaluation.job_quality import (
    JobQualityEvaluationContext,
    JobQualityEvaluationError,
    JobQualityEvaluationOutcome,
    JobQualityEvaluator,
    rebuild_job_quality_evaluation_from_assessment,
)
from artifex.extraction import JobExtractionOutcome, JobExtractionResult
from artifex.ioc.container import create_container
from artifex.models.data_source import DataSource
from artifex.models.extraction import ExtractionRun
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job_comprehensive_quality import JobContentLexicalIndexState
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.job_comprehensive_quality import (
    EmbeddingProjectionResult,
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant import (
    EmbeddingRecallOutcome,
    JobContentEmbeddingError,
    JobContentEmbeddingIndex,
)


@dataclass(frozen=True, slots=True)
class RescoreTarget:
    context: JobQualityEvaluationContext
    extraction: JobExtractionOutcome
    static_quality: JobQualityEvaluationOutcome
    extraction_id: str
    job_version_id: str
    extraction_model_name: str
    extraction_prompt_version: str
    extractor_version: str


@dataclass(frozen=True, slots=True)
class RescoreOutcome:
    raw_posting_id: str
    evaluation_id: str | None
    status: str
    content_score: float | None = None
    evidence_score: float | None = None
    overall_score: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    error_type: str | None = None
    error: str | None = None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Append current-version JD quality scores from persisted extraction "
            "runs. Without --apply, only print the candidate plan."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Append current-version score records.",
    )
    parser.add_argument(
        "--workspace-id",
        help="Workspace to rescore. Defaults to ARTIFEX_AUTH_DEV_WORKSPACE_ID.",
    )
    parser.add_argument(
        "--raw-posting-id",
        action="append",
        dest="raw_posting_ids",
        help="Restrict to one raw posting id. May be repeated.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of candidates after version filtering.",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Concurrent JD evaluations. Default: 4.",
    )
    parser.add_argument(
        "--refresh-llm",
        action="store_true",
        help=(
            "Call the configured quality LLM again. By default, revalidate "
            "and reuse the persisted LLM assessment before recomputing "
            "deterministic dimensions."
        ),
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.concurrency <= 0:
        parser.error("--concurrency must be greater than zero")
    return args


async def _load_targets_and_index_count(
    *,
    session_factory: AsyncSessionFactory,
    evaluator: JobQualityEvaluator,
    workspace_id: str,
    raw_posting_ids: set[str] | None,
    limit: int | None,
) -> tuple[list[RescoreTarget], int, int, int]:
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        evaluations = list(
            (
                await session.scalars(
                    select(JobQualityEvaluation)
                    .where(JobQualityEvaluation.rubric_version == RUBRIC_VERSION)
                    .order_by(
                        JobQualityEvaluation.created_at.desc(),
                        JobQualityEvaluation.evaluation_id.desc(),
                    )
                )
            ).all()
        )
        latest: list[JobQualityEvaluation] = []
        seen: set[str] = set()
        for evaluation in evaluations:
            if evaluation.raw_posting_id in seen:
                continue
            seen.add(evaluation.raw_posting_id)
            if (
                raw_posting_ids is None
                or evaluation.raw_posting_id in raw_posting_ids
            ):
                latest.append(evaluation)

        current_identities = set(
            (
                await session.execute(
                    select(
                        JobQualityEvaluation.raw_posting_id,
                        JobQualityEvaluation.extraction_id,
                    ).where(
                        JobQualityEvaluation.rubric_version == RUBRIC_VERSION,
                        JobQualityEvaluation.score_scope
                        == "as_of_comprehensive",
                        JobQualityEvaluation.model_name == evaluator.model_name,
                        JobQualityEvaluation.prompt_version
                        == evaluator.prompt_version,
                        JobQualityEvaluation.evaluator_version
                        == evaluator.evaluator_version,
                        JobQualityEvaluation.score_policy_version
                        == SCORE_POLICY_VERSION,
                    )
                )
            ).all()
        )
        candidates = [
            evaluation
            for evaluation in latest
            if (
                evaluation.raw_posting_id,
                evaluation.extraction_id,
            )
            not in current_identities
        ]
        skipped_current = len(latest) - len(candidates)
        raw_by_id = {
            raw.raw_posting_id: raw
            for raw in (
                await session.scalars(
                    select(RawJobPosting).where(
                        RawJobPosting.raw_posting_id.in_(
                            [row.raw_posting_id for row in candidates]
                        )
                    )
                )
            ).all()
        }
        cleaned_by_id = {
            cleaned.cleaned_posting_id: cleaned
            for cleaned in (
                await session.scalars(
                    select(CleanedJobPosting).where(
                        CleanedJobPosting.cleaned_posting_id.in_(
                            [row.cleaned_posting_id for row in candidates]
                        )
                    )
                )
            ).all()
        }
        extraction_by_id = {
            run.extraction_id: run
            for run in (
                await session.scalars(
                    select(ExtractionRun).where(
                        ExtractionRun.extraction_id.in_(
                            [row.extraction_id for row in candidates]
                        )
                    )
                )
            ).all()
        }
        source_ids = {
            raw.source_id for raw in raw_by_id.values()
        }
        source_by_id = {
            source.source_id: source
            for source in (
                await session.scalars(
                    select(DataSource).where(DataSource.source_id.in_(source_ids))
                )
            ).all()
        }
        targets: list[RescoreTarget] = []
        skipped_incompatible = 0
        for evaluation in candidates:
            raw = raw_by_id.get(evaluation.raw_posting_id)
            cleaned = cleaned_by_id.get(evaluation.cleaned_posting_id)
            extraction_run = extraction_by_id.get(evaluation.extraction_id)
            if raw is None or cleaned is None or extraction_run is None:
                skipped_incompatible += 1
                continue
            source = source_by_id.get(raw.source_id)
            if (
                source is None
                or extraction_run.parsed_result is None
                or evaluation.job_version_id is None
            ):
                skipped_incompatible += 1
                continue
            versions = evaluation.evaluation_result.get("versions", {})
            jd_id = evaluation.evaluation_result.get("jd_id")
            if not isinstance(jd_id, str) or not jd_id:
                skipped_incompatible += 1
                continue
            context = JobQualityEvaluationContext(
                jd_id=jd_id,
                raw_posting_id=raw.raw_posting_id,
                cleaned_posting_id=cleaned.cleaned_posting_id,
                source_id=raw.source_id,
                external_id=raw.external_id,
                title=raw.title,
                company=raw.company,
                location=raw.location,
                raw_text=raw.raw_text,
                source_url=raw.source_url,
                raw_content_hash=raw.content_hash,
                published_at=raw.published_at,
                collected_at=raw.collected_at,
                source_name=source.name,
                source_type=source.source_type,
                cleaned_content_hash=cleaned.content_hash,
                canonical_raw_posting_id=cleaned.canonical_raw_posting_id,
                dedup_status=cleaned.dedup_status,
                cleaning_result=cleaned.cleaning_result,
            )
            extractor_version = str(
                versions.get(
                    "extractor_version",
                    "llm-job-extractor/unknown",
                )
            )
            try:
                extraction = JobExtractionOutcome(
                    result=JobExtractionResult.model_validate(
                        extraction_run.parsed_result
                    ),
                    raw_response=extraction_run.raw_response or {},
                    input_tokens=extraction_run.input_tokens or 0,
                    output_tokens=extraction_run.output_tokens or 0,
                    latency_ms=extraction_run.latency_ms or 0,
                )
                static_quality = rebuild_job_quality_evaluation_from_assessment(
                    context,
                    extraction,
                    assessment_payload=evaluation.llm_assessment,
                    extraction_model_name=extraction_run.model_name,
                    extraction_prompt_version=extraction_run.prompt_version,
                    extractor_version=extractor_version,
                    source_evaluation_id=evaluation.evaluation_id,
                )
            except (ValidationError, JobQualityEvaluationError):
                skipped_incompatible += 1
                continue
            targets.append(
                RescoreTarget(
                    context=context,
                    extraction=extraction,
                    static_quality=static_quality,
                    extraction_id=evaluation.extraction_id,
                    job_version_id=evaluation.job_version_id,
                    extraction_model_name=extraction_run.model_name,
                    extraction_prompt_version=extraction_run.prompt_version,
                    extractor_version=extractor_version,
                )
            )

        if limit is not None:
            targets = targets[:limit]

        index_record_count = (
            await session.scalar(
                select(JobContentLexicalIndexState.record_count).where(
                    JobContentLexicalIndexState.projection_version
                    == PROJECTION_VERSION
                )
            )
            or 0
        )
        await session.rollback()
        return (
            targets,
            index_record_count,
            skipped_current,
            skipped_incompatible,
        )


def _evaluation_id(
    *,
    workspace_id: str,
    target: RescoreTarget,
    evaluator: JobQualityEvaluator,
) -> str:
    identity = "\x1f".join(
        (
            workspace_id,
            target.context.raw_posting_id,
            target.extraction_id,
            RUBRIC_VERSION,
            evaluator.model_name,
            evaluator.prompt_version,
            evaluator.evaluator_version,
            SCORE_POLICY_VERSION,
        )
    )
    return f"jdeval_{sha256(identity.encode()).hexdigest()[:32]}"


def _build_record(
    *,
    workspace_id: str,
    target: RescoreTarget,
    evaluator: JobQualityEvaluator,
    static: JobQualityEvaluationOutcome,
    result: JobComprehensiveEvaluationResult,
    evaluation_id: str,
) -> JobQualityEvaluation:
    scores = result.scores
    usage = result.usage
    return JobQualityEvaluation(
        workspace_id=workspace_id,
        evaluation_id=evaluation_id,
        raw_posting_id=target.context.raw_posting_id,
        cleaned_posting_id=target.context.cleaned_posting_id,
        extraction_id=target.extraction_id,
        job_version_id=target.job_version_id,
        status_observation_id=result.status.status_observation_id,
        corpus_snapshot_id=result.content_provenance.corpus_snapshot_id,
        rubric_version=result.rubric_version,
        schema_version=result.schema_version,
        score_scope=result.score_scope,
        score_status=result.score_status,
        score_policy_version=result.versions.score_policy_version,
        score_as_of=result.score_as_of,
        valid_until=result.valid_until,
        data_record_score=_decimal(scores.data_record_score),
        content_quality_score=_decimal(scores.content_quality_score),
        extraction_evidence_score=_decimal(
            scores.extraction_evidence_score
        ),
        temporal_score=_decimal(scores.temporal_score),
        content_independence_score=_decimal(
            scores.content_independence_score
        ),
        jd_snapshot_quality_score=_decimal(
            scores.jd_snapshot_quality_score
        ),
        jd_overall_score=_decimal(scores.jd_overall_score),
        graph_eligibility=usage.graph_eligibility,
        allow_formal_graph_publish=usage.allow_formal_graph_publish,
        model_name=evaluator.model_name,
        prompt_version=evaluator.prompt_version,
        evaluator_version=evaluator.evaluator_version,
        llm_assessment=static.llm_assessment.model_dump(mode="json"),
        evaluation_result=result.model_dump(mode="json"),
        raw_response=static.raw_response,
        input_tokens=static.input_tokens,
        output_tokens=static.output_tokens,
        latency_ms=static.latency_ms,
    )


async def _persist(
    *,
    session_factory: AsyncSessionFactory,
    workspace_id: str,
    target: RescoreTarget,
    evaluator: JobQualityEvaluator,
    corpus: QualityCorpusSnapshot,
    static: JobQualityEvaluationOutcome,
    result: JobComprehensiveEvaluationResult,
    relations: tuple[Any, ...],
    embedding: EmbeddingRecallOutcome | None,
    embedding_index: JobContentEmbeddingIndex | None,
    evaluation_id: str,
) -> bool:
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        quality_repository = JobQualityEvaluationRepository(session)
        existing = await quality_repository.find_evaluation(
            raw_posting_id=target.context.raw_posting_id,
            extraction_id=target.extraction_id,
            rubric_version=RUBRIC_VERSION,
            model_name=evaluator.model_name,
            prompt_version=evaluator.prompt_version,
            evaluator_version=evaluator.evaluator_version,
            score_policy_version=SCORE_POLICY_VERSION,
        )
        if existing is not None:
            await session.rollback()
            return False
        comprehensive_repository = JobComprehensiveQualityRepository(session)
        await comprehensive_repository.ensure_corpus_and_relations(
            workspace_id=workspace_id,
            corpus=corpus,
            relations=relations,
        )
        if embedding is not None and embedding_index is not None:
            await comprehensive_repository.upsert_embedding_projection_states(
                workspace_id=workspace_id,
                states=tuple(
                    EmbeddingProjectionResult(
                        raw_posting_id=artifact.raw_posting_id,
                        projection_hash=artifact.projection_hash,
                        projection_version=PROJECTION_VERSION,
                        embedding_model=embedding_index.model_name,
                        embedding_dimension=embedding_index.dimension,
                        qdrant_collection=embedding.collection_name,
                        qdrant_point_id=artifact.qdrant_point_id,
                        projection_status="indexed",
                        indexed_at=result.score_as_of,
                    )
                    for artifact in embedding.projections
                ),
            )
        quality_repository.add(
            _build_record(
                workspace_id=workspace_id,
                target=target,
                evaluator=evaluator,
                static=static,
                result=result,
                evaluation_id=evaluation_id,
            )
        )
        await session.commit()
        return True


async def _rescore_target(
    *,
    target: RescoreTarget,
    evaluator: JobQualityEvaluator,
    session_factory: AsyncSessionFactory,
    settings: Settings,
    workspace_id: str,
    embedding_index: JobContentEmbeddingIndex | None,
    refresh_llm: bool,
) -> RescoreOutcome:
    evaluation_id = _evaluation_id(
        workspace_id=workspace_id,
        target=target,
        evaluator=evaluator,
    )
    try:
        static = target.static_quality
        if refresh_llm:
            static = await evaluator.evaluate(
                target.context,
                target.extraction,
                extraction_model_name=target.extraction_model_name,
                extraction_prompt_version=target.extraction_prompt_version,
                extractor_version=target.extractor_version,
            )
        score_as_of = datetime.now(UTC)
        target_record = ContentCorpusRecord(
            raw_posting_id=target.context.raw_posting_id,
            source_id=target.context.source_id,
            title=target.context.title,
            company=target.context.company,
            location=target.context.location,
            published_at=target.context.published_at,
            collected_at=target.context.collected_at,
            canonical_raw_posting_id=target.context.canonical_raw_posting_id,
            cleaned_content_hash=target.context.cleaned_content_hash,
            cleaning_result=target.context.cleaning_result,
        )
        target_projection = build_content_projection(target_record)
        async with session_factory() as session:
            set_workspace_scope(session, workspace_id)
            await JobComprehensiveQualityRepository(
                session
            ).ensure_lexical_projection(
                workspace_id=workspace_id,
                record=target_record,
                projection=target_projection,
                indexed_at=score_as_of,
            )
            await session.commit()

        embedding: EmbeddingRecallOutcome | None = None
        embedding_error: str | None = None
        if embedding_index is not None:
            try:
                embedding = await embedding_index.recall(
                    workspace_id=workspace_id,
                    target=target_record,
                )
            except JobContentEmbeddingError as error:
                embedding_error = str(error)

        async with session_factory() as session:
            set_workspace_scope(session, workspace_id)
            comprehensive_repository = JobComprehensiveQualityRepository(session)
            lexical_recall = await comprehensive_repository.recall_lexical_candidates(
                target=target_record,
                projection=target_projection,
                created_before=score_as_of,
                candidate_limit=settings.job_quality_lexical_candidate_limit,
                trigram_threshold=settings.job_quality_trigram_recall_threshold,
            )
            semantic_records = await comprehensive_repository.list_corpus_records_by_ids(
                raw_posting_ids=(
                    tuple(embedding.candidates) if embedding is not None else ()
                ),
                created_before=score_as_of,
            )
            observation = status_observation_input(
                await JobStatusRepository(session).get_latest_observation(
                    target.context.raw_posting_id,
                    observed_at_lte=score_as_of,
                )
            )
            await session.rollback()

        records_by_id = {
            record.raw_posting_id: record
            for record in (*lexical_recall.candidates, *semantic_records)
        }
        records_by_id[target_record.raw_posting_id] = target_record
        corpus = build_quality_corpus_snapshot(
            workspace_id=workspace_id,
            records=tuple(records_by_id.values()),
            corpus_record_count=lexical_recall.index.record_count,
            index_revision=lexical_recall.index.index_revision,
            minimum_source_time=lexical_recall.index.minimum_source_time,
            maximum_source_time=lexical_recall.index.maximum_source_time,
            candidate_limit=settings.job_quality_lexical_candidate_limit,
            trigram_threshold=settings.job_quality_trigram_recall_threshold,
        )
        provenance = assess_content_independence(
            target_record,
            corpus.records,
            corpus_scope="workspace",
            corpus_snapshot_id=corpus.snapshot_id,
            assessed_at=score_as_of,
            lexical_threshold=settings.job_quality_lexical_threshold,
            semantic_candidates=(
                embedding.candidates if embedding is not None else None
            ),
            embedding_model=(
                embedding_index.model_name
                if embedding is not None and embedding_index is not None
                else None
            ),
            embedding_dimension=(
                embedding_index.dimension
                if embedding is not None and embedding_index is not None
                else None
            ),
            corpus_record_count=corpus.record_count,
        )
        if embedding_error is not None:
            provenance = replace(
                provenance,
                limitations=tuple(
                    dict.fromkeys(
                        [
                            *provenance.limitations,
                            "Embedding 或 Qdrant 不可用，本次已降级为 "
                            "lexical_only",
                        ]
                    )
                ),
            )
        temporal = evaluate_temporal_quality(
            published_at=target.context.published_at,
            collected_at=target.context.collected_at,
            source_type=target.context.source_type,
            latest_observation=observation,
            score_as_of=score_as_of,
        )
        result = compose_comprehensive_evaluation(
            static_result=static.result,
            temporal=temporal,
            provenance=provenance,
            score_as_of=score_as_of,
            embedding_model_version=(
                embedding_index.model_name
                if embedding is not None and embedding_index is not None
                else None
            ),
        )
        persisted = await _persist(
            session_factory=session_factory,
            workspace_id=workspace_id,
            target=target,
            evaluator=evaluator,
            corpus=corpus,
            static=static,
            result=result,
            relations=provenance.relations,
            embedding=embedding,
            embedding_index=embedding_index,
            evaluation_id=evaluation_id,
        )
        return RescoreOutcome(
            raw_posting_id=target.context.raw_posting_id,
            evaluation_id=evaluation_id if persisted else None,
            status="persisted" if persisted else "skipped_race",
            content_score=result.scores.content_quality_score,
            evidence_score=result.scores.extraction_evidence_score,
            overall_score=result.scores.jd_overall_score,
            input_tokens=static.input_tokens,
            output_tokens=static.output_tokens,
            latency_ms=static.latency_ms,
        )
    except Exception as error:
        return RescoreOutcome(
            raw_posting_id=target.context.raw_posting_id,
            evaluation_id=None,
            status="failed",
            error_type=type(error).__name__,
            error=str(error)[:500],
        )


async def run(args: argparse.Namespace) -> int:
    container = create_container()
    async with container:
        settings = await container.get(Settings)
        evaluator = await container.get(JobQualityEvaluator)
        session_factory = await container.get(AsyncSessionFactory)
        workspace_id = args.workspace_id or settings.auth_dev_workspace_id
        requested_ids = (
            set(args.raw_posting_ids) if args.raw_posting_ids else None
        )
        (
            targets,
            index_record_count,
            skipped_current,
            skipped_incompatible,
        ) = await _load_targets_and_index_count(
            session_factory=session_factory,
            evaluator=evaluator,
            workspace_id=workspace_id,
            raw_posting_ids=requested_ids,
            limit=args.limit,
        )
        plan = {
            "mode": "apply" if args.apply else "plan",
            "workspace_id": workspace_id,
            "model": evaluator.model_name,
            "prompt_version": evaluator.prompt_version,
            "evaluator_version": evaluator.evaluator_version,
            "score_policy_version": SCORE_POLICY_VERSION,
            "candidate_count": len(targets),
            "already_current_count": skipped_current,
            "incompatible_legacy_count": skipped_incompatible,
            "corpus_record_count": index_record_count,
            "concurrency": args.concurrency,
            "embedding_enabled": settings.embedding_enabled,
            "llm_mode": "refresh" if args.refresh_llm else "reuse_persisted",
        }
        print(json.dumps({"plan": plan}, ensure_ascii=False), flush=True)
        if not args.apply or not targets:
            return 0

        embedding_index = (
            await container.get(JobContentEmbeddingIndex)
            if settings.embedding_enabled
            else None
        )
        semaphore = asyncio.Semaphore(args.concurrency)

        async def execute(target: RescoreTarget) -> RescoreOutcome:
            async with semaphore:
                outcome = await _rescore_target(
                    target=target,
                    evaluator=evaluator,
                    session_factory=session_factory,
                    settings=settings,
                    workspace_id=workspace_id,
                    embedding_index=embedding_index,
                    refresh_llm=args.refresh_llm,
                )
            print(
                json.dumps(
                    {"result": asdict(outcome)},
                    ensure_ascii=False,
                    default=str,
                ),
                flush=True,
            )
            return outcome

        outcomes = await asyncio.gather(*(execute(target) for target in targets))
        persisted = [outcome for outcome in outcomes if outcome.status == "persisted"]
        failed = [outcome for outcome in outcomes if outcome.status == "failed"]
        report = {
            "requested": len(targets),
            "persisted": len(persisted),
            "failed": len(failed),
            "skipped_race": sum(
                outcome.status == "skipped_race" for outcome in outcomes
            ),
            "input_tokens": sum(outcome.input_tokens for outcome in outcomes),
            "output_tokens": sum(outcome.output_tokens for outcome in outcomes),
            "latency_ms_sum": sum(outcome.latency_ms for outcome in outcomes),
            "content_score_mean": (
                round(
                    mean(
                        outcome.content_score
                        for outcome in persisted
                        if outcome.content_score is not None
                    ),
                    2,
                )
                if persisted
                else None
            ),
            "evidence_score_mean": (
                round(
                    mean(
                        outcome.evidence_score
                        for outcome in persisted
                        if outcome.evidence_score is not None
                    ),
                    2,
                )
                if persisted
                else None
            ),
            "failure_types": sorted(
                {
                    outcome.error_type
                    for outcome in failed
                    if outcome.error_type is not None
                }
            ),
        }
        print(json.dumps({"summary": report}, ensure_ascii=False), flush=True)
        return 1 if failed else 0


def _decimal(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())

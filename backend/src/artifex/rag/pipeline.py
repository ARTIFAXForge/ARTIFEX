"""A provider-free executable pipeline used by tests and local demonstrations."""

from __future__ import annotations
from dataclasses import dataclass
from uuid import uuid4

from artifex.rag.contracts import *  # noqa: F403

# ruff: noqa: F405
from artifex.rag.dynamicknowledge.pipeline import (
    FixtureExtractor,
    resolve_claims,
    validate_candidate,
    InMemoryVersionedStore,
)
from artifex.rag.evidence import (
    cluster_documents,
    evidence_span,
    independent_source_clusters,
)
from artifex.rag.graphrag.projection import project_candidate
from artifex.rag.websearch.core import SearchOrchestrator, SearchSettings
from artifex.rag.websearch.fetching import FixtureFetcher
from artifex.rag.errors import FetchError


@dataclass(frozen=True, slots=True)
class PipelineResult:
    metrics: SearchMetrics
    hits: tuple[SearchHit, ...]
    documents: tuple[FetchedDocument, ...]
    evidence: tuple[EvidenceSpan, ...]
    candidates: tuple[KnowledgeCandidate, ...]
    versions: tuple[KnowledgeVersion, ...]
    projections: tuple[GraphProjection, ...]


async def run_fixture_pipeline(
    *,
    task: str,
    provider,
    fetcher: FixtureFetcher,
    extractor: FixtureExtractor,
    expansions: tuple[str, ...] = (),
) -> PipelineResult:
    metrics = SearchMetrics(f"task_{uuid4().hex}")
    hits = await SearchOrchestrator(
        provider, settings=SearchSettings(max_total_results=100)
    ).search(task, expansions=expansions, metrics=metrics)
    documents: list[FetchedDocument] = []
    for hit in hits:
        try:
            documents.append(await fetcher.fetch(hit))
            metrics.fetch_success += 1
        except FetchError as exc:
            metrics.fetch_failed += 1
            metrics.errors.append(str(exc))
    duplicates = cluster_documents(documents)
    source_clusters = independent_source_clusters(documents, duplicates)
    evidence: list[EvidenceSpan] = []
    claims: list[ClaimCandidate] = []
    for document in documents:
        text = document.clean_content[: min(len(document.clean_content), 1_000)]
        if text:
            span = evidence_span(document, text)
            evidence.append(span)
            claims.extend(await extractor.extract(document, (span,)))
    resolved = resolve_claims(tuple(claims), {"MCP": "Model Context Protocol"})
    # Merge the same claim from independent documents so corroboration is real.
    grouped: dict[tuple[str, str, str], KnowledgeCandidate] = {}
    for candidate in resolved:
        key = (candidate.subject, candidate.predicate, candidate.object)
        old = grouped.get(key)
        grouped[key] = (
            candidate
            if old is None
            else old.__class__(
                **{
                    **{
                        f.name: getattr(old, f.name)
                        for f in __import__("dataclasses").fields(old)
                    },
                    "evidence_ids": tuple(
                        dict.fromkeys(old.evidence_ids + candidate.evidence_ids)
                    ),
                    "evidence_count": old.evidence_count + candidate.evidence_count,
                }
            )
        )
    validated = tuple(
        validate_candidate(
            c,
            tuple(evidence),
            source_clusters,
            minimum_evidence_count=2,
            minimum_independent_source_clusters=2,
        ).candidate
        for c in grouped.values()
    )
    store = InMemoryVersionedStore()
    versions = tuple(
        store.save(c)
        for c in validated
        if c.status in (KnowledgeStatus.ACCEPTED, KnowledgeStatus.VALIDATED)
    )
    projections = tuple(
        p
        for c in validated
        if c.status in (KnowledgeStatus.ACCEPTED, KnowledgeStatus.VALIDATED)
        for p in project_candidate(c)
    )
    metrics.evidence_count = len(evidence)
    metrics.candidate_count = len(resolved)
    metrics.validated_count = sum(
        c.status is KnowledgeStatus.VALIDATED for c in validated
    )
    metrics.accepted_count = sum(
        c.status is KnowledgeStatus.ACCEPTED for c in validated
    )
    metrics.review_required_count = sum(
        c.status is KnowledgeStatus.REVIEW_REQUIRED for c in validated
    )
    metrics.independent_source_clusters = len(set(source_clusters.values()))
    return PipelineResult(
        metrics,
        hits,
        tuple(documents),
        tuple(evidence),
        validated,
        versions,
        projections,
    )

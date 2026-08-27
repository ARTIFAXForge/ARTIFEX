"""Deterministic SearchHit relevance and fetchability ranking."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

from artifex.rag.contracts import SearchHit
from artifex.llm import EmbeddingProvider
from artifex.rag.evidence import source_type_for


SOURCE_PRIORITY = {
    "company_career": 4,
    "recruitment_platform": 3,
    "professional_content": 2,
    "general_content": 1,
}


@dataclass(frozen=True, slots=True)
class FetchabilityStats:
    success_count: int = 0
    failure_count: int = 0
    failure_types: tuple[str, ...] = ()

    @property
    def score(self) -> float:
        total = self.success_count + self.failure_count
        if not total:
            return 0.5
        return max(0.0, min(1.0, self.success_count / total))


def _tokens(value: str) -> set[str]:
    return {token for token in value.casefold().replace("-", " ").split() if len(token) > 1}


def recruitment_source_type(hit: SearchHit) -> str:
    """Classify a hiring result for fetch-budget selection only."""
    declared = str(hit.metadata.get("recruitment_source_type", "")).casefold()
    if declared in SOURCE_PRIORITY:
        return declared
    host = (urlsplit(hit.url).hostname or "").casefold().removeprefix("www.")
    if host.endswith(("csdn.net", "toutiao.com", "sohu.com", "baijiahao.baidu.com")):
        return "general_content"
    if host.endswith("maimai.cn"):
        return "professional_content"
    if host.endswith(("ncss.cn", "nowcoder.com", "zhipin.com", "liepin.com", "lagou.com")):
        return "recruitment_platform"
    if host.startswith(("jobs.", "careers.", "career.")) or any(
        marker in host for marker in ("recruit.", ".jobs", ".careers")
    ):
        return "company_career"
    typ, _, _ = source_type_for(hit.url, hit.metadata)
    return "recruitment_platform" if typ.value == "recruitment" else "general_content"


def annotate_recruitment_source_type(hit: SearchHit) -> SearchHit:
    return replace(
        hit,
        metadata={**hit.metadata, "recruitment_source_type": recruitment_source_type(hit)},
    )


def select_fetch_hits(
    hits: tuple[SearchHit, ...], *, top_k: int, recruitment_task: bool = False
) -> tuple[SearchHit, ...]:
    annotated = tuple(annotate_recruitment_source_type(hit) for hit in hits)
    if not recruitment_task:
        return annotated[:top_k]
    ranked = sorted(
        annotated,
        key=lambda hit: (
            -SOURCE_PRIORITY[hit.metadata["recruitment_source_type"]],
            -float(hit.metadata.get("local_relevance_score", 0.0)),
            hit.rank,
        ),
    )
    primary = [hit for hit in ranked if SOURCE_PRIORITY[hit.metadata["recruitment_source_type"]] >= 3]
    secondary = [hit for hit in ranked if SOURCE_PRIORITY[hit.metadata["recruitment_source_type"]] < 3]
    return tuple((primary + secondary)[:top_k])


def score_search_hit(
    hit: SearchHit,
    *,
    target_role: str,
    objective: str,
    preferred_source_types: tuple[str, ...] = (),
    fetch_stats: dict[str, FetchabilityStats] | None = None,
    now: datetime | None = None,
) -> dict[str, float]:
    role_tokens = _tokens(target_role)
    text_tokens = _tokens(f"{hit.title} {hit.snippet}")
    objective_tokens = _tokens(objective)
    role_match = len(role_tokens & text_tokens) / max(1, len(role_tokens))
    intent_match = len(objective_tokens & text_tokens) / max(1, len(objective_tokens))
    source_type, source_score, _ = source_type_for(hit.url, hit.metadata)
    preferred = {value.casefold() for value in preferred_source_types}
    if preferred and source_type.value.casefold() in preferred:
        source_score = min(1.0, source_score + 0.15)
    published = hit.published_at
    if published is None:
        freshness_score = 0.4
    else:
        age_days = max(0, ((now or datetime.now(UTC)) - published).days)
        freshness_score = max(0.0, 1.0 - min(age_days, 365) / 365)
    domain = (urlsplit(hit.url).hostname or "").casefold()
    fetchability_score = (fetch_stats or {}).get(domain, FetchabilityStats()).score
    final = (
        0.35 * role_match
        + 0.2 * intent_match
        + 0.2 * source_score
        + 0.1 * freshness_score
        + 0.15 * fetchability_score
    )
    return {
        "role_match": role_match,
        "intent_match": intent_match,
        "source_score": source_score,
        "freshness_score": freshness_score,
        "fetchability_score": fetchability_score,
        "final_relevance_score": final,
    }


def rank_search_hits(
    hits: tuple[SearchHit, ...],
    *,
    target_role: str,
    objective: str,
    preferred_source_types: tuple[str, ...] = (),
    fetch_stats: dict[str, FetchabilityStats] | None = None,
) -> tuple[SearchHit, ...]:
    ranked: list[SearchHit] = []
    for hit in hits:
        scores = score_search_hit(
            hit,
            target_role=target_role,
            objective=objective,
            preferred_source_types=preferred_source_types,
            fetch_stats=fetch_stats,
        )
        ranked.append(replace(hit, metadata={**hit.metadata, "relevance": scores}))
    return tuple(
        sorted(
            ranked,
            key=lambda item: (
                -float(item.metadata["relevance"]["final_relevance_score"]),
                item.rank,
            ),
        )
    )


async def rerank_search_hits(
    hits: tuple[SearchHit, ...],
    *,
    task_text: str,
    embedding_provider: EmbeddingProvider,
) -> tuple[SearchHit, ...]:
    """Rank SearchHit values by local embedding cosine similarity only."""
    if not hits:
        return ()
    texts = [task_text, *[f"{hit.title}\n{hit.snippet}" for hit in hits]]
    vectors = await embedding_provider.embed(texts)
    if len(vectors) != len(texts):
        raise ValueError("embedding provider returned an invalid rerank batch")
    task_vector = vectors[0]
    ranked = [
        replace(
            annotate_recruitment_source_type(hit),
            metadata={
                **hit.metadata,
                "local_relevance_score": sum(a * b for a, b in zip(task_vector, vector, strict=True)),
            },
        )
        for hit, vector in zip(hits, vectors[1:], strict=True)
    ]
    return tuple(sorted(ranked, key=lambda hit: (-float(hit.metadata["local_relevance_score"]), hit.rank)))


__all__ = [
    "FetchabilityStats",
    "SOURCE_PRIORITY",
    "annotate_recruitment_source_type",
    "rank_search_hits",
    "recruitment_source_type",
    "rerank_search_hits",
    "score_search_hit",
    "select_fetch_hits",
]

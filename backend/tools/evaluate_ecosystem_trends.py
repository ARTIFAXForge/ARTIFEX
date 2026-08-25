#!/usr/bin/env python3
"""Run a read-only live ecosystem scan and role-impact evaluation.

The report contains bounded source metadata and evidence IDs, not full external
page bodies.  Raw text remains available in the in-memory evidence objects and
is persisted by the production repository path.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
from time import perf_counter

from artifex.core.settings import Settings
from artifex.evolution.ecosystem_engine import (
    assess_role_impacts,
    build_trend_signals,
)
from artifex.evolution.ecosystem_sources import (
    EXPERIMENTAL_SOURCE_ADAPTERS,
    WebSearchEcosystemFetcher,
    collect_ecosystem_sources,
    resolve_source_adapters,
)
from artifex.websearch import build_web_search_service


DEFAULT_ROLES = (
    "Backend Engineer",
    "Frontend Engineer",
    "DevOps Engineer",
    "MLOps Engineer",
    "AI Engineer",
    "Data Engineer",
    "Data Analyst",
    "Cybersecurity Engineer",
    "Embedded Engineer",
    "Cloud Architect",
)


async def _evaluate(
    *,
    max_items: int,
    roles: tuple[str, ...],
    include_experimental: bool = False,
) -> dict[str, object]:
    now = datetime.now(UTC)
    started = perf_counter()
    settings = Settings()
    async with build_web_search_service(settings) as web_search:
        configured_adapters = resolve_source_adapters(
            settings.ecosystem_trend_scan_sources,
            homebrew_api_base_url=settings.ecosystem_trend_homebrew_api_base_url,
            homebrew_fallback_api_base_urls=(
                settings.ecosystem_trend_homebrew_fallback_api_base_urls.split(",")
            ),
        )
        configured_types = {item.source_type for item in configured_adapters}
        adapters = (
            (
                *configured_adapters,
                *(
                    item
                    for item in EXPERIMENTAL_SOURCE_ADAPTERS
                    if item.source_type not in configured_types
                ),
            )
            if include_experimental
            else configured_adapters
        )
        results = await collect_ecosystem_sources(
            WebSearchEcosystemFetcher(web_search),
            now=now,
            adapters=adapters,
            max_items_per_request=max_items,
        )
    collection_ms = (perf_counter() - started) * 1000
    evidence = tuple(value for result in results for value in result.evidence)
    signal_started = perf_counter()
    signals = build_trend_signals(evidence, now=now)
    signal_ms = (perf_counter() - signal_started) * 1000
    matched_ids = {
        evidence_id for signal in signals for evidence_id in signal.evidence_ids
    }
    evidence_by_source = {
        result.source_type: tuple(result.evidence) for result in results
    }
    source_value_proxies = []
    for result in results:
        source_evidence = evidence_by_source[result.source_type]
        matched_count = sum(item.evidence_id in matched_ids for item in source_evidence)
        source_value_proxies.append(
            {
                "source_type": result.source_type,
                "status": result.status,
                "source_roles": sorted({item.source_role for item in source_evidence}),
                "raw_evidence_count": len(source_evidence),
                "matched_evidence_count": matched_count,
                "topic_match_yield": round(matched_count / len(source_evidence), 6)
                if source_evidence
                else 0.0,
                "matched_topic_count": sum(
                    result.source_type in signal.source_types for signal in signals
                ),
                "unique_entity_count": len(
                    {
                        item.canonical_entity
                        for item in source_evidence
                        if item.canonical_entity
                    }
                ),
                "request_count": result.request_count,
                "evidence_per_request": round(
                    len(source_evidence) / result.request_count, 3
                )
                if result.request_count
                else 0.0,
                "duration_ms": round(result.duration_ms, 3),
                "notice": result.notice,
                "interpretation": (
                    "match_yield_is_a_discovery_proxy_not_precision_ground_truth"
                ),
            }
        )
    role_impacts = {
        role: [item.to_dict() for item in assess_role_impacts(signals, role_name=role)]
        for role in roles
    }
    return {
        "evaluation_scope": "read_only_live_public_ecosystem_scan",
        "experimental_sources_included": include_experimental,
        "collected_at": now.isoformat(),
        "source_results": [item.to_dict() for item in results],
        "source_value_proxies": source_value_proxies,
        "performance": {
            "web_request_count": sum(item.request_count for item in results),
            "cache_hit_count": sum(item.cache_hit_count for item in results),
            "collection_ms": round(collection_ms, 3),
            "trend_processing_ms": round(signal_ms, 3),
            "llm_request_count": 0,
            "llm_tokens": 0,
        },
        "evidence_count": len(evidence),
        "matched_evidence_count": len(matched_ids),
        "topic_count": len(signals),
        "topics": [item.to_dict() for item in signals],
        "role_impacts": role_impacts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-items", type=int, default=20)
    parser.add_argument("--role", action="append", default=[])
    parser.add_argument("--include-experimental", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.max_items <= 100:
        parser.error("--max-items must be between 1 and 100")
    roles = tuple(args.role) if args.role else DEFAULT_ROLES
    report = asyncio.run(
        _evaluate(
            max_items=args.max_items,
            roles=roles,
            include_experimental=args.include_experimental,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

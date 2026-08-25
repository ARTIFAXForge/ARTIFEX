#!/usr/bin/env python3
"""Run and persist one bounded global developer-ecosystem scan."""

from __future__ import annotations

import argparse
import asyncio
import json

from artifex.core.settings import Settings
from artifex.evolution.ecosystem_scan import run_ecosystem_scan
from artifex.evolution.ecosystem_sources import (
    WebSearchEcosystemFetcher,
    resolve_source_adapters,
)
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.websearch import build_web_search_service


async def _run(
    *,
    max_items: int | None,
    source_concurrency: int | None,
    sources: str | None,
) -> dict[str, object]:
    settings = Settings()
    resolved_max_items = (
        max_items or settings.ecosystem_trend_scan_max_items_per_request
    )
    resolved_concurrency = (
        source_concurrency or settings.ecosystem_trend_scan_source_concurrency
    )
    adapters = resolve_source_adapters(
        sources or settings.ecosystem_trend_scan_sources,
        homebrew_api_base_url=settings.ecosystem_trend_homebrew_api_base_url,
        homebrew_fallback_api_base_urls=(
            settings.ecosystem_trend_homebrew_fallback_api_base_urls.split(",")
        ),
    )
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine)
    try:
        async with build_web_search_service(settings) as web_search:
            report = await run_ecosystem_scan(
                fetcher=WebSearchEcosystemFetcher(web_search),
                session_factory=session_factory,
                adapters=adapters,
                max_items_per_request=resolved_max_items,
                source_concurrency=resolved_concurrency,
            )
    finally:
        await engine.dispose()
    return {
        "scan_run_id": report.scan_run_id,
        "status": report.status,
        "evidence_count": report.evidence_count,
        "matched_evidence_count": report.matched_evidence_count,
        "topic_count": report.topic_count,
        "fetch_request_count": report.fetch_request_count,
        "web_request_count": report.web_request_count,
        "cache_hit_count": report.cache_hit_count,
        "duration_ms": report.duration_ms,
        "stage_timings_ms": report.stage_timings_ms,
        "llm_request_count": 0,
        "llm_tokens": 0,
        "requested_sources": [item.source_type for item in adapters],
        "source_results": [item.to_dict() for item in report.source_results],
        "topics": [
            {
                "topic_id": item.topic_id,
                "lifecycle_state": item.lifecycle_state,
                "confidence": round(item.confidence, 6),
                "evidence_count": len(item.evidence_ids),
            }
            for item in report.signals
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-items", type=int)
    parser.add_argument("--source-concurrency", type=int)
    parser.add_argument(
        "--sources",
        help=(
            "comma-separated source override; defaults to "
            "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES"
        ),
    )
    args = parser.parse_args()
    if args.max_items is not None and not 1 <= args.max_items <= 100:
        parser.error("--max-items must be between 1 and 100")
    if args.source_concurrency is not None and not 1 <= args.source_concurrency <= 12:
        parser.error("--source-concurrency must be between 1 and 12")
    result = asyncio.run(
        _run(
            max_items=args.max_items,
            source_concurrency=args.source_concurrency,
            sources=args.sources,
        )
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

"""AI-assisted, source-bounded job discovery and locator services."""

from artifex.ingestion.source_discovery.identity import (
    SourceJobIdentity,
    build_source_job_identity,
    normalize_candidate_url,
    validate_allowed_url,
)
from artifex.ingestion.source_discovery.parser import (
    CrawlExecutor,
    DiscoveryPage,
    DiscoveredJobItem,
    PageState,
)
from artifex.ingestion.source_discovery.profiles import (
    CrawlProfileSpec,
    EndpointProfile,
)

__all__ = [
    "CrawlExecutor",
    "CrawlProfileSpec",
    "DiscoveryPage",
    "DiscoveredJobItem",
    "EndpointProfile",
    "PageState",
    "SourceJobIdentity",
    "build_source_job_identity",
    "normalize_candidate_url",
    "validate_allowed_url",
]

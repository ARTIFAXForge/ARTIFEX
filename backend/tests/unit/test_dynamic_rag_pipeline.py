
import pytest

from artifex.rag.contracts import SearchHit, KnowledgeStatus
from artifex.rag.dynamicknowledge.pipeline import (
    FixtureExtractor,
    InMemoryVersionedStore,
    resolve_claims,
)
from artifex.rag.evidence import cluster_documents, content_hash, evidence_span
from artifex.rag.pipeline import run_fixture_pipeline
from artifex.rag.websearch.core import (
    FakeSearchProvider,
    PlaceholderSearchProvider,
    SearchOrchestrator,
    SearchRequest,
    SearchSettings,
    normalize_url,
)
from artifex.rag.websearch.fetching import FixtureFetcher, clean_content
from artifex.rag.errors import SearchConfigurationError, KnowledgeStoreError


def hit(
    url: str, query: str = "AI Agent Engineer", metadata: dict | None = None
) -> SearchHit:
    return SearchHit(url, query, url, url, url, rank=1, metadata=metadata or {})


def test_url_normalization_and_cleaning():
    assert (
        normalize_url("https://www.example.com/a/?utm_source=x&b=2#s")
        == "https://example.com/a?b=2"
    )
    cleaned = clean_content(
        "<nav>noise</nav><main>Hello <b>world</b></main><script>x</script>"
    )
    assert cleaned == "Hello world"
    assert content_hash("hello") == content_hash("hello")


def test_provider_missing_config_is_explicit_and_cache_hits():
    import asyncio

    with pytest.raises(SearchConfigurationError):
        asyncio.run(PlaceholderSearchProvider().search(SearchRequest("x")))
    provider = FakeSearchProvider({"x": [hit("https://example.com/a", "x")]})
    orchestrator = SearchOrchestrator(provider, settings=SearchSettings(cache_ttl=60))
    assert len(asyncio.run(orchestrator.search("x"))) == 1
    assert len(asyncio.run(orchestrator.search("x"))) == 1
    assert len(provider.calls) == 1


def test_near_duplicate_and_evidence_offsets():
    # Keep this case independent of HTTP and use the fixture fetcher contract.
    import asyncio

    one = asyncio.run(
        FixtureFetcher(
            {"https://a.example/a": "Python FastAPI PostgreSQL are required skills."}
        ).fetch(hit("https://a.example/a"))
    )
    two = asyncio.run(
        FixtureFetcher(
            {
                "https://b.example/b": "Python FastAPI PostgreSQL are required skills with ownership."
            }
        ).fetch(hit("https://b.example/b"))
    )
    info = cluster_documents([one, two], threshold=0.5)
    assert info[two.document_id].is_near_duplicate
    span = evidence_span(one, "Python FastAPI PostgreSQL")
    assert one.clean_content[span.start_offset : span.end_offset] == span.text


def test_fake_pipeline_accepts_multi_source_and_keeps_isolated_claim_review():
    import asyncio

    urls = [
        "https://company-a.example/a",
        "https://company-b.example/b",
        "https://community.example/c",
    ]
    contents = {
        u: "AI Agent Engineer requires Model Context Protocol and LangGraph."
        for u in urls
    }
    provider = FakeSearchProvider(
        {
            "AI Agent Engineer": [
                hit(urls[0], metadata={"source_type": "company"}),
                hit(urls[1], metadata={"source_type": "company"}),
                hit(urls[2], metadata={"source_type": "community"}),
            ]
        }
    )
    extractor = FixtureExtractor(
        {
            u: [
                ("AI Agent Engineer", "REQUIRES", "Model Context Protocol"),
                ("AI Agent Engineer", "REQUIRES", "LangGraph"),
            ]
            for u in urls
        }
    )
    result = asyncio.run(
        run_fixture_pipeline(
            task="AI Agent Engineer",
            provider=provider,
            fetcher=FixtureFetcher(contents),
            extractor=extractor,
        )
    )
    statuses = {(c.object, c.status) for c in result.candidates}
    assert ("model context protocol", KnowledgeStatus.ACCEPTED) in statuses
    assert result.projections and result.versions
    assert result.metrics.evidence_count == 3


def test_alias_resolution_and_version_store_gate():
    candidate = resolve_claims(
        (
            __import__(
                "artifex.rag.contracts", fromlist=["ClaimCandidate"]
            ).ClaimCandidate("c", "AI Agent Engineer", "REQUIRES", "MCP", ("e",), 0.9),
        )
    )[0]
    assert candidate.object == "model context protocol"
    store = InMemoryVersionedStore()
    with pytest.raises(KnowledgeStoreError):
        store.save(candidate)

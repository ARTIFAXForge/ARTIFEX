"""Contract tests for the bounded public ecosystem source adapters."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json

import pytest

from artifex.evolution.ecosystem_sources import (
    CnblogsCommunitySource,
    CsdnCommunitySource,
    DEFAULT_HOMEBREW_API_BASE_URL,
    DEFAULT_SOURCE_ADAPTERS,
    GiteeTrendingSource,
    HackerNewsSource,
    HomebrewAnalyticsSource,
    INTERNATIONAL_SOURCE_ADAPTERS,
    JuejinTrendingSource,
    RedditSource,
    SourceHttpResponse,
    V2exCommunitySource,
    collect_ecosystem_sources,
    resolve_source_adapters,
)


NOW = datetime(2026, 8, 25, tzinfo=UTC)


def test_configured_source_resolver_normalizes_deduplicates_and_rejects_unknown() -> (
    None
):
    adapters = resolve_source_adapters(" NPM, github,npm ")

    assert [item.source_type for item in adapters] == ["npm", "github"]
    with pytest.raises(ValueError, match="unsupported ecosystem trend sources"):
        resolve_source_adapters("github,unknown")
    with pytest.raises(ValueError, match="must not be empty"):
        resolve_source_adapters(" , ")


def test_homebrew_mirror_is_configurable_without_changing_other_adapters() -> None:
    adapters = resolve_source_adapters(
        "juejin,homebrew,cnblogs",
        homebrew_api_base_url="https://mirror.example.cn/homebrew/api/",
        homebrew_fallback_api_base_urls=(
            "https://backup.example.cn/homebrew/api/",
            "https://backup.example.cn/homebrew/api",
        ),
    )

    assert [item.source_type for item in adapters] == ["juejin", "homebrew", "cnblogs"]
    assert isinstance(adapters[1], HomebrewAnalyticsSource)
    assert adapters[1].api_base_url == "https://mirror.example.cn/homebrew/api"
    assert adapters[1].fallback_api_base_urls == (
        "https://backup.example.cn/homebrew/api",
    )


class FakeFetcher:
    def __init__(self, *, gitee_captcha: bool = False, reddit_html: bool = False):
        self.gitee_captcha = gitee_captcha
        self.reddit_html = reddit_html
        self.calls: list[tuple[str, str]] = []

    async def get(self, url, *, source_type, cache_ttl_seconds):
        self.calls.append((source_type, url))
        del cache_ttl_seconds
        body = self._body(url)
        return SourceHttpResponse(
            url=url,
            status_code=200,
            content_type="application/json"
            if body.startswith(("{", "["))
            else "text/html",
            body=body.encode(),
            fetched_at=NOW,
            from_cache="monthly" in url,
        )

    def _body(self, url: str) -> str:
        if "api.juejin.cn/content_api/v1/content/article_rank" in url:
            category_id = url.split("category_id=", 1)[1].split("&", 1)[0]
            return json.dumps(
                {
                    "err_no": 0,
                    "err_msg": "success",
                    "data": [
                        {
                            "content": {
                                "content_id": category_id,
                                "title": "Claude Code Agent 编排实战",
                                "brief": "生产环境的 AI coding agent 工程实践",
                                "ctime": int(NOW.timestamp()),
                            },
                            "content_counter": {
                                "view": 2300,
                                "like": 50,
                                "collect": 30,
                                "comment_count": 8,
                                "hot_rank": 1600,
                            },
                        }
                    ],
                },
                ensure_ascii=False,
            )
        if "blog.csdn.net/nav/" in url:
            article_id = "301" if url.endswith("/ai") else "302"
            return (
                '<a href="https://blog.csdn.net/blogdevteam/article/details/1">'
                "版权声明</a>"
                '<div class="artivle-item-left">'
                f'<a class="article-title" href="https://blog.csdn.net/example/'
                f'article/details/{article_id}">MCP Agent 工具编排</a>'
                f'<a class="article-desc" href="https://blog.csdn.net/example/'
                f'article/details/{article_id}">生产系统中的 MCP 工具权限隔离</a>'
                "</div>"
            )
        if "feed.cnblogs.com/blog/sitehome/rss" in url:
            return """
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>https://www.cnblogs.com/example/p/123</id>
                <title>Claude Code 工程实践</title>
                <summary>AI coding agent 的真实研发工作流</summary>
                <published>2026-08-24T12:00:00Z</published>
                <link href="https://www.cnblogs.com/example/p/123" />
              </entry>
            </feed>
            """
        if "www.v2ex.com/api/topics/show.json" in url:
            node = url.rsplit("node_name=", 1)[1]
            item_id = {
                "programmer": 401,
                "openai": 402,
                "python": 403,
                "cloud": 404,
            }[node]
            return json.dumps(
                [
                    {
                        "id": item_id,
                        "title": "MCP Agent 如何控制工具调用权限",
                        "url": f"https://www.v2ex.com/t/{item_id}",
                        "content": "讨论 AI Agent 的工具隔离和 Prompt 注入防护",
                        "created": int(NOW.timestamp()),
                        "replies": 12,
                        "node": {"name": node},
                    }
                ],
                ensure_ascii=False,
            )
        if "/analytics/install/30d.json" in url:
            return json.dumps(
                {
                    "category": "formula_install",
                    "total_items": 2,
                    "total_count": 10_000,
                    "items": [
                        {
                            "number": 1,
                            "formula": "ollama",
                            "count": "1,250",
                            "percent": "12.50",
                        },
                        {
                            "number": 2,
                            "formula": "opentelemetry-collector",
                            "count": "550",
                            "percent": "5.50",
                        },
                    ],
                }
            )
        if "github.com/trending" in url:
            return """
            <article class="Box-row">
              <h2><a href="/vllm-project/vllm">vllm-project / vllm</a></h2>
              <p>High-throughput LLM inference server</p>
              <span itemprop="programmingLanguage">Python</span>
              <a href="/vllm-project/vllm/stargazers">50,000</a>
              <a href="/vllm-project/vllm/forks">8,000</a>
              <span>2,000 stars this week</span>
            </article>
            """
        if "huggingface.co/api/" in url:
            return json.dumps(
                [
                    {
                        "id": "org/inference-model",
                        "description": "LLM inference model using vLLM",
                        "tags": ["vllm", "text-generation"],
                        "trendingScore": 900,
                        "downloads": 100000,
                        "likes": 1000,
                        "createdAt": "2026-08-01T00:00:00Z",
                    }
                ]
            )
        if url.endswith("showstories.json") or url.endswith("topstories.json"):
            return "[101]"
        if "hacker-news.firebaseio.com/v0/item/101" in url:
            return json.dumps(
                {
                    "id": 101,
                    "type": "story",
                    "title": "Deploying vLLM inference in production",
                    "url": "https://github.com/vllm-project/vllm",
                    "score": 300,
                    "descendants": 80,
                    "time": int(NOW.timestamp()),
                }
            )
        if "api.stackexchange.com" in url:
            return json.dumps(
                {
                    "items": [
                        {
                            "question_id": 201,
                            "title": "How to operate TensorRT-LLM inference?",
                            "link": "https://stackoverflow.com/questions/201/x",
                            "tags": ["tensorrt-llm", "inference"],
                            "score": 30,
                            "view_count": 5000,
                            "answer_count": 4,
                            "creation_date": int(NOW.timestamp()),
                        }
                    ]
                }
            )
        if "dev.to/api/articles" in url:
            return json.dumps(
                [
                    {
                        "id": 301,
                        "title": "SGLang production inference deployment",
                        "description": "An engineering migration report",
                        "url": "https://dev.to/example/sglang",
                        "tag_list": ["sglang", "llm"],
                        "published_timestamp": "2026-08-10T00:00:00Z",
                        "public_reactions_count": 120,
                        "comments_count": 20,
                        "language": "en",
                    }
                ]
            )
        if "gitlab.com/api/v4/projects" in url:
            return json.dumps(
                [
                    {
                        "id": 401,
                        "path_with_namespace": "example/otel-platform",
                        "web_url": "https://gitlab.com/example/otel-platform",
                        "description": "OpenTelemetry observability platform",
                        "topics": ["opentelemetry", "observability"],
                        "created_at": "2026-01-01T00:00:00Z",
                        "star_count": 2000,
                        "forks_count": 300,
                    }
                ]
            )
        if "lobste.rs/" in url:
            return json.dumps(
                [
                    {
                        "short_id": "otel1",
                        "created_at": "2026-08-20T00:00:00Z",
                        "title": "OpenTelemetry in production",
                        "url": "https://example.com/otel",
                        "score": 90,
                        "comment_count": 20,
                        "description_plain": "Distributed tracing lessons",
                        "tags": ["observability"],
                    }
                ]
            )
        if "registry.npmjs.org/-/v1/search" in url:
            return json.dumps(
                {
                    "objects": [
                        {
                            "downloads": {"weekly": 100000, "monthly": 400000},
                            "searchScore": 10,
                            "package": {
                                "name": "otel-package",
                                "description": "OpenTelemetry instrumentation",
                                "keywords": ["opentelemetry", "observability"],
                                "date": "2026-08-01T00:00:00Z",
                                "links": {
                                    "npm": "https://www.npmjs.com/package/otel-package"
                                },
                            },
                            "score": {"detail": {"quality": 0.9}},
                        }
                    ]
                }
            )
        if "crates.io/api/v1/crates" in url:
            return json.dumps(
                {
                    "crates": [
                        {
                            "id": "tokio",
                            "name": "tokio",
                            "description": "Rust async runtime",
                            "updated_at": "2026-08-01T00:00:00Z",
                            "downloads": 1000000,
                            "recent_downloads": 200000,
                            "num_versions": 100,
                        }
                    ]
                }
            )
        if "gitee.com/explore" in url:
            if self.gitee_captcha:
                return "<script>window.BIOC_OPTIONS={}</script>安全验证码"
            return '<div><a href="/example/ai-infra">AI inference infra</a></div>'
        if "reddit.com" in url:
            if self.reddit_html:
                return "<html>blocked</html>"
            return json.dumps(
                {
                    "data": {
                        "children": [
                            {
                                "data": {
                                    "id": "r1",
                                    "title": "vLLM production inference",
                                    "url": "https://github.com/vllm-project/vllm",
                                    "selftext": "engineering report",
                                    "created_utc": NOW.timestamp(),
                                    "score": 100,
                                    "num_comments": 30,
                                    "upvote_ratio": 0.95,
                                }
                            }
                        ]
                    }
                }
            )
        raise AssertionError(f"unexpected URL: {url}")


def test_default_sources_prioritize_chinese_communities_and_homebrew() -> None:
    fetcher = FakeFetcher()

    results = asyncio.run(
        collect_ecosystem_sources(
            fetcher,
            now=NOW,
            adapters=DEFAULT_SOURCE_ADAPTERS,
            max_items_per_request=1,
            source_concurrency=5,
        )
    )

    assert len(results) == 5
    assert {item.source_type for item in results} == {
        "juejin",
        "csdn",
        "cnblogs",
        "v2ex",
        "homebrew",
    }
    assert all(item.status == "succeeded" for item in results)
    assert all(item.evidence for item in results)
    evidence = [value for result in results for value in result.evidence]
    assert all(value.raw_text and value.evidence_id for value in evidence)
    assert all(value.url.startswith("https://") for value in evidence)
    assert sum(item.request_count for item in results) == len(fetcher.calls)
    assert any(
        url.startswith(DEFAULT_HOMEBREW_API_BASE_URL)
        for source_type, url in fetcher.calls
        if source_type == "homebrew"
    )


def test_international_sources_remain_available_with_bounded_outputs() -> None:
    fetcher = FakeFetcher()

    results = asyncio.run(
        collect_ecosystem_sources(
            fetcher,
            now=NOW,
            adapters=INTERNATIONAL_SOURCE_ADAPTERS,
            max_items_per_request=1,
            source_concurrency=9,
        )
    )

    assert len(results) == 9
    assert {item.source_type for item in results} == {
        "github",
        "huggingface",
        "hackernews",
        "stackoverflow",
        "devto",
        "gitlab",
        "lobsters",
        "npm",
        "crates",
    }
    assert all(item.status == "succeeded" for item in results)
    assert all(item.evidence for item in results)
    evidence = [value for result in results for value in result.evidence]
    assert all(value.raw_text and value.evidence_id for value in evidence)
    assert all(value.url.startswith("https://") for value in evidence)
    assert sum(item.request_count for item in results) == len(fetcher.calls)


def test_juejin_returns_real_category_metrics() -> None:
    result = asyncio.run(
        JuejinTrendingSource().collect(FakeFetcher(), now=NOW, max_items=1)
    )

    assert result.status == "succeeded"
    assert result.request_count == 3
    assert len(result.evidence) == 3
    assert {item.tags for item in result.evidence} == {
        ("ai",),
        ("backend",),
        ("frontend",),
    }
    assert all(item.metrics["views"] == 2300 for item in result.evidence)


def test_juejin_rejected_response_is_not_parsed_as_evidence() -> None:
    class RejectedFetcher(FakeFetcher):
        def _body(self, url: str) -> str:
            if "api.juejin.cn" in url:
                return json.dumps({"err_no": 1, "err_msg": "rate limited"})
            return super()._body(url)

    result = asyncio.run(
        JuejinTrendingSource().collect(RejectedFetcher(), now=NOW, max_items=3)
    )

    assert result.status == "failed"
    assert result.evidence == ()
    assert result.notice is not None and "rate limited" in result.notice


def test_csdn_uses_rendered_article_cards_and_ignores_footer_links() -> None:
    result = asyncio.run(
        CsdnCommunitySource().collect(FakeFetcher(), now=NOW, max_items=1)
    )

    assert result.status == "succeeded"
    assert result.request_count == 2
    assert {item.source_item_id for item in result.evidence} == {"301", "302"}
    assert all("工具权限隔离" in item.raw_text for item in result.evidence)


def test_cnblogs_parses_namespaced_atom_feed() -> None:
    result = asyncio.run(
        CnblogsCommunitySource().collect(FakeFetcher(), now=NOW, max_items=1)
    )

    assert result.status == "succeeded"
    assert result.evidence[0].language == "zh"
    assert result.evidence[0].published_at == datetime(
        2026,
        8,
        24,
        12,
        tzinfo=UTC,
    )


def test_v2ex_reads_only_technical_nodes() -> None:
    fetcher = FakeFetcher()
    result = asyncio.run(V2exCommunitySource().collect(fetcher, now=NOW, max_items=1))

    assert result.status == "succeeded"
    assert result.request_count == 4
    assert {item.tags for item in result.evidence} == {
        ("programmer",),
        ("openai",),
        ("python",),
        ("cloud",),
    }
    assert all("/topics/hot.json" not in url for _, url in fetcher.calls)


def test_homebrew_uses_configured_mirror_and_preserves_install_counts() -> None:
    fetcher = FakeFetcher()
    adapter = HomebrewAnalyticsSource(api_base_url="https://mirror.example.cn/api")

    result = asyncio.run(adapter.collect(fetcher, now=NOW, max_items=1))

    assert result.status == "succeeded"
    assert result.request_count == 1
    assert fetcher.calls == [
        ("homebrew", "https://mirror.example.cn/api/analytics/install/30d.json")
    ]
    assert result.evidence[0].url == "https://mirror.example.cn/api/formula/ollama.json"
    assert result.evidence[0].metrics == {
        "install_count": 1250,
        "install_percentage": 12.5,
        "total_install_count": 10_000,
    }


def test_homebrew_switches_only_to_configured_domestic_backup_mirror() -> None:
    class PrimaryBlockedFetcher(FakeFetcher):
        async def get(self, url, *, source_type, cache_ttl_seconds):
            if url.startswith("https://primary.example.cn"):
                self.calls.append((source_type, url))
                raise RuntimeError("source request returned HTTP 403")
            return await super().get(
                url,
                source_type=source_type,
                cache_ttl_seconds=cache_ttl_seconds,
            )

    fetcher = PrimaryBlockedFetcher()
    adapter = HomebrewAnalyticsSource(
        api_base_url="https://primary.example.cn/api",
        fallback_api_base_urls=("https://backup.example.cn/api",),
    )

    result = asyncio.run(adapter.collect(fetcher, now=NOW, max_items=1))

    assert result.status == "succeeded"
    assert result.request_count == 2
    assert result.notice is not None and "backup.example.cn" in result.notice
    assert result.evidence[0].url.startswith("https://backup.example.cn/api/")
    assert all("formulae.brew.sh" not in url for _, url in fetcher.calls)


def test_gitee_waf_is_reported_as_degraded_not_as_trend_evidence() -> None:
    result = asyncio.run(
        GiteeTrendingSource().collect(
            FakeFetcher(gitee_captcha=True),
            now=NOW,
            max_items=10,
        )
    )

    assert result.status == "degraded"
    assert result.evidence == ()
    assert result.notice is not None and "WAF" in result.notice


def test_reddit_html_block_isolated_from_other_sources() -> None:
    result = asyncio.run(
        RedditSource().collect(
            FakeFetcher(reddit_html=True),
            now=NOW,
            max_items=1,
        )
    )

    assert result.status == "failed"
    assert result.evidence == ()
    assert result.notice is not None and "JSON" in result.notice


def test_hackernews_max_items_is_global_across_feeds() -> None:
    class HnFetcher(FakeFetcher):
        def _body(self, url: str) -> str:
            if url.endswith("showstories.json"):
                return "[101,102,103,104]"
            if url.endswith("topstories.json"):
                return "[201,202,203,204]"
            if "/item/" in url:
                item_id = int(url.rsplit("/", maxsplit=1)[-1].split(".")[0])
                return json.dumps(
                    {
                        "id": item_id,
                        "type": "story",
                        "title": f"Story {item_id}",
                        "url": f"https://example.com/{item_id}",
                        "score": 10,
                        "descendants": 1,
                        "time": int(NOW.timestamp()),
                    }
                )
            return super()._body(url)

    fetcher = HnFetcher()
    result = asyncio.run(HackerNewsSource().collect(fetcher, now=NOW, max_items=3))

    assert result.status == "succeeded"
    assert len(result.evidence) == 3
    assert result.request_count == 5
    assert len(fetcher.calls) == 5

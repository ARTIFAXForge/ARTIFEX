"""Search providers used by the code-callable web search service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from html.parser import HTMLParser
import html as html_module
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2

from artifex.websearch.models import (
    InvalidWebUrlError,
    ProviderSearchOutput,
    SearchHit,
)
from artifex.websearch.security import normalize_http_url, validate_public_host


FetchResponse = Callable[..., Awaitable[Any]]
PostResponse = Callable[..., Awaitable[Any]]
_SEARCH_HEADERS = {
    "Accept": "text/html",
    "User-Agent": "ARTIFEX-WebSearch/1.0",
}


class OfflineSearchProvider:
    """Deterministic provider for local development, tests, and offline runs."""

    name = "offline"

    def __init__(
        self,
        corpus: Mapping[str, tuple[SearchHit, ...]] | None = None,
    ) -> None:
        self._corpus = {
            _normalize_query(key): tuple(_coerce_hit(item) for item in value)
            for key, value in (corpus or {}).items()
        }

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> ProviderSearchOutput:
        hits = self._corpus.get(_normalize_query(query), ())
        if hits:
            return ProviderSearchOutput(
                results=hits[:max_results],
                truncated=len(hits) > max_results,
            )

        return ProviderSearchOutput(
            results=tuple(
                SearchHit(
                    title=f"离线检索：{query}"[:300],
                    url=f"https://example.com/search?{urlencode({'q': query})}",
                    snippet="离线数据源占位结果：未接入真实外部搜索。",
                    source="offline",
                    rank=rank,
                )
                for rank in range(1, max_results + 1)
            ),
            notice="离线数据源：返回占位元数据，未接入真实外部搜索",
        )


class DuckDuckGoSearchProvider:
    """DuckDuckGo HTML search provider with bounded parsing and no redirects."""

    name = "duckduckgo"
    _ENDPOINT_PATH = "html/"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 8.0,
        max_response_bytes: int = 1_000_000,
        client: httpx2.AsyncClient | None = None,
        fetch: FetchResponse | None = None,
        resolver: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("DuckDuckGo base_url must use HTTPS")
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._resolver = resolver or validate_public_host
        self._client = client
        self._owned_client = False
        self._fetch = fetch
        if self._client is None and self._fetch is None:
            self._client = httpx2.AsyncClient(
                timeout=timeout_seconds,
                follow_redirects=False,
                max_redirects=0,
                headers=_SEARCH_HEADERS,
            )
            self._owned_client = True

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> ProviderSearchOutput:
        host = urlsplit(self._base_url).hostname
        if not host:
            return ProviderSearchOutput(results=(), notice="搜索数据源地址无效")
        try:
            await self._resolver(host)
            response = await self._request(
                f"{self._base_url}/{self._ENDPOINT_PATH}?{urlencode({'q': query})}"
            )
        except Exception:
            return ProviderSearchOutput(
                results=(),
                notice="实时搜索不可用，请确认网络或改回离线数据源",
            )

        if response.status_code != 200:
            return ProviderSearchOutput(
                results=(),
                notice=f"实时搜索返回非 200（status={response.status_code}）",
            )
        body = response.text
        if len(body.encode("utf-8")) > self._max_response_bytes:
            return ProviderSearchOutput(
                results=(),
                notice="实时搜索响应超过大小限制",
            )
        return ProviderSearchOutput(
            results=_parse_duckduckgo_html(body, max_results=max_results),
        )

    async def _request(self, url: str) -> Any:
        if self._fetch is not None:
            return await self._fetch(url, timeout=self._timeout_seconds)
        if self._client is None:  # pragma: no cover - constructor invariant
            raise RuntimeError("DuckDuckGo provider has no HTTP client")
        return await self._client.get(url, timeout=self._timeout_seconds)

    async def close(self) -> None:
        if self._owned_client and self._client is not None:
            await self._client.aclose()


class OpenRouterWebSearchProvider:
    """OpenRouter server-tool search with citation-only result parsing.

    Model prose is intentionally ignored. Only ``url_citation`` annotations
    become search hits, and callers must still fetch and validate each page.
    """

    name = "openrouter_web_search"
    _SUPPORTED_ENGINES = frozenset(
        {"auto", "exa", "firecrawl", "parallel", "perplexity"}
    )

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        engine: str = "exa",
        timeout_seconds: float = 30.0,
        max_response_bytes: int = 2_000_000,
        client: httpx2.AsyncClient | None = None,
        post: PostResponse | None = None,
        resolver: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("OpenRouter base_url must use HTTPS")
        if not api_key.strip() or not model.strip():
            raise ValueError("OpenRouter search requires api_key and model")
        if engine not in self._SUPPORTED_ENGINES:
            raise ValueError("unsupported OpenRouter web search engine")
        if timeout_seconds <= 0 or max_response_bytes < 1:
            raise ValueError("OpenRouter search limits are invalid")
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._api_key = api_key
        self._model = model
        self._engine = engine
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._resolver = resolver or validate_public_host
        self._client = client
        self._owned_client = False
        self._post = post
        if self._client is None and self._post is None:
            self._client = httpx2.AsyncClient(
                timeout=timeout_seconds,
                follow_redirects=False,
                max_redirects=0,
            )
            self._owned_client = True

    async def search(
        self,
        *,
        query: str,
        max_results: int,
    ) -> ProviderSearchOutput:
        host = urlsplit(self._endpoint).hostname
        if not host:
            return ProviderSearchOutput(results=(), notice="OpenRouter 搜索地址无效")
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Search the public web once for exactly this query: "
                        f"{query}. Do not invent URLs. Return a concise result list."
                    ),
                }
            ],
            "tools": [
                {
                    "type": "openrouter:web_search",
                    "parameters": {
                        "engine": self._engine,
                        "max_results": max_results,
                        "max_total_results": max_results,
                        "max_uses": 1,
                        "search_context_size": "low",
                    },
                }
            ],
            "temperature": 0,
        }
        try:
            await self._resolver(host)
            response = await self._request(payload)
        except Exception:
            return ProviderSearchOutput(
                results=(),
                notice="OpenRouter WebSearch 不可用",
            )
        if response.status_code != 200:
            return ProviderSearchOutput(
                results=(),
                notice=f"OpenRouter WebSearch 返回 HTTP {response.status_code}",
                metadata={"http_status_code": response.status_code},
            )
        content = bytes(response.content)
        if len(content) > self._max_response_bytes:
            return ProviderSearchOutput(
                results=(),
                notice="OpenRouter WebSearch 响应超过大小限制",
            )
        try:
            body = json.loads(content)
        except (TypeError, ValueError, json.JSONDecodeError):
            return ProviderSearchOutput(
                results=(),
                notice="OpenRouter WebSearch 返回无效 JSON",
            )
        results = _openrouter_citations(body, max_results=max_results)
        metadata = _openrouter_metadata(
            body,
            annotation_count=len(results),
            engine=self._engine,
        )
        notice = None if results else "OpenRouter WebSearch 未返回 URL citations"
        return ProviderSearchOutput(
            results=results,
            truncated=len(results) >= max_results,
            notice=notice,
            metadata=metadata,
        )

    async def _request(self, payload: dict[str, object]) -> Any:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._post is not None:
            return await self._post(
                self._endpoint,
                headers=headers,
                json=payload,
                timeout=self._timeout_seconds,
            )
        if self._client is None:  # pragma: no cover - constructor invariant
            raise RuntimeError("OpenRouter provider has no HTTP client")
        return await self._client.post(
            self._endpoint,
            headers=headers,
            json=payload,
            timeout=self._timeout_seconds,
        )

    async def close(self) -> None:
        if self._owned_client and self._client is not None:
            await self._client.aclose()


class _DuckDuckGoHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[tuple[str, str, str]] = []
        self._title_href: str | None = None
        self._title_parts: list[str] = []
        self._snippet_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if tag == "a" and "result__a" in classes:
            self._title_href = attributes.get("href")
            self._title_parts = []
        elif "result__snippet" in classes:
            self._snippet_parts = []

    def handle_data(self, data: str) -> None:
        if self._title_href is not None:
            self._title_parts.append(data)
        if self._snippet_parts is not None:
            self._snippet_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._title_href is not None:
            self.results.append(
                (
                    self._title_href,
                    _collapse("".join(self._title_parts)),
                    "未获取摘要",
                )
            )
            self._title_href = None
            self._title_parts = []
        elif self._snippet_parts is not None and tag in {"a", "div", "span"}:
            if self.results:
                href, title, _ = self.results[-1]
                self.results[-1] = (
                    href,
                    title,
                    _collapse("".join(self._snippet_parts)) or "未获取摘要",
                )
            self._snippet_parts = None


def _parse_duckduckgo_html(body: str, *, max_results: int) -> tuple[SearchHit, ...]:
    parser = _DuckDuckGoHTMLParser()
    try:
        parser.feed(body)
        parser.close()
    except Exception:
        return ()

    results: list[SearchHit] = []
    for href, title, snippet in parser.results:
        url = _unredirect_href(html_module.unescape(href.strip()))
        title = _collapse(html_module.unescape(title))
        if not url or not title:
            continue
        try:
            normalized_url = normalize_http_url(url)
            results.append(
                SearchHit(
                    title=title[:300],
                    url=normalized_url,
                    snippet=(snippet or "未获取摘要")[:500],
                    source=urlsplit(normalized_url).hostname or "web",
                    rank=len(results) + 1,
                )
            )
        except (InvalidWebUrlError, TypeError, ValueError):
            continue
        if len(results) >= max_results:
            break
    return tuple(results)


def _unredirect_href(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlsplit(href)
    hostname = parsed.hostname or ""
    if hostname == "duckduckgo.com" or hostname.endswith(".duckduckgo.com"):
        value = parse_qs(parsed.query).get("uddg", ())
        if value:
            return html_module.unescape(value[0])
    return href


def _openrouter_citations(
    body: object,
    *,
    max_results: int,
) -> tuple[SearchHit, ...]:
    if not isinstance(body, dict):
        return ()
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return ()
    choice = choices[0]
    message = choice.get("message") if isinstance(choice, dict) else None
    annotations = message.get("annotations") if isinstance(message, dict) else None
    if not isinstance(annotations, list):
        return ()
    results: list[SearchHit] = []
    seen_urls: set[str] = set()
    for annotation in annotations:
        if not isinstance(annotation, dict) or annotation.get("type") != "url_citation":
            continue
        citation = annotation.get("url_citation")
        if not isinstance(citation, dict):
            continue
        raw_url = citation.get("url")
        if not isinstance(raw_url, str):
            continue
        try:
            url = normalize_http_url(raw_url)
        except (InvalidWebUrlError, TypeError, ValueError):
            continue
        if url in seen_urls:
            continue
        host = urlsplit(url).hostname or "web"
        title = _collapse(str(citation.get("title") or host))[:300]
        snippet = _collapse(str(citation.get("content") or title))[:500]
        if not title or not snippet:
            continue
        seen_urls.add(url)
        results.append(
            SearchHit(
                title=title,
                url=url,
                snippet=snippet,
                source=host[:100],
                rank=len(results) + 1,
            )
        )
        if len(results) >= max_results:
            break
    return tuple(results)


def _openrouter_metadata(
    body: object,
    *,
    annotation_count: int,
    engine: str,
) -> dict[str, object]:
    if not isinstance(body, dict):
        return {"annotation_count": annotation_count, "engine": engine}
    choices = body.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else {}
    finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
    usage = body.get("usage")
    usage_values: dict[str, object] = {}
    if isinstance(usage, dict):
        for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cost"):
            value = usage.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                usage_values[key] = value
        server_tools = usage.get("server_tool_use_details")
        if isinstance(server_tools, dict):
            usage_values["server_tool_use_details"] = {
                key: value
                for key, value in server_tools.items()
                if isinstance(key, str)
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            }
    return {
        "response_id": str(body.get("id") or "")[:200],
        "model": str(body.get("model") or "")[:200],
        "finish_reason": str(finish_reason or "")[:100],
        "engine": engine,
        "annotation_count": annotation_count,
        "usage": usage_values,
    }


def _coerce_hit(value: SearchHit | object) -> SearchHit:
    if isinstance(value, SearchHit):
        return value
    return SearchHit(
        title=str(getattr(value, "title")),
        url=str(getattr(value, "url")),
        snippet=str(getattr(value, "snippet")),
        source=str(getattr(value, "source")),
        rank=int(getattr(value, "rank")),
    )


def _normalize_query(value: str) -> str:
    return " ".join(re.sub(r"\s+", " ", value.casefold()).split())


def _collapse(value: str) -> str:
    return " ".join(value.split())


__all__ = [
    "DuckDuckGoSearchProvider",
    "OfflineSearchProvider",
    "OpenRouterWebSearchProvider",
]

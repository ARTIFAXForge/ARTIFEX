from __future__ import annotations
import hashlib
import html
import json
import re
from typing import Protocol
from uuid import uuid4
import httpx2

from artifex.rag.contracts import FetchedDocument, SearchHit, utc_now
from artifex.rag.errors import ContentExtractionError, FetchError
from artifex.rag.websearch.core import normalize_url


def _extract_job_payloads(raw: str, host: str) -> list[str]:
    if not raw or not any(domain in host for domain in ("bytedance.com", "feishu.cn", "feishu.com")):
        return []
    keys = r"jobDescription|job_description|positionDescription|jobDetail|job_detail|responsibilities|qualifications|requirements|description"
    payloads: list[str] = []
    for match in re.finditer(rf'"(?:{keys})"\s*:\s*"((?:\\.|[^"\\])*)"', raw, re.I):
        value = match.group(1)
        try:
            value = json.loads('"' + value + '"')
        except json.JSONDecodeError:
            value = value.replace(r"\n", " ").replace(r"\u002F", "/")
        value = re.sub(r"<[^>]+>", " ", html.unescape(value))
        value = re.sub(r"\s+", " ", value).strip()
        if len(value) >= 30:
            payloads.append(value)
    return payloads


def clean_content(raw: str, content_type: str = "text/html", *, url: str | None = None) -> str:
    if not raw:
        return ""
    text = raw
    if "html" in content_type.lower() or re.search(
        r"<(?:html|body|p|div)\b", raw, re.I
    ):
        text = re.sub(r"<script\b[^>]*>.*?</script\s*>", " ", text, flags=re.I | re.S)
        text = re.sub(r"<style\b[^>]*>.*?</style\s*>", " ", text, flags=re.I | re.S)
        text = re.sub(
            r"<(?:nav|footer|header|aside|form)\b[^>]*>.*?</(?:nav|footer|header|aside|form)\s*>",
            " ",
            text,
            flags=re.I | re.S,
        )
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    host = (re.split(r"/", (url or "").split("?")[0])[2] if url and "://" in url else "").casefold()
    payloads = _extract_job_payloads(raw, host)
    if payloads:
        text = " ".join(dict.fromkeys((*payloads, text)))
    if not text:
        raise ContentExtractionError("正文为空")
    return text


class ContentRetriever(Protocol):
    async def fetch(self, hit: SearchHit) -> FetchedDocument: ...


class Fetcher:
    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        timeout: float = 15.0,
        max_response_size: int = 500_000,
        retry_limit: int = 2,
    ) -> None:
        self.client, self.timeout = client, timeout
        self.max_response_size, self.retry_limit = max_response_size, retry_limit

    async def fetch(self, hit: SearchHit) -> FetchedDocument:
        last: Exception | None = None
        for attempt in range(self.retry_limit + 1):
            try:
                response = await self.client.get(
                    hit.url, timeout=self.timeout, follow_redirects=True
                )
                if response.status_code >= 400:
                    raise FetchError(f"HTTP {response.status_code}: {hit.url}")
                raw = response.content[: self.max_response_size]
                content_type = response.headers.get("content-type", "text/plain").split(
                    ";", 1
                )[0]
                decoded = raw.decode(response.encoding or "utf-8", errors="replace")
                return FetchedDocument(
                    document_id=f"doc_{uuid4().hex}",
                    url=hit.url,
                    canonical_url=normalize_url(str(response.url)),
                    title=hit.title,
                    raw_content=decoded,
                    clean_content=clean_content(decoded, content_type, url=hit.url),
                    published_at=hit.published_at,
                    retrieved_at=utc_now(),
                    content_type=content_type,
                    language=None,
                    http_status=response.status_code,
                    content_hash=hashlib.sha256(decoded.encode()).hexdigest(),
                    metadata={
                        "attempt": attempt + 1,
                        "redirected_from": hit.url
                        if str(response.url) != hit.url
                        else None,
                    },
                )
            except (
                httpx2.HTTPError,
                UnicodeError,
                ContentExtractionError,
                FetchError,
            ) as exc:
                last = exc
        raise FetchError(f"抓取失败: {hit.url}: {last}") from last


class FixtureFetcher:
    def __init__(
        self, contents: dict[str, str], content_types: dict[str, str] | None = None
    ) -> None:
        self.contents, self.content_types = contents, content_types or {}

    async def fetch(self, hit: SearchHit) -> FetchedDocument:
        if hit.url not in self.contents:
            raise FetchError(f"fixture 不存在: {hit.url}")
        raw = self.contents[hit.url]
        typ = self.content_types.get(hit.url, "text/html")
        return FetchedDocument(
            f"doc_{uuid4().hex}",
            hit.url,
            normalize_url(hit.url),
            hit.title,
            raw,
            clean_content(raw, typ, url=hit.url),
            hit.published_at,
            utc_now(),
            typ,
            None,
            200,
            hashlib.sha256(raw.encode()).hexdigest(),
            {"fixture": True, **hit.metadata},
        )


__all__ = ["ContentRetriever", "Fetcher", "FixtureFetcher", "clean_content"]

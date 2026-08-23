"""Alibaba Cloud IQS UnifiedSearch adapter."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from time import perf_counter
from typing import Any

import httpx2

from artifex.core.retry import capped_exponential_backoff
from artifex.rag.contracts import SearchHit, SearchRequest, SearchResponse
from artifex.rag.errors import (
    SearchConfigurationError,
    SearchInvalidResponseError,
    SearchProviderError,
    SearchRateLimitError,
    SearchTimeoutError,
)


def _date_range(value: str | None, *, today: date | None = None) -> tuple[str, str] | None:
    if not value:
        return None
    text = value.strip()
    if ".." in text:
        start, end = (item.strip() for item in text.split("..", 1))
    elif "/" in text and text.count("/") == 1:
        start, end = (item.strip() for item in text.split("/", 1))
    elif text.endswith("d") and text[:-1].isdigit():
        end_date = today or datetime.now(UTC).date()
        start_date = end_date - timedelta(days=int(text[:-1]))
        start, end = start_date.isoformat(), end_date.isoformat()
    else:
        raise SearchInvalidResponseError("time_range 必须是 N d、YYYY-MM-DD..YYYY-MM-DD 或日期斜杠范围")
    try:
        start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as exc:
        raise SearchInvalidResponseError("time_range 日期格式无效") from exc
    if start_date > end_date:
        raise SearchInvalidResponseError("time_range 起始日期不能晚于结束日期")
    return start_date.isoformat(), end_date.isoformat()


def _result_value(item: dict[str, Any], *names: str) -> Any:
    for name in names:
        if item.get(name) not in (None, ""):
            return item[name]
    return None


class AliyunIQSSearchProvider:
    name = "aliyun_iqs"

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        api_key: str,
        base_url: str = "https://cloud-iqs.aliyuncs.com",
        engine_type: str = "LiteAdvanced",
        timeout: float = 20.0,
        retry_limit: int = 2,
        retry_base_seconds: float = 0.25,
        retry_max_seconds: float = 4.0,
    ) -> None:
        if not api_key.strip():
            raise SearchConfigurationError("WEB_SEARCH_API_KEY 未配置")
        if not base_url.strip():
            raise SearchConfigurationError("WEB_SEARCH_BASE_URL 未配置")
        if engine_type != "LiteAdvanced":
            raise SearchConfigurationError("ALIYUN_IQS_ENGINE_TYPE 必须为 LiteAdvanced")
        self._client = client
        self._api_key = api_key
        self._endpoint = base_url.rstrip("/") + "/search/unified"
        self._engine_type = engine_type
        self._timeout = timeout
        self._retry_limit = retry_limit
        self._retry_base_seconds = retry_base_seconds
        self._retry_max_seconds = retry_max_seconds

    @staticmethod
    def request_payload(request: SearchRequest, *, engine_type: str = "LiteAdvanced") -> dict[str, Any]:
        max_results = min(max(request.max_results, 1), 50)
        advanced: dict[str, Any] = {"numResults": str(max_results)}
        dates = _date_range(request.time_range)
        if dates:
            advanced["startPublishedDate"], advanced["endPublishedDate"] = dates
        if request.allowed_domains:
            advanced["includeSites"] = list(request.allowed_domains)
        if request.blocked_domains:
            advanced["excludeSites"] = list(request.blocked_domains)
        return {
            "query": request.query,
            "engineType": engine_type,
            "contents": {
                "mainText": False,
                "markdownText": False,
                "summary": False,
                "rerankScore": True,
            },
            "advancedParams": advanced,
        }

    @staticmethod
    def response_hits(payload: dict[str, Any], request: SearchRequest) -> tuple[SearchHit, ...]:
        items = payload.get("pageItems")
        if not isinstance(items, list):
            raise SearchInvalidResponseError("IQS 响应缺少 pageItems 数组")
        hits: list[SearchHit] = []
        for index, raw in enumerate(items, start=1):
            if not isinstance(raw, dict):
                continue
            title = str(_result_value(raw, "title", "name") or "").strip()
            url = str(_result_value(raw, "link", "url") or "").strip()
            if not title or not url:
                continue
            published = _result_value(raw, "publishedDate", "published_at", "publishTime")
            hits.append(
                SearchHit(
                    id=str(_result_value(raw, "id", "docId") or f"iqs_{index}"),
                    query=request.query,
                    title=title,
                    url=url,
                    canonical_url=url,
                    snippet=str(_result_value(raw, "snippet", "description") or ""),
                    published_at=_published_datetime(published),
                    provider="aliyun_iqs",
                    rank=index,
                    provider_score=_float_or_none(_result_value(raw, "rerankScore", "score")),
                    metadata={
                        "published_at": published,
                        "engine_type": "LiteAdvanced",
                        "provider": "aliyun_iqs",
                    },
                )
            )
        return tuple(hits)

    async def search(self, request: SearchRequest) -> SearchResponse:
        body = self.request_payload(request, engine_type=self._engine_type)
        started = perf_counter()
        for attempt in range(self._retry_limit + 1):
            try:
                response = await self._client.post(
                    self._endpoint,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=self._timeout,
                )
            except httpx2.TimeoutException as exc:
                if attempt < self._retry_limit:
                    await self._sleep(attempt)
                    continue
                raise SearchTimeoutError("IQS 请求超时") from exc
            except httpx2.HTTPError as exc:
                if attempt < self._retry_limit:
                    await self._sleep(attempt)
                    continue
                raise SearchProviderError("IQS 网络请求失败") from exc
            status = response.status_code
            if status in (401, 403):
                raise SearchConfigurationError(f"IQS 认证或权限失败（HTTP {status}）")
            if status == 429:
                if attempt < self._retry_limit:
                    await self._sleep(attempt)
                    continue
                raise SearchRateLimitError("IQS 触发限流（HTTP 429）")
            if status >= 500:
                if attempt < self._retry_limit:
                    await self._sleep(attempt)
                    continue
                raise SearchProviderError(f"IQS 上游服务失败（HTTP {status}）")
            if status >= 400:
                raise SearchInvalidResponseError(f"IQS 请求无效（HTTP {status}）")
            try:
                payload = response.json()
            except (ValueError, TypeError) as exc:
                raise SearchInvalidResponseError("IQS 返回的 JSON 无效") from exc
            if not isinstance(payload, dict):
                raise SearchInvalidResponseError("IQS 返回结构不是 JSON object")
            hits = self.response_hits(payload, request)
            return SearchResponse(
                request.query,
                self.name,
                hits,
                str(response.headers.get("x-request-id", "")),
                (perf_counter() - started) * 1000,
            )
        raise SearchProviderError("IQS 请求未完成")

    async def _sleep(self, retry_count: int) -> None:
        delay = capped_exponential_backoff(
            base_seconds=self._retry_base_seconds,
            maximum_seconds=self._retry_max_seconds,
            retry_count=retry_count,
        )
        await asyncio.sleep(delay.total_seconds())


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _published_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


__all__ = ["AliyunIQSSearchProvider"]

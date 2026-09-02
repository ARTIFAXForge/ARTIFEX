import asyncio
from datetime import UTC, datetime

from artifex.websearch.models import WebFetchError, WebFetchResponse
from artifex.websearch.robots import RobotsPolicyCache, RobotsVerdict


def _response(url: str, *, status: int, body: bytes) -> WebFetchResponse:
    return WebFetchResponse(
        requested_url=url,
        final_url=url,
        fetched_at=datetime.now(UTC),
        status_code=status,
        content_type="text/plain",
        headers={},
        content=body,
        content_digest="0" * 64,
        etag=None,
        last_modified=None,
        redirect_chain=(),
        outcome="success",
    )


class _FakeWebSearch:
    def __init__(
        self,
        *,
        status: int = 200,
        body: bytes = b"",
        error: Exception | None = None,
    ) -> None:
        self.status = status
        self.body = body
        self.error = error
        self.fetch_calls: list[str] = []

    async def fetch_page(self, request, **_kwargs):
        self.fetch_calls.append(request.url)
        if self.error is not None:
            raise self.error
        return _response(request.url, status=self.status, body=self.body)


def _verdict(cache: RobotsPolicyCache, url: str) -> RobotsVerdict:
    return asyncio.run(cache.verdict(url, allowed_domains=("jobs.example.com",)))


def test_disallowed_paths_are_refused_and_the_policy_is_fetched_once_per_origin() -> None:
    web_search = _FakeWebSearch(body=b"User-agent: *\nDisallow: /private/\n")
    cache = RobotsPolicyCache(web_search)  # type: ignore[arg-type]

    assert _verdict(cache, "https://jobs.example.com/private/42") is RobotsVerdict.DISALLOWED
    assert _verdict(cache, "https://jobs.example.com/jobs/42") is RobotsVerdict.ALLOWED
    assert web_search.fetch_calls == ["https://jobs.example.com/robots.txt"]


def test_forbidden_robots_file_means_the_whole_site_is_off_limits() -> None:
    cache = RobotsPolicyCache(_FakeWebSearch(status=403))  # type: ignore[arg-type]

    assert _verdict(cache, "https://jobs.example.com/jobs/1") is RobotsVerdict.FORBIDDEN


def test_missing_robots_file_allows_everything() -> None:
    cache = RobotsPolicyCache(_FakeWebSearch(status=404))  # type: ignore[arg-type]

    assert _verdict(cache, "https://jobs.example.com/anything") is RobotsVerdict.ALLOWED


def test_transient_fetch_failure_is_reported_and_not_cached() -> None:
    web_search = _FakeWebSearch(
        error=WebFetchError("timeout", code="TIMEOUT", retryable=True)
    )
    cache = RobotsPolicyCache(web_search)  # type: ignore[arg-type]

    assert _verdict(cache, "https://jobs.example.com/jobs/1") is RobotsVerdict.UNAVAILABLE
    assert _verdict(cache, "https://jobs.example.com/jobs/1") is RobotsVerdict.UNAVAILABLE
    assert len(web_search.fetch_calls) == 2


def test_permanent_fetch_failure_is_treated_as_no_policy() -> None:
    web_search = _FakeWebSearch(
        error=WebFetchError("blocked", code="SSRF", retryable=False)
    )
    cache = RobotsPolicyCache(web_search)  # type: ignore[arg-type]

    assert _verdict(cache, "https://jobs.example.com/jobs/1") is RobotsVerdict.ALLOWED
    assert _verdict(cache, "https://jobs.example.com/jobs/2") is RobotsVerdict.ALLOWED
    assert len(web_search.fetch_calls) == 1

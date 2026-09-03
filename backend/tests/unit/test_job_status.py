from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import gzip
from hashlib import sha256
from pathlib import Path

import httpx2
import pytest

from artifex.ingestion.job_status import (
    ExplicitPageStatusClassifier,
    JobStatusClassification,
    JobStatusPostingContext,
    PermanentStatusFetchError,
    StatusRefreshPolicy,
    build_refresh_enrollment,
    normalize_source_url,
    redact_url,
)
from artifex.websearch import (
    DnsOverHttpsResolver,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebPageFetcher,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "job_status"
NOW = datetime(2026, 8, 22, 8, tzinfo=UTC)
PUBLIC_IP = "93.184.216.34"


def _request(
    url: str = "https://jobs.example.com/job/job-123?access=secret",
    *,
    etag: str | None = None,
    last_modified: str | None = None,
) -> WebFetchRequest:
    return WebFetchRequest(
        url=url,
        etag=etag,
        last_modified=last_modified,
    )


def _result(name: str, *, status: int = 200) -> WebFetchResponse:
    body = (FIXTURES / name).read_bytes()
    return WebFetchResponse(
        requested_url="https://jobs.example.com/job/job-123",
        final_url="https://jobs.example.com/job/job-123",
        fetched_at=NOW,
        status_code=status,
        content_type="text/html",
        headers={"content-type": "text/html"},
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
        etag=None,
        last_modified=None,
        redirect_chain=(),
        outcome="success",
    )


def _posting() -> JobStatusPostingContext:
    return JobStatusPostingContext(
        workspace_id="ws_default",
        raw_posting_id="raw_job_001",
        external_id="job-123",
        title="高级后端工程师",
        company="示例科技",
        source_url="https://jobs.example.com/job/job-123",
    )


def test_refresh_enrollment_accepts_every_safe_public_source() -> None:
    missing = build_refresh_enrollment(None, now=NOW)
    another_source = build_refresh_enrollment(
        "https://other.example.org/jobs/1",
        now=NOW,
    )
    blocked = build_refresh_enrollment(
        "http://127.0.0.1/admin",
        now=NOW,
    )
    eligible = build_refresh_enrollment(
        "HTTPS://JOBS.EXAMPLE.COM:443/job/job-123#fragment",
        now=NOW,
    )

    assert missing.refreshability == "unrefreshable"
    assert missing.disabled_reason == "SOURCE_URL_MISSING"
    assert another_source.refreshability == "eligible"
    assert another_source.normalized_source_url == "https://other.example.org/jobs/1"
    assert another_source.next_refresh_at == NOW
    assert blocked.refreshability == "disabled"
    assert blocked.disabled_reason == "SSRF_ADDRESS_BLOCKED"
    assert eligible.refreshability == "eligible"
    assert eligible.normalized_source_url == ("https://jobs.example.com/job/job-123")
    assert eligible.next_refresh_at == NOW


def test_classification_requires_a_stable_machine_reason_code() -> None:
    with pytest.raises(ValueError, match="大写代码"):
        JobStatusClassification(
            observed_status="unknown",
            evidence_type="page_marker",
            machine_reason_code="unsafe\nlog",
        )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:password@jobs.example.com/1",
        "https://jobs.example.com:8443/1",
    ],
)
def test_normalize_source_url_rejects_unsafe_urls(url: str) -> None:
    with pytest.raises(PermanentStatusFetchError):
        normalize_source_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/1",
        "http://metadata.internal/latest",
        "http://singlelabel/1",
    ],
)
def test_refresh_enrollment_disables_internal_hostnames(url: str) -> None:
    enrollment = build_refresh_enrollment(
        url,
        now=NOW,
    )

    assert enrollment.refreshability == "disabled"
    assert enrollment.disabled_reason == "URL_INTERNAL_HOST_BLOCKED"


def test_redact_url_removes_query_and_fragment() -> None:
    assert redact_url("https://jobs.example.com/1?token=secret#section") == (
        "https://jobs.example.com/1"
    )


def test_doh_resolver_returns_only_address_records() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        record_type = request.url.params["type"]
        answers = (
            [
                {"type": 5, "data": "alias.example.com."},
                {"type": 1, "data": PUBLIC_IP},
            ]
            if record_type == "A"
            else [{"type": 28, "data": "2001:4860:4860::8888"}]
        )
        return httpx2.Response(
            200,
            json={"Status": 0, "Answer": answers},
            request=request,
        )

    async def exercise() -> tuple[str, ...]:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            return await DnsOverHttpsResolver(
                client,
                resolver_url="https://resolver.example/dns-query",
            )("jobs.example.com", 443)

    assert asyncio.run(exercise()) == (
        PUBLIC_IP,
        "2001:4860:4860::8888",
    )


def test_doh_resolver_rejects_invalid_resolver_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"not-json", request=request)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await DnsOverHttpsResolver(
                client,
                resolver_url="https://resolver.example/dns-query",
            )("jobs.example.com", 443)

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == "DOH_RESPONSE_INVALID"


def test_explicit_classifier_has_active_closed_and_unknown_gold_pages() -> None:
    classifier = ExplicitPageStatusClassifier()

    active = classifier.classify(posting=_posting(), response=_result("active.html"))
    closed = classifier.classify(posting=_posting(), response=_result("closed.html"))
    unknown = classifier.classify(posting=_posting(), response=_result("unknown.html"))

    assert active.observed_status == "active"
    assert active.matched_posting_identity == "job-123"
    assert {"posting-identity", "apply-data-action"} <= set(active.matched_marker_ids)
    assert closed.observed_status == "closed"
    assert closed.machine_reason_code == "POSTING_EXPLICITLY_CLOSED"
    assert unknown.observed_status == "unknown"
    assert unknown.machine_reason_code == "PAGE_STATUS_NOT_EXPLICIT"


def test_explicit_classifier_uses_conservative_http_state_rules() -> None:
    classifier = ExplicitPageStatusClassifier()

    not_found = classifier.classify(
        posting=_posting(),
        response=_result("unknown.html", status=404),
    )
    gone = classifier.classify(
        posting=_posting(),
        response=_result("unknown.html", status=410),
    )
    not_modified = classifier.classify(
        posting=replace(_posting(), previous_status="active"),
        response=_result("unknown.html", status=304),
    )

    assert not_found.observed_status == "closed"
    assert not_found.requires_confirmation is True
    assert gone.observed_status == "closed"
    assert gone.requires_confirmation is False
    assert not_modified.observed_status == "active"
    assert not_modified.machine_reason_code == "SOURCE_NOT_MODIFIED"


def test_explicit_classifier_ignores_status_markers_inside_scripts() -> None:
    body = """
    <html><head><meta name="job-id" content="job-123"></head>
    <body><h1>高级后端工程师</h1>
    <script>const template = 'data-status="closed" stopping';</script>
    </body></html>
    """.encode()
    response = replace(
        _result("unknown.html"),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "unknown"
    assert classification.machine_reason_code == "PAGE_STATUS_NOT_EXPLICIT"


def test_explicit_classifier_recognizes_auditable_ended_at_marker() -> None:
    body = """
    <html><body>
    <h1>高级后端工程师</h1>
    <p>结束时间：2025-12-31 已结束</p>
    </body></html>
    """.encode()
    response = replace(
        _result("unknown.html"),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "closed"
    assert classification.machine_reason_code == "POSTING_EXPLICITLY_CLOSED"
    assert "closed-zh-ended-at" in classification.matched_marker_ids
    assert classification.evidence_excerpt == "高级后端工程师 结束时间：2025-12-31 已结束"


def test_explicit_classifier_accepts_future_end_date_with_apply_action() -> None:
    body = """
    <html><body>
    <h1>高级后端工程师</h1>
    <p>结束时间：2026-12-31</p>
    <a>申请职位</a>
    </body></html>
    """.encode()
    response = replace(
        _result("unknown.html"),
        fetched_at=datetime(2026, 8, 23, 8, tzinfo=UTC),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "active"
    assert classification.machine_reason_code == (
        "POSTING_END_DATE_AND_APPLY_AVAILABLE"
    )
    assert {
        "posting-identity",
        "posting-end-date",
        "apply-zh-position",
    } <= set(classification.matched_marker_ids)


def test_explicit_classifier_uses_matched_json_ld_valid_through() -> None:
    body = b"""
    <html><body><h1>Careers</h1>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "identifier": {"@type": "PropertyValue", "value": "job-123"},
      "title": "Senior Backend Engineer",
      "validThrough": "2026-12-31T23:59:59+08:00"
    }
    </script>
    </body></html>
    """
    response = replace(
        _result("unknown.html"),
        fetched_at=datetime(2026, 8, 23, 8, tzinfo=UTC),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "active"
    assert classification.machine_reason_code == "STRUCTURED_VALID_THROUGH_ACTIVE"
    assert classification.matched_posting_identity == "job-123"
    assert "structured-valid-through" in classification.matched_marker_ids


def test_explicit_classifier_uses_matched_json_ld_closed_status() -> None:
    body = b"""
    <html><body><h1>Careers</h1>
    <script type="application/ld+json">
    {
      "@type": "JobPosting",
      "identifier": "job-123",
      "jobStatus": "https://example.com/status/Closed",
      "validThrough": "2027-12-31"
    }
    </script>
    </body></html>
    """
    response = replace(
        _result("unknown.html"),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "closed"
    assert classification.machine_reason_code == "STRUCTURED_JOB_POSTING_CLOSED"
    assert classification.confidence == 0.99


def test_explicit_classifier_rejects_unmatched_json_ld_status() -> None:
    body = b"""
    <html><body><h1>Careers</h1>
    <script type="application/ld+json">
    {
      "@type": "JobPosting",
      "identifier": "another-job",
      "title": "Other Role",
      "hiringOrganization": {"name": "Other Company"},
      "jobStatus": "Closed"
    }
    </script>
    </body></html>
    """
    response = replace(
        _result("unknown.html"),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "unknown"
    assert classification.machine_reason_code == "PAGE_STATUS_NOT_EXPLICIT"
    assert classification.matched_posting_identity is None


def test_explicit_classifier_does_not_treat_not_open_as_active() -> None:
    body = b"""
    <html><body>
    <script type="application/ld+json">
    {
      "@type": "JobPosting",
      "identifier": "job-123",
      "applicationStatus": "Not Open"
    }
    </script>
    </body></html>
    """
    response = replace(
        _result("unknown.html"),
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
    )

    classification = ExplicitPageStatusClassifier().classify(
        posting=_posting(),
        response=response,
    )

    assert classification.observed_status == "inactive"
    assert classification.machine_reason_code == "STRUCTURED_JOB_POSTING_INACTIVE"


def test_safe_fetcher_revalidates_redirect_and_strips_cross_origin_conditionals() -> (
    None
):
    requests: list[httpx2.Request] = []
    resolutions: list[tuple[str, int]] = []

    async def resolver(host: str, port: int) -> tuple[str, ...]:
        resolutions.append((host, port))
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        assert "referer" not in request.headers
        if request.url.host == "jobs.example.com":
            assert request.headers["if-none-match"] == '"old"'
            assert request.headers["if-modified-since"] == (
                "Fri, 21 Aug 2026 08:00:00 GMT"
            )
            return httpx2.Response(
                302,
                headers={"location": "https://careers.example.net/jobs/job-123"},
                request=request,
            )
        assert "if-none-match" not in request.headers
        assert "if-modified-since" not in request.headers
        return httpx2.Response(
            200,
            headers={
                "content-type": "text/html; charset=utf-8",
                "etag": "x" * 700,
            },
            content=b"<html>open</html>",
            request=request,
        )

    async def exercise() -> WebFetchResponse:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler),
            follow_redirects=False,
        ) as client:
            return await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(
                replace(
                    _request(
                        etag='"old"',
                        last_modified="Fri, 21 Aug 2026 08:00:00 GMT",
                    ),
                    allow_cross_origin_redirects=True,
                )
            )

    result = asyncio.run(exercise())

    assert [request.url.host for request in requests] == [
        "jobs.example.com",
        "careers.example.net",
    ]
    assert resolutions == [
        ("jobs.example.com", 443),
        ("jobs.example.com", 443),
        ("careers.example.net", 443),
        ("careers.example.net", 443),
    ]
    assert result.redirect_chain == (
        "https://jobs.example.com/job/job-123?access=secret",
    )
    assert result.final_url == "https://careers.example.net/jobs/job-123"
    assert result.etag == "x" * 512
    assert result.content_digest == (
        f"sha256:{sha256(b'<html>open</html>').hexdigest()}"
    )


def test_safe_fetcher_preserves_request_validators_when_304_omits_them() -> None:
    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["if-none-match"] == '"old"'
        assert request.headers["if-modified-since"] == ("Fri, 21 Aug 2026 08:00:00 GMT")
        return httpx2.Response(304, request=request)

    async def exercise() -> WebFetchResponse:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler),
            follow_redirects=False,
        ) as client:
            return await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(
                _request(
                    etag='"old"',
                    last_modified="Fri, 21 Aug 2026 08:00:00 GMT",
                )
            )

    result = asyncio.run(exercise())

    assert result.outcome == "not_modified"
    assert result.content == b""
    assert result.etag == '"old"'
    assert result.last_modified == "Fri, 21 Aug 2026 08:00:00 GMT"


def test_safe_fetcher_never_replays_source_cookies_on_same_origin_redirects() -> None:
    request_count = 0

    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal request_count
        request_count += 1
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        assert "proxy-authorization" not in request.headers
        assert "referer" not in request.headers
        if request_count == 1:
            return httpx2.Response(
                302,
                headers={
                    "location": "/job/job-123/redirected",
                    "set-cookie": "session=source-secret; Path=/",
                },
                request=request,
            )
        return httpx2.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>open</html>",
            request=request,
        )

    async def exercise() -> tuple[WebFetchResponse, int]:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler),
            follow_redirects=False,
            headers={
                "authorization": "Bearer user-secret",
                "proxy-authorization": "Basic proxy-secret",
                "referer": "https://private.example/account",
            },
        ) as client:
            result = await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())
            return result, len(client.cookies)

    result, cookie_count = asyncio.run(exercise())

    assert result.status_code == 200
    assert request_count == 2
    assert cookie_count == 0


@pytest.mark.parametrize(
    "addresses",
    [
        ("127.0.0.1",),
        ("10.0.0.1",),
        ("169.254.169.254",),
        ("::1",),
        ("::ffff:127.0.0.1",),
        (PUBLIC_IP, "192.168.1.1"),
    ],
)
def test_safe_fetcher_blocks_non_public_and_mixed_dns(
    addresses: tuple[str, ...],
) -> None:
    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return addresses

    def handler(_request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("被阻断的地址不得发起 HTTP 请求")

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == "SSRF_ADDRESS_BLOCKED"


def test_safe_fetcher_revalidates_redirect_target_before_request() -> None:
    requested_hosts: list[str] = []

    async def resolver(host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,) if host == "jobs.example.com" else ("127.0.0.1",)

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested_hosts.append(request.url.host)
        return httpx2.Response(
            302,
            headers={"location": "http://127.0.0.1/admin"},
            request=request,
        )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(replace(_request(), allow_cross_origin_redirects=True))

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == "SSRF_ADDRESS_BLOCKED"
    assert requested_hosts == ["jobs.example.com"]


def test_safe_fetcher_detects_dns_rebinding_after_response() -> None:
    resolve_count = 0
    request_count = 0

    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        nonlocal resolve_count
        resolve_count += 1
        return (PUBLIC_IP,) if resolve_count == 1 else ("10.0.0.1",)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal request_count
        request_count += 1
        return httpx2.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>open</html>",
            request=request,
        )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == "SSRF_ADDRESS_BLOCKED"
    assert request_count == 1
    assert resolve_count == 2


@pytest.mark.parametrize(
    ("response", "expected_code"),
    [
        (
            {
                "status": 200,
                "headers": {"content-type": "application/json"},
                "body": b"{}",
            },
            "CONTENT_TYPE_NOT_ALLOWED",
        ),
        (
            {
                "status": 200,
                "headers": {"content-type": "text/html", "content-length": "100"},
                "body": b"x" * 100,
            },
            "RESPONSE_TOO_LARGE",
        ),
        (
            # gzip/deflate/br 本身可解码；叠加编码无法逐层封顶解压，仍然拒绝。
            {
                "status": 200,
                "headers": {
                    "content-type": "text/html",
                    "content-encoding": "gzip, gzip",
                },
                "body": gzip.compress(gzip.compress(b"compressed")),
            },
            "CONTENT_ENCODING_NOT_ALLOWED",
        ),
    ],
)
def test_safe_fetcher_rejects_wrong_content_or_large_response(
    response: dict[str, object],
    expected_code: str,
) -> None:
    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            int(response["status"]),
            headers=response["headers"],
            content=response["body"],
            request=request,
        )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await WebPageFetcher(
                client,
                resolver=resolver,
                max_response_bytes=32,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == expected_code


@pytest.mark.parametrize("status", [403, 503])
def test_web_fetcher_returns_http_state_for_caller_policy(
    status: int,
) -> None:
    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, request=request)

    async def exercise() -> WebFetchResponse:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            return await WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())

    assert asyncio.run(exercise()).status_code == status


def test_safe_fetcher_stops_an_infinite_redirect_chain() -> None:
    request_count = 0

    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal request_count
        request_count += 1
        return httpx2.Response(
            302,
            headers={"location": "/job/job-123"},
            request=request,
        )

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            await WebPageFetcher(
                client,
                resolver=resolver,
                max_redirects=2,
                domain_minimum_interval_seconds=0,
            ).fetch(_request())

    with pytest.raises(WebFetchError) as caught:
        asyncio.run(exercise())
    assert caught.value.code == "TOO_MANY_REDIRECTS"
    assert request_count == 3


def test_safe_fetcher_enforces_per_domain_concurrency() -> None:
    async def exercise() -> tuple[int, int]:
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        request_count = 0
        active_requests = 0
        peak_requests = 0

        async def resolver(_host: str, _port: int) -> tuple[str, ...]:
            return (PUBLIC_IP,)

        async def handler(request: httpx2.Request) -> httpx2.Response:
            nonlocal request_count, active_requests, peak_requests
            request_count += 1
            active_requests += 1
            peak_requests = max(peak_requests, active_requests)
            try:
                if request_count == 1:
                    first_started.set()
                    await release_first.wait()
                return httpx2.Response(
                    200,
                    headers={"content-type": "text/html"},
                    content=b"<html>open</html>",
                    request=request,
                )
            finally:
                active_requests -= 1

        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            fetcher = WebPageFetcher(
                client,
                resolver=resolver,
                domain_concurrency=1,
                domain_minimum_interval_seconds=0,
            )
            first = asyncio.create_task(fetcher.fetch(_request()))
            await asyncio.wait_for(first_started.wait(), timeout=1)
            second = asyncio.create_task(fetcher.fetch(_request()))
            await asyncio.sleep(0)
            assert request_count == 1
            release_first.set()
            await asyncio.gather(first, second)
        return request_count, peak_requests

    assert asyncio.run(exercise()) == (2, 1)


def test_safe_fetcher_429_starts_host_cooldown_without_status_observation() -> None:
    request_count = 0

    async def resolver(_host: str, _port: int) -> tuple[str, ...]:
        return (PUBLIC_IP,)

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal request_count
        request_count += 1
        return httpx2.Response(
            429,
            headers={"retry-after": "300"},
            request=request,
        )

    async def exercise() -> tuple[int, str]:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            fetcher = WebPageFetcher(
                client,
                resolver=resolver,
                domain_minimum_interval_seconds=0,
            )
            first = await fetcher.fetch(_request())
            with pytest.raises(WebFetchError) as caught:
                await fetcher.fetch(_request())
            return first.status_code, caught.value.code

    assert asyncio.run(exercise()) == (429, "SOURCE_COOLDOWN")
    assert request_count == 1


def test_status_refresh_policy_rejects_invalid_intervals() -> None:
    with pytest.raises(ValueError, match="正数"):
        StatusRefreshPolicy(active_interval=timedelta(0))
    with pytest.raises(ValueError, match="至少为 1"):
        StatusRefreshPolicy(confirmation_count=0)


@pytest.mark.parametrize(
    ("status", "interval"),
    [
        ("active", timedelta(hours=24)),
        ("unknown", timedelta(hours=6)),
        ("closed", timedelta(days=7)),
    ],
)
def test_status_refresh_jitter_never_schedules_beyond_the_evidence_sla(
    status: str,
    interval: timedelta,
) -> None:
    scheduled = StatusRefreshPolicy().next_refresh_at(
        status,  # type: ignore[arg-type]
        now=NOW,
        jitter_key=f"posting-{status}",
    )

    assert NOW + interval * 0.9 <= scheduled <= NOW + interval

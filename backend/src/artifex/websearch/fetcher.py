"""Shared bounded HTML fetcher used by WebSearch and backend workflows."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from hashlib import sha256
import ipaddress
import json
from time import monotonic
from typing import Any, Protocol
from urllib.parse import SplitResult, urljoin, urlsplit
import zlib

import httpx2

from artifex.websearch.encoding import decode_http_body
from artifex.websearch.models import (
    SSRFBlockedError,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
)
from artifex.websearch.security import (
    DEFAULT_FAKE_IP_CIDRS,
    normalize_http_url,
    parse_fake_ip_cidrs,
    resolve_all_public_ips,
)


_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_HTML_MEDIA_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_JSON_MEDIA_TYPES = frozenset({"application/json", "text/json"})
_XML_MEDIA_TYPES = frozenset({"application/xml", "text/xml"})
_DOH_URL = "https://cloudflare-dns.com/dns-query"
_DOH_RECORD_TYPES = ("A", "AAAA")
_DOH_ADDRESS_TYPES = frozenset({1, 28})
_FORBIDDEN_REQUEST_HEADERS = (
    "cookie",
    "authorization",
    "proxy-authorization",
    "referer",
)


def _load_bounded_brotli() -> Any | None:
    """只在 brotli 绑定支持按字节封顶输出时启用 br。

    CDN 常常无视 Accept-Encoding 直接回 br；但 brotli 单条指令就能展开 16 MiB，
    没有 ``output_buffer_limit``（google brotli>=1.2）的绑定无法阻止解压炸弹，
    这种环境下宁可不声明 br，让服务端回退到 gzip 或明文。
    """

    try:
        import brotli
    except ImportError:
        return None
    decompressor = brotli.Decompressor()
    if not hasattr(decompressor, "can_accept_more_data"):
        return None
    try:
        decompressor.process(b"", output_buffer_limit=1)
    except TypeError:
        return None
    return brotli


_BROTLI = _load_bounded_brotli()
# 只声明本进程真正能按字节封顶解码的编码；解码失败的库异常统一映射成 WebFetchError。
_SUPPORTED_CONTENT_ENCODINGS: tuple[str, ...] = ("gzip", "deflate") + (
    ("br",) if _BROTLI is not None else ()
)
_ACCEPT_ENCODING = ", ".join(_SUPPORTED_CONTENT_ENCODINGS)
_DECODING_ERRORS: tuple[type[Exception], ...] = (
    (zlib.error,) if _BROTLI is None else (zlib.error, _BROTLI.error)
)

AddressResolver = Callable[[str, int], Awaitable[tuple[str, ...]]]
DestinationValidator = Callable[[str], None]


class DnsOverHttpsResolver:
    """Resolve source hosts without relying on a proxy's fake-IP DNS answer."""

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        resolver_url: str = _DOH_URL,
        timeout_seconds: float = 10.0,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("DoH timeout must be positive")
        self._client = client
        self._resolver_url = resolver_url
        self._timeout_seconds = timeout_seconds

    async def __call__(self, host: str, _port: int) -> tuple[str, ...]:
        addresses: list[str] = []
        for record_type in _DOH_RECORD_TYPES:
            try:
                response = await self._client.get(
                    self._resolver_url,
                    params={"name": host, "type": record_type},
                    headers={"accept": "application/dns-json"},
                    timeout=self._timeout_seconds,
                )
            except httpx2.TimeoutException as error:
                raise WebFetchError(
                    "public DNS resolution timed out",
                    code="DOH_RESOLUTION_TIMEOUT",
                    retryable=True,
                ) from error
            except httpx2.RequestError as error:
                raise WebFetchError(
                    f"public DNS resolution failed: {type(error).__name__}",
                    code="DOH_RESOLUTION_FAILED",
                    retryable=True,
                ) from error
            if response.status_code != 200:
                raise WebFetchError(
                    f"public DNS returned HTTP {response.status_code}",
                    code="DOH_HTTP_ERROR",
                    retryable=True,
                    status_code=response.status_code,
                )
            try:
                payload = response.json()
            except ValueError as error:
                raise WebFetchError(
                    "public DNS returned invalid JSON",
                    code="DOH_RESPONSE_INVALID",
                    retryable=True,
                ) from error
            if not isinstance(payload, dict):
                raise WebFetchError(
                    "public DNS returned an invalid response",
                    code="DOH_RESPONSE_INVALID",
                    retryable=True,
                )
            status = payload.get("Status")
            if status == 3:
                continue
            if status != 0:
                raise WebFetchError(
                    f"public DNS returned status {status}",
                    code="DOH_DNS_ERROR",
                    retryable=True,
                )
            answers = payload.get("Answer", [])
            if not isinstance(answers, list):
                raise WebFetchError(
                    "public DNS returned an invalid Answer",
                    code="DOH_RESPONSE_INVALID",
                    retryable=True,
                )
            for answer in answers:
                if (
                    not isinstance(answer, dict)
                    or answer.get("type") not in _DOH_ADDRESS_TYPES
                ):
                    continue
                try:
                    address = ipaddress.ip_address(str(answer.get("data", "")))
                except ValueError:
                    continue
                addresses.append(str(address))
        return tuple(dict.fromkeys(addresses))


class _DomainGate:
    def __init__(self, concurrency: int, minimum_interval_seconds: float) -> None:
        self._semaphore = asyncio.Semaphore(concurrency)
        self._lock = asyncio.Lock()
        self._minimum_interval_seconds = minimum_interval_seconds
        self._next_request_at = 0.0
        self._cooldown_until = 0.0

    @asynccontextmanager
    async def reserve(self) -> Any:
        async with self._semaphore:
            async with self._lock:
                now = monotonic()
                if self._cooldown_until > now:
                    raise WebFetchError(
                        "source is in a rate-limit cooldown",
                        code="SOURCE_COOLDOWN",
                        retryable=True,
                        status_code=429,
                    )
                delay = self._next_request_at - now
                if delay > 0:
                    await asyncio.sleep(delay)
                self._next_request_at = monotonic() + self._minimum_interval_seconds
            yield

    def cool_down(self, seconds: float) -> None:
        self._cooldown_until = max(
            self._cooldown_until,
            monotonic() + seconds,
        )


class WebPageFetcher:
    """Fetch raw public HTML once with bounded I/O and redirect revalidation."""

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        resolver: AddressResolver | None = None,
        connect_timeout_seconds: float = 5.0,
        read_timeout_seconds: float = 20.0,
        total_timeout_seconds: float = 20.0,
        max_redirects: int = 5,
        max_response_bytes: int = 10 * 1024 * 1024,
        domain_concurrency: int = 2,
        domain_minimum_interval_seconds: float = 0.0,
        allow_fake_ip_proxy: bool = False,
        fake_ip_cidrs: tuple[str, ...] = DEFAULT_FAKE_IP_CIDRS,
    ) -> None:
        if connect_timeout_seconds <= 0 or read_timeout_seconds <= 0:
            raise ValueError("web fetch connect/read timeouts must be positive")
        if total_timeout_seconds < max(
            connect_timeout_seconds,
            read_timeout_seconds,
        ):
            raise ValueError("web fetch total timeout is too small")
        if max_redirects < 0 or max_response_bytes < 1:
            raise ValueError("web fetch redirect/response limits are invalid")
        if domain_concurrency < 1 or domain_minimum_interval_seconds < 0:
            raise ValueError("web fetch domain limits are invalid")
        self._client = client
        self._resolver = resolver
        self._timeout = httpx2.Timeout(
            connect=connect_timeout_seconds,
            read=read_timeout_seconds,
            write=read_timeout_seconds,
            pool=connect_timeout_seconds,
        )
        self._total_timeout_seconds = total_timeout_seconds
        self._max_redirects = max_redirects
        self._max_response_bytes = max_response_bytes
        self._domain_concurrency = domain_concurrency
        self._domain_minimum_interval_seconds = domain_minimum_interval_seconds
        self._allow_fake_ip_proxy = allow_fake_ip_proxy
        self._fake_ip_networks = parse_fake_ip_cidrs(fake_ip_cidrs)
        self._domain_gates: dict[str, _DomainGate] = {}

    async def fetch(
        self,
        request: WebFetchRequest,
        *,
        validate_destination: DestinationValidator | None = None,
    ) -> WebFetchResponse:
        requested_url = normalize_http_url(request.url)
        current_url = requested_url
        current_method = request.method
        current_body = request.body
        redirect_chain: list[str] = []
        headers = {
            "Accept": _accept_header(request.accepted_content_kinds),
            "Accept-Encoding": _ACCEPT_ENCODING,
            "User-Agent": "ARTIFEX-WebSearch/1.0",
        }
        if request.etag:
            headers["If-None-Match"] = request.etag
        if request.last_modified:
            headers["If-Modified-Since"] = request.last_modified
        max_redirects = (
            self._max_redirects
            if request.max_redirects is None
            else request.max_redirects
        )
        max_response_bytes = (
            self._max_response_bytes
            if request.max_response_bytes is None
            else request.max_response_bytes
        )
        total_timeout_seconds = (
            self._total_timeout_seconds
            if request.total_timeout_seconds is None
            else request.total_timeout_seconds
        )

        try:
            async with asyncio.timeout(total_timeout_seconds):
                while True:
                    await self._validate_destination(
                        current_url,
                        allowed_ports=request.allowed_ports,
                        validate_destination=validate_destination,
                    )
                    async with self.reserve_domain(current_url):
                        response = await self._request_once(
                            current_url,
                            method=current_method,
                            body=current_body,
                            body_encoding=request.body_encoding,
                            referer=request.referer,
                            headers=headers,
                            redirect_chain=tuple(redirect_chain),
                            max_response_bytes=max_response_bytes,
                            accepted_content_kinds=request.accepted_content_kinds,
                        )
                    # Resolve again after the response so a changed private answer
                    # cannot silently become accepted for the next redirect/request.
                    await self._validate_destination(
                        current_url,
                        allowed_ports=request.allowed_ports,
                        validate_destination=validate_destination,
                    )

                    if response.status_code not in _REDIRECT_STATUSES:
                        return WebFetchResponse(
                            requested_url=requested_url,
                            final_url=current_url,
                            fetched_at=response.fetched_at,
                            status_code=response.status_code,
                            content_type=response.content_type,
                            headers=response.headers,
                            content=response.content,
                            content_digest=response.content_digest,
                            etag=response.etag,
                            last_modified=response.last_modified,
                            redirect_chain=tuple(redirect_chain),
                            outcome=response.outcome,
                        )

                    location = response.headers.get("location")
                    if not location:
                        raise WebFetchError(
                            "web redirect has no Location header",
                            code="REDIRECT_LOCATION_MISSING",
                            status_code=response.status_code,
                        )
                    if len(redirect_chain) >= max_redirects:
                        raise WebFetchError(
                            "web fetch exceeded the redirect limit",
                            code="TOO_MANY_REDIRECTS",
                            status_code=response.status_code,
                        )
                    redirected_url = normalize_http_url(urljoin(current_url, location))
                    if not request.allow_cross_origin_redirects and _origin(
                        current_url
                    ) != _origin(redirected_url):
                        raise WebFetchError(
                            "cross-origin redirect requires explicit opt-in",
                            code="CROSS_ORIGIN_REDIRECT",
                            status_code=response.status_code,
                            redirect_url=redirected_url,
                        )
                    redirect_chain.append(current_url)
                    if _origin(current_url) != _origin(redirected_url):
                        headers.pop("If-None-Match", None)
                        headers.pop("If-Modified-Since", None)
                    if current_method == "POST" and response.status_code in {
                        301,
                        302,
                        303,
                    }:
                        current_method = "GET"
                        current_body = None
                    current_url = redirected_url
        except TimeoutError as error:
            raise WebFetchError(
                "web fetch exceeded its total timeout",
                code="FETCH_TOTAL_TIMEOUT",
                retryable=True,
            ) from error
        except httpx2.TimeoutException as error:
            raise WebFetchError(
                "web fetch timed out",
                code="FETCH_TIMEOUT",
                retryable=True,
            ) from error
        except httpx2.RequestError as error:
            raise WebFetchError(
                f"web fetch request failed: {type(error).__name__}",
                code="FETCH_NETWORK_ERROR",
                retryable=True,
            ) from error

    @asynccontextmanager
    async def reserve_domain(self, url: str) -> Any:
        """Share one per-domain concurrency/rate-limit gate across fetch modes."""

        async with self._domain_gate(url).reserve():
            yield

    def cool_down_domain(self, url: str, retry_after: str | None = None) -> None:
        """Block new requests to one domain after an observed HTTP 429."""

        self._domain_gate(url).cool_down(_retry_after_seconds(retry_after))

    def _domain_gate(self, url: str) -> _DomainGate:
        normalized = normalize_http_url(url)
        host = urlsplit(normalized).hostname or ""
        return self._domain_gates.setdefault(
            host,
            _DomainGate(
                self._domain_concurrency,
                self._domain_minimum_interval_seconds,
            ),
        )

    async def _request_once(
        self,
        url: str,
        *,
        method: str,
        body: dict[str, object] | None,
        body_encoding: str,
        referer: str | None,
        headers: dict[str, str],
        redirect_chain: tuple[str, ...],
        max_response_bytes: int,
        accepted_content_kinds: frozenset[str],
    ) -> WebFetchResponse:
        request_options: dict[str, object] = {
            "headers": headers,
            "timeout": self._timeout,
        }
        if method == "POST" and body is not None:
            request_options["json" if body_encoding == "json" else "data"] = body
        outbound = self._client.build_request(method, url, **request_options)
        for header in _FORBIDDEN_REQUEST_HEADERS:
            outbound.headers.pop(header, None)
        if (
            referer is not None
            and method == "POST"
            and _origin(url) == _origin(referer)
        ):
            outbound.headers["Referer"] = referer
        response = await self._client.send(
            outbound,
            stream=True,
            auth=None,
            follow_redirects=False,
        )
        try:
            status = response.status_code
            selected_headers = {
                key.lower(): value
                for key, value in response.headers.items()
                if key.lower()
                in {
                    "content-encoding",
                    "content-length",
                    "content-type",
                    "etag",
                    "last-modified",
                    "location",
                    "retry-after",
                }
            }
            if status in _REDIRECT_STATUSES or status == 304:
                content = b""
            else:
                decoder = _content_decoder(
                    selected_headers.get("content-encoding"),
                    status_code=status,
                )
                content = await _read_bounded_stream(
                    response,
                    max_bytes=max_response_bytes,
                    decoder=decoder,
                )
            content_type = _media_type(selected_headers.get("content-type"))
            if content:
                sample = _decode_content(content, selected_headers.get("content-type"))
                if not _matches_content_kind(
                    content_type,
                    sample,
                    accepted_content_kinds=accepted_content_kinds,
                ):
                    raise WebFetchError(
                        "web response content type is not accepted",
                        code="CONTENT_TYPE_NOT_ALLOWED",
                        status_code=status,
                    )
            if status == 429:
                self.cool_down_domain(url, selected_headers.get("retry-after"))
            etag = _bounded_header(selected_headers.get("etag"))
            last_modified = _bounded_header(selected_headers.get("last-modified"))
            if status == 304:
                etag = etag or _bounded_header(headers.get("If-None-Match"))
                last_modified = last_modified or _bounded_header(
                    headers.get("If-Modified-Since")
                )
            return WebFetchResponse(
                requested_url=url,
                final_url=url,
                fetched_at=datetime.now(UTC),
                status_code=status,
                content_type=content_type or None,
                headers=selected_headers,
                content=content,
                content_digest=f"sha256:{sha256(content).hexdigest()}",
                etag=etag,
                last_modified=last_modified,
                redirect_chain=redirect_chain,
                outcome=(
                    "not_modified"
                    if status == 304
                    else "success"
                    if 200 <= status <= 299
                    else "http_state"
                ),
            )
        finally:
            await response.aclose()
            self._client.cookies.clear()

    async def _validate_destination(
        self,
        url: str,
        *,
        allowed_ports: frozenset[int] | None,
        validate_destination: DestinationValidator | None,
    ) -> None:
        if validate_destination is not None:
            validate_destination(url)
        parsed = urlsplit(url)
        host = parsed.hostname
        if host is None:  # pragma: no cover - normalize_http_url invariant
            raise WebFetchError("web URL has no host", code="URL_HOST_MISSING")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if allowed_ports is not None and port not in allowed_ports:
            raise WebFetchError(
                "web URL uses a disallowed port",
                code="URL_PORT_NOT_ALLOWED",
            )
        try:
            if self._resolver is None:
                resolved = await asyncio.to_thread(
                    resolve_all_public_ips,
                    host,
                    allow_fake_ip_proxy=self._allow_fake_ip_proxy,
                    fake_ip_cidrs=tuple(
                        str(network) for network in self._fake_ip_networks
                    ),
                )
                addresses = tuple(str(address) for address in resolved)
            else:
                addresses = await self._resolver(host, port)
        except (SSRFBlockedError, WebFetchError):
            raise
        except OSError as error:
            raise WebFetchError(
                "web host resolution failed",
                code="DNS_RESOLUTION_FAILED",
                retryable=True,
            ) from error
        if not addresses:
            raise WebFetchError(
                "web host resolved to no address",
                code="DNS_NO_ADDRESS",
                retryable=True,
            )
        for value in addresses:
            _require_allowed_address(
                value,
                allow_fake_ip_proxy=self._allow_fake_ip_proxy,
                fake_ip_networks=self._fake_ip_networks,
            )


class _DecodedTooLargeError(Exception):
    """解压输出超过剩余预算；由读取循环翻译成 RESPONSE_TOO_LARGE。"""


class _BoundedDecoder(Protocol):
    """按 Content-Encoding 逐块解码，且每次调用的输出不超过 ``limit`` 字节。"""

    def decode(self, data: bytes, *, limit: int) -> bytes: ...

    def flush(self, *, limit: int) -> bytes: ...


class _IdentityDecoder:
    def decode(self, data: bytes, *, limit: int) -> bytes:
        return data

    def flush(self, *, limit: int) -> bytes:
        return b""


class _ZlibDecoder:
    """gzip / zlib 包装 deflate / 原始 deflate 的封顶解码器。

    zlib 的 ``max_length`` 是硬上限：超出部分留在 ``unconsumed_tail`` 里不会展开，
    因此一个 64 KiB 的压缩块最多只会产出 ``limit`` 字节，而不是 1032 倍。
    """

    def __init__(self, wbits: int) -> None:
        self._decompressor = zlib.decompressobj(wbits)

    def decode(self, data: bytes, *, limit: int) -> bytes:
        chunks: list[bytes] = []
        produced = 0
        pending = data
        while pending:
            budget = limit - produced
            if budget <= 0:
                raise _DecodedTooLargeError
            chunk = self._decompressor.decompress(pending, budget)
            chunks.append(chunk)
            produced += len(chunk)
            pending = self._decompressor.unconsumed_tail
        return b"".join(chunks)

    def flush(self, *, limit: int) -> bytes:
        tail = self._decompressor.flush()
        if len(tail) > limit:
            raise _DecodedTooLargeError
        return tail


class _DeflateDecoder:
    """HTTP deflate 既可能是 zlib 包装也可能是原始 deflate，首块失败时切换。"""

    def __init__(self) -> None:
        self._decoder = _ZlibDecoder(zlib.MAX_WBITS)
        self._first_chunk = True

    def decode(self, data: bytes, *, limit: int) -> bytes:
        if not self._first_chunk:
            return self._decoder.decode(data, limit=limit)
        self._first_chunk = False
        try:
            return self._decoder.decode(data, limit=limit)
        except zlib.error:
            self._decoder = _ZlibDecoder(-zlib.MAX_WBITS)
            return self._decoder.decode(data, limit=limit)

    def flush(self, *, limit: int) -> bytes:
        return self._decoder.flush(limit=limit)


class _BrotliDecoder:
    """基于 ``output_buffer_limit`` 的 br 封顶解码器。

    brotli 的限制是软上限（输出缓冲区按约 32 KiB 步长增长，达到上限后才停止），
    所以每次调用后都要复核已产出字节数；剩余输出留在解码器内部，
    后续用空输入继续排空，直到 ``can_accept_more_data()`` 为真。
    """

    def __init__(self) -> None:
        if _BROTLI is None:  # pragma: no cover - _content_decoder 已按能力过滤
            raise RuntimeError("brotli decoding is not available in this process")
        self._decompressor = _BROTLI.Decompressor()

    def decode(self, data: bytes, *, limit: int) -> bytes:
        chunks: list[bytes] = []
        produced = 0
        pending = data
        while True:
            chunk = self._decompressor.process(
                pending,
                output_buffer_limit=max(limit - produced, 1),
            )
            chunks.append(chunk)
            produced += len(chunk)
            if produced > limit:
                raise _DecodedTooLargeError
            if self._decompressor.can_accept_more_data() or not chunk:
                break
            pending = b""
        return b"".join(chunks)

    def flush(self, *, limit: int) -> bytes:
        return self.decode(b"", limit=limit)


def _content_decoder(
    content_encoding: str | None,
    *,
    status_code: int,
) -> _BoundedDecoder:
    encodings = [
        token.strip().casefold()
        for token in (content_encoding or "").split(",")
        if token.strip() and token.strip().casefold() != "identity"
    ]
    if not encodings:
        return _IdentityDecoder()
    # 叠加编码（如 "gzip, br"）极少见且无法逐层封顶，与不可解码的编码一并拒绝。
    if len(encodings) > 1 or encodings[0] not in _SUPPORTED_CONTENT_ENCODINGS:
        raise WebFetchError(
            "web response used a content encoding this fetcher cannot decode",
            code="CONTENT_ENCODING_NOT_ALLOWED",
            status_code=status_code,
        )
    encoding = encodings[0]
    if encoding == "gzip":
        return _ZlibDecoder(zlib.MAX_WBITS | 16)
    if encoding == "deflate":
        return _DeflateDecoder()
    return _BrotliDecoder()


async def _read_bounded_stream(
    response: httpx2.Response,
    *,
    max_bytes: int,
    decoder: _BoundedDecoder | None = None,
) -> bytes:
    """读取响应体，传输字节数与解压后字节数都不得超过 ``max_bytes``。

    ``Content-Length`` 只是压缩后的长度，仍可作为提前拒绝的下界；真正的上限
    由逐块解码时的输出预算保证，这样压缩比极高的响应也不会在内存里展开。
    """

    too_large = WebFetchError(
        "web response exceeds the size limit",
        code="RESPONSE_TOO_LARGE",
        status_code=response.status_code,
    )
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                raise too_large
        except ValueError:
            pass
    if response.is_stream_consumed:
        # 传输层已经把响应体整体读进内存（例如 MockTransport 预构建的响应），
        # httpx 也已按 Content-Encoding 解码完毕，这里只能按最终长度兜底。
        content = response.content
        if len(content) > max_bytes:
            raise too_large
        return content
    active_decoder: _BoundedDecoder = (
        _IdentityDecoder() if decoder is None else decoder
    )
    chunks: list[bytes] = []
    size = 0
    transferred = 0
    try:
        async for raw_chunk in response.aiter_raw():
            transferred += len(raw_chunk)
            if transferred > max_bytes:
                raise too_large
            decoded = active_decoder.decode(raw_chunk, limit=max_bytes - size)
            size += len(decoded)
            chunks.append(decoded)
        decoded = active_decoder.flush(limit=max_bytes - size)
        size += len(decoded)
        chunks.append(decoded)
    except _DecodedTooLargeError as error:
        raise too_large from error
    except _DECODING_ERRORS as error:
        raise WebFetchError(
            f"web response body could not be decoded: {type(error).__name__}",
            code="CONTENT_DECODING_FAILED",
            status_code=response.status_code,
        ) from error
    return b"".join(chunks)


def _require_allowed_address(
    value: str,
    *,
    allow_fake_ip_proxy: bool,
    fake_ip_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> None:
    try:
        address = ipaddress.ip_address(value)
    except ValueError as error:
        raise WebFetchError(
            "DNS returned an invalid address",
            code="DNS_ADDRESS_INVALID",
        ) from error
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    blocked = bool(
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )
    is_fake_ip = any(
        address.version == network.version and address in network
        for network in fake_ip_networks
    )
    if blocked and not (allow_fake_ip_proxy and is_fake_ip):
        raise WebFetchError(
            "web URL resolves to a non-public address",
            code="SSRF_ADDRESS_BLOCKED",
        )


def _origin(value: str) -> tuple[str, str, int]:
    parsed: SplitResult = urlsplit(value)
    return (
        parsed.scheme,
        (parsed.hostname or "").casefold().removeprefix("www."),
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )


def _media_type(value: str | None) -> str:
    return (value or "").split(";", maxsplit=1)[0].strip().casefold()


def _decode_content(content: bytes, content_type: str | None) -> str:
    return decode_http_body(content, content_type)


def _looks_like_html(value: str) -> bool:
    sample = value[:8_192].casefold()
    return any(marker in sample for marker in ("<html", "<!doctype html", "<body"))


def _accept_header(accepted_content_kinds: frozenset[str]) -> str:
    values: list[str] = []
    if "html" in accepted_content_kinds:
        values.extend(("text/html", "application/xhtml+xml"))
    if "json" in accepted_content_kinds:
        values.extend(("application/json", "text/json;q=0.9"))
    if "xml" in accepted_content_kinds:
        values.extend(("application/xml", "text/xml;q=0.9"))
    if "text" in accepted_content_kinds:
        values.append("text/plain;q=0.8")
    return ",".join(values)


def _matches_content_kind(
    content_type: str,
    value: str,
    *,
    accepted_content_kinds: frozenset[str],
) -> bool:
    if "html" in accepted_content_kinds and (
        content_type in _HTML_MEDIA_TYPES or _looks_like_html(value)
    ):
        return True
    if "json" in accepted_content_kinds and (
        content_type in _JSON_MEDIA_TYPES
        or content_type.endswith("+json")
        or _looks_like_json(value)
    ):
        return True
    if "xml" in accepted_content_kinds and (
        content_type in _XML_MEDIA_TYPES
        or content_type.endswith("+xml")
        or _looks_like_xml(value)
    ):
        return True
    return "text" in accepted_content_kinds and content_type == "text/plain"


def _looks_like_json(value: str) -> bool:
    try:
        json.loads(value)
    except (TypeError, ValueError):
        return False
    return True


def _looks_like_xml(value: str) -> bool:
    sample = value.lstrip()[:8_192].casefold()
    return sample.startswith(("<?xml", "<urlset", "<sitemapindex"))


def _bounded_header(value: str | None, *, limit: int = 512) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned[:limit] or None


def _retry_after_seconds(value: str | None) -> float:
    if value is None:
        return 60.0
    try:
        return min(max(float(value), 1.0), 300.0)
    except ValueError:
        return 60.0


__all__ = ["AddressResolver", "DnsOverHttpsResolver", "WebPageFetcher"]

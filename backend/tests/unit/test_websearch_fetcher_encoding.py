"""WebPageFetcher 对压缩响应体的解码、编码白名单与解压封顶。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import gzip
from hashlib import sha256
import zlib

import httpx2
import pytest

from artifex.websearch import (
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebPageFetcher,
)
from artifex.websearch.fetcher import (
    _ACCEPT_ENCODING,
    _BROTLI,
    _SUPPORTED_CONTENT_ENCODINGS,
)


PUBLIC_IP = "93.184.216.34"
PAGE_URL = "https://jobs.example.com/openings"
HTML_BODY = (
    "<html><body>"
    + "岗位职责：负责构建可靠的人工智能平台并持续优化数据处理流程。" * 400
    + "</body></html>"
).encode("utf-8")


async def _resolver(_host: str, _port: int) -> tuple[str, ...]:
    return (PUBLIC_IP,)


class _ChunkedStream(httpx2.AsyncByteStream):
    """按固定大小分块下发的响应流，走真实的 aiter_raw 读取路径。"""

    def __init__(self, body: bytes, *, chunk_size: int) -> None:
        self._chunks = [
            body[offset : offset + chunk_size]
            for offset in range(0, len(body), chunk_size)
        ] or [b""]

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


def _streamed(
    request: httpx2.Request,
    body: bytes,
    *,
    encoding: str | None = None,
    chunk_size: int = 16 * 1024,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    response_headers = {"content-type": "text/html; charset=utf-8", **(headers or {})}
    if encoding is not None:
        response_headers["content-encoding"] = encoding
    return httpx2.Response(
        200,
        headers=response_headers,
        stream=_ChunkedStream(body, chunk_size=chunk_size),
        request=request,
    )


def _fetch(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    max_response_bytes: int | None = None,
) -> WebFetchResponse:
    async def exercise() -> WebFetchResponse:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            return await WebPageFetcher(
                client,
                resolver=_resolver,
                domain_minimum_interval_seconds=0,
            ).fetch(
                WebFetchRequest(url=PAGE_URL, max_response_bytes=max_response_bytes)
            )

    return asyncio.run(exercise())


def _raw_deflate(body: bytes) -> bytes:
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return compressor.compress(body) + compressor.flush()


def _brotli(body: bytes) -> bytes:
    assert _BROTLI is not None
    return _BROTLI.compress(body)


_BROTLI_REQUIRED = pytest.mark.skipif(_BROTLI is None, reason="brotli 绑定不可用")
_ENCODERS = [
    pytest.param("gzip", gzip.compress, id="gzip"),
    pytest.param("deflate", zlib.compress, id="deflate-zlib"),
    pytest.param("deflate", _raw_deflate, id="deflate-raw"),
    pytest.param("br", _brotli, id="br", marks=_BROTLI_REQUIRED),
]


def test_fetcher_advertises_only_decodable_encodings() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["accept-encoding"] = request.headers["accept-encoding"]
        return _streamed(request, HTML_BODY)

    result = _fetch(handler)

    assert result.content == HTML_BODY
    assert seen["accept-encoding"] == _ACCEPT_ENCODING
    assert _ACCEPT_ENCODING.startswith("gzip, deflate")
    assert ("br" in _SUPPORTED_CONTENT_ENCODINGS) is (_BROTLI is not None)
    assert "zstd" not in _SUPPORTED_CONTENT_ENCODINGS


@pytest.mark.parametrize(("encoding", "encode"), _ENCODERS)
def test_fetcher_decodes_compressed_stream(
    encoding: str,
    encode: Callable[[bytes], bytes],
) -> None:
    compressed = encode(HTML_BODY)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(request, compressed, encoding=encoding, chunk_size=1024)

    result = _fetch(handler)

    assert result.content == HTML_BODY
    assert result.content_type == "text/html"
    assert result.headers["content-encoding"] == encoding
    assert result.content_digest == f"sha256:{sha256(HTML_BODY).hexdigest()}"


@pytest.mark.parametrize(
    ("encoding", "encode"),
    [
        pytest.param("gzip", gzip.compress, id="gzip"),
        pytest.param("deflate", zlib.compress, id="deflate"),
        pytest.param("br", _brotli, id="br", marks=_BROTLI_REQUIRED),
    ],
)
def test_fetcher_caps_the_decoded_size_of_a_compression_bomb(
    encoding: str,
    encode: Callable[[bytes], bytes],
) -> None:
    limit = 256 * 1024
    bomb = encode(b"\0" * (32 * 1024 * 1024))
    # 压缩后远小于上限，只有解压后的字节数才会超限。
    assert len(bomb) < limit

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(request, bomb, encoding=encoding, chunk_size=8 * 1024)

    with pytest.raises(WebFetchError) as caught:
        _fetch(handler, max_response_bytes=limit)

    assert caught.value.code == "RESPONSE_TOO_LARGE"
    assert caught.value.status_code == 200


@pytest.mark.parametrize("encoding", ["zstd", "gzip, br", "x-custom"])
def test_fetcher_rejects_encodings_it_cannot_decode_safely(encoding: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(request, HTML_BODY, encoding=encoding)

    with pytest.raises(WebFetchError) as caught:
        _fetch(handler)

    assert caught.value.code == "CONTENT_ENCODING_NOT_ALLOWED"


def test_fetcher_accepts_pre_read_gzip_body_from_mock_transport() -> None:
    # MockTransport 用 content= 构造的响应在传输层就已读入并由 httpx 解码，
    # 走的是“无流可限”的兜底分支，同样必须接受 gzip。
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "text/html", "content-encoding": "gzip"},
            content=gzip.compress(HTML_BODY),
            request=request,
        )

    result = _fetch(handler)

    assert result.content == HTML_BODY
    with pytest.raises(WebFetchError) as caught:
        _fetch(handler, max_response_bytes=1024)
    assert caught.value.code == "RESPONSE_TOO_LARGE"


def test_fetcher_treats_identity_encoding_header_as_plain_body() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(request, HTML_BODY, encoding="identity")

    result = _fetch(handler)

    assert result.content == HTML_BODY


def test_fetcher_reports_corrupt_compressed_body() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(
            request,
            b"\x1f\x8b\x08\x00garbage-that-is-not-a-gzip-member" * 64,
            encoding="gzip",
        )

    with pytest.raises(WebFetchError) as caught:
        _fetch(handler)

    assert caught.value.code == "CONTENT_DECODING_FAILED"
    assert caught.value.retryable is False


def test_fetcher_keeps_size_limit_for_identity_streams() -> None:
    body = b"<html><body>" + b"x" * (200 * 1024) + b"</body></html>"

    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(request, body, chunk_size=64 * 1024)

    with pytest.raises(WebFetchError) as caught:
        _fetch(handler, max_response_bytes=64 * 1024)

    assert caught.value.code == "RESPONSE_TOO_LARGE"


def test_fetcher_rejects_oversized_content_length_before_reading() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return _streamed(
            request,
            gzip.compress(HTML_BODY),
            encoding="gzip",
            headers={"content-length": str(10 * 1024 * 1024)},
        )

    with pytest.raises(WebFetchError) as caught:
        _fetch(handler, max_response_bytes=1024 * 1024)

    assert caught.value.code == "RESPONSE_TOO_LARGE"

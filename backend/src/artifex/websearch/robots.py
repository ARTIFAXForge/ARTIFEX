"""按站点缓存 robots.txt 策略，供所有 HTTP 抓取路径共用。

来源发现（``CrawlExecutor``）此前自带一份 robots 校验，而既有岗位补充检索的主 HTTP
路径没有校验，只有浏览器回退路径经 crawl4ai 校验——方案要求「不得绕过网站反爬」，
所以把策略加载与判定抽到这里：同一个 origin 只抓一次 ``/robots.txt``，判定结果分四种，
由调用方决定是抛错、重试还是记录后跳过。调用方负责先把 URL 归一化/校验到允许域名。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from artifex.websearch.encoding import decode_http_body
from artifex.websearch.models import WebFetchError, WebFetchRequest
from artifex.websearch.service import WebSearchService

USER_AGENT = "ARTIFEX-WebSearch/1.0"


class RobotsVerdict(StrEnum):
    ALLOWED = "allowed"
    # robots.txt 明确不允许该路径
    DISALLOWED = "disallowed"
    # 站点对 robots.txt 本身返回 401/403：按 RobotFileParser 的口径视为全站禁止
    FORBIDDEN = "forbidden"
    # robots.txt 暂时抓不到（可重试的抓取错误），策略未知
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class RobotsPolicy:
    parser: RobotFileParser | None
    forbidden: bool = False
    unavailable: bool = False

    def verdict(self, url: str) -> RobotsVerdict:
        if self.forbidden:
            return RobotsVerdict.FORBIDDEN
        if self.unavailable:
            return RobotsVerdict.UNAVAILABLE
        if self.parser is not None and not self.parser.can_fetch(USER_AGENT, url):
            return RobotsVerdict.DISALLOWED
        return RobotsVerdict.ALLOWED


def origin_of(url: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


class RobotsPolicyCache:
    """按 (origin, allowed_domains) 缓存策略；同一个 executor/worker 生命周期内只抓一次。"""

    def __init__(self, web_search: WebSearchService) -> None:
        self._web_search = web_search
        self._policies: dict[tuple[str, tuple[str, ...]], RobotsPolicy] = {}

    async def policy_for(
        self,
        url: str,
        *,
        allowed_domains: tuple[str, ...],
    ) -> RobotsPolicy:
        origin = origin_of(url)
        cache_key = (origin, allowed_domains)
        cached = self._policies.get(cache_key)
        if cached is not None:
            return cached
        policy = await self._load(origin, allowed_domains=allowed_domains)
        # 暂时抓不到的不缓存，下一次调用会再试
        if not policy.unavailable:
            self._policies[cache_key] = policy
        return policy

    async def verdict(
        self,
        url: str,
        *,
        allowed_domains: tuple[str, ...],
    ) -> RobotsVerdict:
        policy = await self.policy_for(url, allowed_domains=allowed_domains)
        return policy.verdict(url)

    async def _load(
        self,
        origin: str,
        *,
        allowed_domains: tuple[str, ...],
    ) -> RobotsPolicy:
        robots_url = f"{origin}/robots.txt"
        try:
            response = await self._web_search.fetch_page(
                WebFetchRequest(
                    url=robots_url,
                    allowed_ports=frozenset({80, 443}),
                    max_redirects=3,
                    max_response_bytes=512_000,
                    total_timeout_seconds=10,
                    accepted_content_kinds=frozenset({"text"}),
                ),
                allowed_domains=allowed_domains,
            )
        except WebFetchError as error:
            if error.retryable:
                return RobotsPolicy(parser=None, unavailable=True)
            return RobotsPolicy(parser=None)
        if response.status_code in {401, 403}:
            return RobotsPolicy(parser=None, forbidden=True)
        if 200 <= response.status_code < 300:
            parser = RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(
                decode_http_body(response.content, response.content_type).splitlines()
            )
            return RobotsPolicy(parser=parser)
        return RobotsPolicy(parser=None)


__all__ = [
    "USER_AGENT",
    "RobotsPolicy",
    "RobotsPolicyCache",
    "RobotsVerdict",
    "origin_of",
]

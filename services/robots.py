"""Async robots.txt fetcher and parser with SSRF validation and in-memory caching."""

from __future__ import annotations

import logging
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from utils.security import SSRFError, validate_url_safe

logger = logging.getLogger("masaru.services.robots")


class RobotsService:
    """Fetches and caches robots.txt rules per origin."""

    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 15.0,
        cache_ttl_seconds: float = 3600.0,
        http_client: httpx.AsyncClient | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.cache_ttl_seconds = cache_ttl_seconds
        self._http_client = http_client
        self._resolve_dns = resolve_dns
        self._cache: dict[str, tuple[float, RobotFileParser, list[str]]] = {}

    async def _fetch_robots(self, origin: str) -> tuple[RobotFileParser, list[str]]:
        robots_url = urljoin(origin.rstrip("/") + "/", "robots.txt")
        parser = RobotFileParser()
        parser.set_url(robots_url)
        sitemaps: list[str] = []

        try:
            await validate_url_safe(
                robots_url,
                block_shopify_sensitive_paths=False,
                resolve_dns=self._resolve_dns,
            )
        except SSRFError:
            raise

        close_client = False
        client = self._http_client
        if client is None:
            client = httpx.AsyncClient(
                timeout=self.timeout,
                headers={"User-Agent": self.user_agent},
                follow_redirects=False,
            )
            close_client = True

        try:
            resp = await client.get(robots_url)
            if resp.status_code == 200:
                lines = resp.text.splitlines()
                parser.parse(lines)
                for line in lines:
                    stripped = line.strip()
                    if stripped.lower().startswith("sitemap:"):
                        sm_url = stripped.split(":", 1)[1].strip()
                        if sm_url.startswith(("http://", "https://")):
                            sitemaps.append(sm_url)
            else:
                parser.allow_all = True
        except Exception as exc:
            logger.warning("Failed to fetch robots.txt from %s: %s", robots_url, exc)
            parser.allow_all = True
        finally:
            if close_client:
                await client.aclose()

        return parser, sitemaps

    async def get_rules(self, url: str) -> tuple[RobotFileParser, list[str]]:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        cached = self._cache.get(origin)
        now = time.monotonic()
        if cached and (now - cached[0]) < self.cache_ttl_seconds:
            return cached[1], cached[2]

        parser, sitemaps = await self._fetch_robots(origin)
        self._cache[origin] = (now, parser, sitemaps)
        return parser, sitemaps

    async def is_allowed(self, url: str) -> bool:
        parser, _ = await self.get_rules(url)
        return bool(parser.can_fetch(self.user_agent, url))

    async def discover_sitemaps(self, base_url: str) -> list[str]:
        _, sitemaps = await self.get_rules(base_url)
        default_sm = urljoin(base_url.rstrip("/") + "/", "sitemap.xml")
        if default_sm not in sitemaps:
            sitemaps.append(default_sm)
        return sitemaps

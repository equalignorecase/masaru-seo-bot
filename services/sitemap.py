"""Async Sitemap & Nested Sitemap Index parser (Shopify product/collection/blog/page compatible)."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from utils.security import validate_url_safe
from utils.validators import classify_shopify_page_type, extract_domain, normalize_url

logger = logging.getLogger("masaru.services.sitemap")


class SitemapService:
    """Discovers URLs from sitemap.xml and nested sitemap indexes safely."""

    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 20.0,
        max_urls: int = 500,
        max_nested_sitemaps: int = 20,
        http_client: httpx.AsyncClient | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_urls = max_urls
        self.max_nested_sitemaps = max_nested_sitemaps
        self._http_client = http_client
        self._resolve_dns = resolve_dns

    @staticmethod
    def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[str]]:
        """Parse XML and return (child_sitemaps, page_urls)."""
        soup = BeautifulSoup(xml_text, "xml")
        child_sitemaps: list[str] = []
        page_urls: list[str] = []

        for sm in soup.find_all("sitemap"):
            loc = sm.find("loc")
            if loc and loc.text.strip():
                child_sitemaps.append(loc.text.strip())

        for url_tag in soup.find_all("url"):
            loc = url_tag.find("loc")
            if loc and loc.text.strip():
                page_urls.append(loc.text.strip())

        return child_sitemaps, page_urls

    async def discover_urls(
        self,
        sitemap_urls: list[str],
        *,
        allowed_domain: str,
    ) -> dict[str, Any]:
        """Recursively fetch sitemaps within allowed_domain and classify discovered URLs."""
        queue = list(dict.fromkeys(sitemap_urls))
        visited_sitemaps: set[str] = set()
        discovered_urls: list[str] = []
        seen_urls: set[str] = set()
        errors: list[str] = []

        close_client = False
        client = self._http_client
        if client is None:
            client = httpx.AsyncClient(
                timeout=self.timeout,
                headers={"User-Agent": self.user_agent},
                follow_redirects=True,
            )
            close_client = True

        try:
            while queue and len(visited_sitemaps) < self.max_nested_sitemaps and len(discovered_urls) < self.max_urls:
                sm_url = queue.pop(0)
                if sm_url in visited_sitemaps:
                    continue
                visited_sitemaps.add(sm_url)

                try:
                    await validate_url_safe(
                        sm_url,
                        allowed_domains=[allowed_domain],
                        block_shopify_sensitive_paths=False,
                        resolve_dns=self._resolve_dns,
                    )
                    resp = await client.get(sm_url)
                    if resp.status_code != 200:
                        errors.append(f"HTTP {resp.status_code} on {sm_url}")
                        continue
                    children, urls = self.parse_sitemap_xml(resp.text)
                    for child in children:
                        if child not in visited_sitemaps:
                            queue.append(child)
                    for u in urls:
                        if len(discovered_urls) >= self.max_urls:
                            break
                        try:
                            if extract_domain(u).removeprefix("www.") != extract_domain(allowed_domain).removeprefix("www."):
                                continue
                            norm = normalize_url(u)
                        except ValueError:
                            continue
                        if norm not in seen_urls:
                            seen_urls.add(norm)
                            discovered_urls.append(norm)
                except Exception as exc:
                    errors.append(f"{sm_url}: {exc}")
                    logger.warning("Sitemap fetch error for %s: %s", sm_url, exc)
        finally:
            if close_client:
                await client.aclose()

        by_type: dict[str, int] = {}
        for u in discovered_urls:
            pt = classify_shopify_page_type(u)
            by_type[pt] = by_type.get(pt, 0) + 1

        return {
            "sitemaps_checked": len(visited_sitemaps),
            "urls": discovered_urls,
            "by_page_type": by_type,
            "errors": errors,
        }

    @staticmethod
    def prioritize_urls(urls: list[str], *, limit: int = 50) -> list[str]:
        """Prioritize Homepage -> Collections -> Products -> Blogs/Pages."""
        rank_map = {"homepage": 0, "collection": 1, "product": 2, "blog": 3, "page": 4, "other": 5}
        ordered = sorted(
            urls,
            key=lambda u: (rank_map.get(classify_shopify_page_type(u), 9), len(urlparse(u).path)),
        )
        return ordered[:limit]

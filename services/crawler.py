"""SSRF-safe async HTML Technical SEO Crawler for public webpages only."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import Settings
from services.robots import RobotsService
from utils.rate_limiter import AsyncRateLimiter
from utils.security import SSRFError, validate_url_safe
from utils.validators import (
    classify_shopify_page_type,
    extract_domain,
    is_same_domain,
    normalize_url,
    resolve_relative_url,
    sanitize_untrusted_text,
)

logger = logging.getLogger("masaru.services.crawler")

MAX_REDIRECT_HOPS = 6


class CrawlerService:
    """Lightweight async HTML crawler with SSRF protection, robots.txt, and rate limiting."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self.settings = settings
        self._http_client = http_client
        self._resolve_dns = resolve_dns
        self._rate_limiter = AsyncRateLimiter(min_interval_seconds=settings.crawler_delay_seconds)
        self._semaphore = asyncio.Semaphore(settings.crawler_concurrency)
        self.robots = RobotsService(
            user_agent=settings.crawler_user_agent,
            timeout=float(settings.crawler_request_timeout),
            http_client=http_client,
            resolve_dns=resolve_dns,
        )

    async def _fetch_with_safe_redirects(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        allowed_domains: list[str] | None,
    ) -> tuple[int, str, list[dict[str, Any]], dict[str, str], str]:
        """Manually follow redirects while validating SSRF & allowlist on every hop."""
        current_url = url
        redirect_chain: list[dict[str, Any]] = []

        for _ in range(MAX_REDIRECT_HOPS + 1):
            await validate_url_safe(
                current_url,
                allowed_domains=allowed_domains,
                block_shopify_sensitive_paths=True,
                resolve_dns=self._resolve_dns,
            )
            await self._rate_limiter.acquire()

            resp = await client.get(current_url)
            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    await asyncio.sleep(min(int(retry_after), 10))

            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                next_url = urljoin(current_url, resp.headers["location"])
                redirect_chain.append(
                    {"from": current_url, "to": next_url, "status": resp.status_code}
                )
                current_url = next_url
                continue

            raw_bytes = resp.content[: self.settings.crawler_max_response_bytes]
            encoding = resp.encoding or "utf-8"
            html_text = raw_bytes.decode(encoding, errors="replace")
            headers_lower = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status_code, current_url, redirect_chain, headers_lower, html_text

        raise SSRFError(f"Exceeded maximum redirect hops ({MAX_REDIRECT_HOPS}) for {url}")

    @staticmethod
    def parse_html(
        html: str,
        *,
        final_url: str,
        http_status: int,
        redirect_chain: list[dict[str, Any]],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        """Extract on-page SEO signals from public HTML."""
        soup = BeautifulSoup(html, "lxml")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else ""

        meta_desc_tag = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "description"})
        meta_description = str(meta_desc_tag.get("content", "")).strip() if meta_desc_tag else ""

        meta_robots_tag = soup.find("meta", attrs={"name": lambda v: v and v.lower() == "robots"})
        meta_robots = str(meta_robots_tag.get("content", "")).strip() if meta_robots_tag else ""
        x_robots_tag = headers.get("x-robots-tag", "")

        canonical_tag = soup.find("link", attrs={"rel": lambda v: v and "canonical" in [r.lower() for r in (v if isinstance(v, list) else [v])]})
        canonical_url = str(canonical_tag.get("href", "")).strip() if canonical_tag else ""

        headings: dict[str, list[str]] = {}
        for level in ("h1", "h2", "h3", "h4", "h5", "h6"):
            found = [h.get_text(" ", strip=True) for h in soup.find_all(level)]
            headings[level] = [t for t in found if t][:20]

        open_graph: dict[str, str] = {}
        for meta in soup.find_all("meta"):
            prop = str(meta.get("property", "")).lower()
            if prop.startswith("og:"):
                open_graph[prop] = str(meta.get("content", "")).strip()

        images = soup.find_all("img")
        images_total = len(images)
        images_missing_alt = sum(1 for img in images if not str(img.get("alt", "")).strip())

        base_domain = extract_domain(final_url)
        internal_links: list[str] = []
        external_links: list[str] = []
        for a_tag in soup.find_all("a", href=True):
            resolved = resolve_relative_url(final_url, str(a_tag["href"]))
            if not resolved:
                continue
            if is_same_domain(resolved, base_domain):
                internal_links.append(resolved)
            else:
                external_links.append(resolved)

        json_ld_objects: list[Any] = []
        json_ld_types: list[str] = []
        json_ld_errors: list[str] = []
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            raw_json = script.string or script.get_text()
            if not raw_json or not raw_json.strip():
                continue
            try:
                parsed_ld = json.loads(raw_json)
                json_ld_objects.append(parsed_ld)
                items = parsed_ld if isinstance(parsed_ld, list) else [parsed_ld]
                for obj in items:
                    if isinstance(obj, dict) and obj.get("@type"):
                        t = obj["@type"]
                        if isinstance(t, list):
                            json_ld_types.extend(str(x) for x in t)
                        else:
                            json_ld_types.append(str(t))
            except json.JSONDecodeError as exc:
                json_ld_errors.append(str(exc))

        # Remove non-visible tags before word count & summary
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        visible_text = soup.get_text(" ", strip=True)
        words = visible_text.split()
        word_count = len(words)
        content_summary = sanitize_untrusted_text(visible_text, max_length=1000)

        # Heuristic warning for JS-rendered shells where static HTML has minimal text
        js_rendering_warning = http_status == 200 and word_count < 30 and not headings.get("h1")

        return {
            "url": final_url,
            "final_url": final_url,
            "page_type": classify_shopify_page_type(final_url),
            "http_status": http_status,
            "is_https": urlparse(final_url).scheme == "https",
            "redirect_chain": redirect_chain,
            "title": title,
            "meta_description": meta_description,
            "h1": headings.get("h1", []),
            "headings": headings,
            "canonical_url": canonical_url,
            "meta_robots": meta_robots,
            "x_robots_tag": x_robots_tag,
            "open_graph": open_graph,
            "images_total": images_total,
            "images_missing_alt": images_missing_alt,
            "internal_links": list(dict.fromkeys(internal_links)),
            "internal_links_count": len(set(internal_links)),
            "external_links_count": len(set(external_links)),
            "broken_links": [],
            "word_count": word_count,
            "json_ld": json_ld_objects,
            "structured_data_types": list(dict.fromkeys(json_ld_types)),
            "json_ld_errors": json_ld_errors,
            "content_summary": content_summary,
            "js_rendering_warning": js_rendering_warning,
        }

    async def crawl_page(
        self,
        url: str,
        *,
        allowed_domains: list[str] | None = None,
        check_robots: bool = True,
        check_broken_links: bool = False,
        max_links_to_check: int = 15,
    ) -> dict[str, Any]:
        """Crawl and analyze a single public URL safely."""
        async with self._semaphore:
            if check_robots:
                allowed = await self.robots.is_allowed(url)
                if not allowed:
                    return {
                        "url": url,
                        "final_url": url,
                        "http_status": 0,
                        "blocked_by_robots": True,
                        "error": "Disallowed by robots.txt",
                    }

            close_client = False
            client = self._http_client
            if client is None:
                client = httpx.AsyncClient(
                    timeout=float(self.settings.crawler_request_timeout),
                    headers={"User-Agent": self.settings.crawler_user_agent},
                    follow_redirects=False,
                )
                close_client = True

            try:
                status, final_url, chain, headers, html = await self._fetch_with_safe_redirects(
                    client, url, allowed_domains=allowed_domains
                )
                parsed = self.parse_html(
                    html,
                    final_url=final_url,
                    http_status=status,
                    redirect_chain=chain,
                    headers=headers,
                )

                if check_broken_links and parsed["internal_links"]:
                    broken: list[dict[str, Any]] = []
                    checked = 0
                    for link in parsed["internal_links"]:
                        if checked >= max_links_to_check:
                            break
                        try:
                            await validate_url_safe(
                                link,
                                allowed_domains=allowed_domains,
                                block_shopify_sensitive_paths=True,
                                resolve_dns=self._resolve_dns,
                            )
                        except SSRFError:
                            # Intentionally skip disallowed Shopify paths (/cart, /checkout, /account)
                            continue
                        checked += 1
                        try:
                            head_resp = await client.head(link)
                            if head_resp.status_code >= 400:
                                broken.append({"url": link, "status": head_resp.status_code})
                        except Exception as exc:
                            broken.append({"url": link, "status": 0, "error": str(exc)[:120]})
                    parsed["broken_links"] = broken

                return parsed
            finally:
                if close_client:
                    await client.aclose()

    async def crawl_batch(
        self,
        urls: list[str],
        *,
        allowed_domains: list[str] | None = None,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        """Crawl a bounded, deduplicated batch of URLs concurrently."""
        limit = min(max_pages or self.settings.crawler_max_pages, self.settings.crawler_max_pages)
        deduped: list[str] = []
        seen: set[str] = set()
        for u in urls:
            try:
                norm = normalize_url(u)
            except ValueError:
                continue
            if norm not in seen:
                seen.add(norm)
                deduped.append(norm)
            if len(deduped) >= limit:
                break

        async def _safe_one(target: str) -> dict[str, Any]:
            try:
                return await self.crawl_page(target, allowed_domains=allowed_domains)
            except Exception as exc:
                logger.warning("Crawl failed for %s: %s", target, exc)
                return {"url": target, "final_url": target, "http_status": 0, "error": str(exc)}

        return list(await asyncio.gather(*(_safe_one(u) for u in deduped)))

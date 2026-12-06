"""Google URL Inspection API client (read-only, daily budget & 24h DB cache)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from app.config import Settings
from database.repositories.seo_repo import SEORepository
from services.search_console import GSCConfigurationError, SearchConsoleService
from utils.validators import is_same_domain

logger = logging.getLogger("masaru.services.indexing")


class IndexingBudgetExceededError(RuntimeError):
    """Raised when daily URL Inspection budget is exhausted."""


class IndexingService:
    """Inspects Google Index status for URLs within the authorized GSC property only."""

    def __init__(
        self,
        settings: Settings,
        gsc_service: SearchConsoleService,
        *,
        client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.gsc = gsc_service
        self._injected_client = client

    def _inspect_sync(self, inspection_url: str, site_url: str) -> dict[str, Any]:
        service = self._injected_client or self.gsc._get_service()
        body = {
            "inspectionUrl": inspection_url,
            "siteUrl": site_url,
            "languageCode": "th",
        }
        return service.urlInspection().index().inspect(body=body).execute()

    async def inspect_url(
        self,
        repo: SEORepository,
        website_id: int,
        url: str,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Inspect a URL belonging to the configured website property."""
        if not self.settings.gsc_property:
            raise GSCConfigurationError("GSC_PROPERTY is not configured.")
        if self.settings.website_url and not is_same_domain(url, self.settings.website_url):
            raise ValueError(
                "ห้ามตรวจสอบ Index Status ของโดเมนอื่นที่ไม่อยู่ใน Search Console Property ที่ได้รับอนุญาต"
            )

        if use_cache:
            cached = await repo.get_recent_index_inspection(website_id, url, max_age_hours=24)
            if cached is not None:
                return {
                    "url": cached.url,
                    "verdict": cached.verdict,
                    "coverage_state": cached.coverage_state,
                    "last_crawl_time": cached.last_crawl_time,
                    "google_canonical": cached.google_canonical,
                    "user_canonical": cached.user_canonical,
                    "robots_txt_state": cached.robots_txt_state,
                    "indexing_state": cached.indexing_state,
                    "page_fetch_state": cached.page_fetch_state,
                    "cached": True,
                }

        used_today = await repo.get_daily_api_usage_count("indexing")
        if used_today >= self.settings.index_inspection_daily_budget:
            raise IndexingBudgetExceededError(
                f"Daily URL Inspection budget reached ({used_today}/{self.settings.index_inspection_daily_budget})."
            )

        raw = await asyncio.to_thread(self._inspect_sync, url, self.settings.gsc_property)
        await repo.record_api_usage("indexing", "urlInspection.index.inspect", status_code=200)

        result = raw.get("inspectionResult", {})
        idx = result.get("indexStatusResult", {})
        rich = result.get("richResultsResult", {})

        last_crawl_raw = idx.get("lastCrawlTime")
        last_crawl_dt: datetime | None = None
        if isinstance(last_crawl_raw, str) and last_crawl_raw:
            try:
                last_crawl_dt = datetime.fromisoformat(last_crawl_raw.replace("Z", "+00:00"))
            except ValueError:
                last_crawl_dt = None

        rich_issues: list[str] = []
        for item in rich.get("detectedItems", []):
            for sub in item.get("items", []):
                for issue in sub.get("issues", []):
                    msg = issue.get("issueMessage")
                    if msg:
                        rich_issues.append(str(msg))

        parsed = {
            "url": url,
            "verdict": idx.get("verdict"),
            "coverage_state": idx.get("coverageState"),
            "last_crawl_time": last_crawl_dt,
            "google_canonical": idx.get("googleCanonical"),
            "user_canonical": idx.get("userCanonical"),
            "robots_txt_state": idx.get("robotsTxtState"),
            "indexing_state": idx.get("indexingState"),
            "page_fetch_state": idx.get("pageFetchState"),
            "rich_results_issues": rich_issues,
            "raw": raw,
            "cached": False,
        }
        await repo.save_index_inspection(website_id, parsed)
        return parsed

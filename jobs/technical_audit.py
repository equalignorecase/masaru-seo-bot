"""Daily Technical SEO Audit, Index Inspection, and PageSpeed Batch Job."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from database.repositories.seo_repo import SEORepository
from engine.rule_engine import SEORuleEngine
from services.sitemap import SitemapService
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.technical_audit")


async def run_daily_technical_audit_job(bot: MasaruSEOBot) -> dict[str, Any]:
    """Run bounded batch crawl, top-URL index inspection, and homepage PageSpeed check."""
    base_url = bot.settings.website_url
    if not base_url:
        return {"status": "skipped", "reason": "WEBSITE_URL not configured"}

    domain = extract_domain(base_url)
    batch_limit = min(25, bot.settings.crawler_max_pages)
    sitemap_urls = await bot.crawler.robots.discover_sitemaps(base_url)
    sm_service = SitemapService(
        user_agent=bot.settings.crawler_user_agent,
        timeout=float(bot.settings.crawler_request_timeout),
        max_urls=batch_limit * 3,
    )
    sm_res = await sm_service.discover_urls(sitemap_urls, allowed_domain=domain)
    targets = sm_service.prioritize_urls(sm_res["urls"], limit=batch_limit) or [base_url]
    snaps = await bot.crawler.crawl_batch(targets, allowed_domains=[domain], max_pages=batch_limit)
    valid = [s for s in snaps if s.get("http_status", 0) > 0]
    tech_issues = SEORuleEngine().evaluate_technical_snapshots(valid)

    async with bot.db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_primary_website()
        if website is None:
            return {"status": "skipped", "reason": "No website record"}

        for snap in valid:
            page = await repo.get_or_create_page(
                website.id, snap["final_url"], page_type=snap.get("page_type", "other"), in_sitemap=True
            )
            await repo.save_page_snapshot(page, snap)

        await repo.save_technical_audit(
            website.id,
            audit_scope="daily_batch",
            pages_crawled=len(valid),
            issues=[
                {
                    "page_url": i.affected_url or base_url,
                    "issue_type": i.issue_type,
                    "severity": i.severity,
                    "details": i.summary,
                    "fingerprint": i.fingerprint,
                }
                for i in tech_issues
            ],
            summary={"sitemaps_checked": sm_res["sitemaps_checked"]},
        )

        # Optional Index Inspection for top 5 priority URLs (within daily budget)
        inspected = 0
        if bot.settings.gsc_configured:
            for url in targets[:5]:
                try:
                    await bot.indexing.inspect_url(repo, website.id, url, use_cache=True)
                    inspected += 1
                except Exception as exc:
                    logger.warning("Daily index inspection stopped: %s", exc)
                    break

        # Optional PageSpeed check on Homepage (mobile)
        speed_tested = False
        if bot.settings.pagespeed_enabled:
            try:
                await bot.pagespeed.test_url(repo, website.id, base_url, strategy="mobile")
                speed_tested = True
            except Exception as exc:
                logger.warning("Daily PageSpeed check failed: %s", exc)

    return {
        "status": "success",
        "pages_crawled": len(valid),
        "issues_found": len(tech_issues),
        "urls_inspected": inspected,
        "pagespeed_tested": speed_tested,
    }

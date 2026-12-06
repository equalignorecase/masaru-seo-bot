"""Weekly Competitor Analysis & Database Backup Job."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from database.repositories.seo_repo import SEORepository
from scripts.backup import backup_sqlite_database

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.competitor_audit")


async def run_weekly_competitor_and_backup_job(bot: MasaruSEOBot) -> dict[str, Any]:
    """Analyze active competitors (homepage) and create a SQLite backup."""
    analyzed = 0
    if bot.settings.competitor_analysis_enabled:
        async with bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website:
                competitors = await repo.list_competitors(website.id)
                for comp in competitors[:5]:
                    try:
                        await bot.competitor_analyzer.compare_pages(
                            repo,
                            website.id,
                            comp.id,
                            competitor_url=comp.base_url,
                            masaru_url=bot.settings.website_url or None,
                        )
                        analyzed += 1
                    except Exception as exc:
                        logger.warning("Weekly competitor analysis failed for %s: %s", comp.domain, exc)

    backup_path = backup_sqlite_database(bot.settings.database_url)
    return {
        "status": "success",
        "competitors_analyzed": analyzed,
        "backup_path": str(backup_path) if backup_path else None,
    }

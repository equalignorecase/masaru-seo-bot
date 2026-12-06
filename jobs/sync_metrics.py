"""GSC incremental metrics sync job."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from database.repositories.seo_repo import SEORepository
from services.search_console import GSCConfigurationError
from utils.datetime import local_today

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.sync_metrics")


async def run_sync_metrics_job(bot: MasaruSEOBot) -> dict[str, Any]:
    """Incrementally sync GSC metrics (last 7 days to cover GSC finalization lag)."""
    end_d = local_today(bot.settings.app_timezone)
    start_d = end_d - timedelta(days=7)

    async with bot.db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_primary_website()
        if website is None:
            return {"status": "skipped", "reason": "No website configured"}

        prev_latest = await repo.get_latest_metric_date(website.id, "site")
        try:
            res = await bot.gsc.sync_range(
                repo,
                website.id,
                start_date=start_d,
                end_date=end_d,
                sync_mode="incremental",
            )
            new_latest = res.get("latest_data_date")
            has_new_data = bool(new_latest and (prev_latest is None or new_latest > prev_latest))
            return {**res, "has_new_data": has_new_data}
        except GSCConfigurationError as exc:
            logger.info("Skipping GSC sync: %s", exc)
            return {"status": "skipped", "reason": str(exc), "has_new_data": False}

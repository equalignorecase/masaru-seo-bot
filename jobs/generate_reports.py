"""Scheduled 6-hour SEO Report generation & Discord posting."""

from __future__ import annotations

import io
import logging
from typing import TYPE_CHECKING, Any

import discord

from database.repositories.seo_repo import SEORepository
from engine.keyword_analyzer import summarize_keywords
from engine.performance_analyzer import compare_periods
from ui.charts import render_seo_trend_chart
from ui.embeds import build_seo_report_embed
from utils.datetime import comparison_windows

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.generate_reports")


async def run_generate_report_job(
    bot: MasaruSEOBot, *, days: int = 7, has_new_data: bool = True
) -> dict[str, Any]:
    """Generate and send the scheduled SEO report to the configured report channel."""
    channel_id = bot.settings.resolve_channel_id("seo_reports")
    if not channel_id:
        return {"status": "skipped", "reason": "No report channel configured"}

    async with bot.db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_primary_website()
        if website is None:
            return {"status": "skipped", "reason": "No website configured"}

        latest = await repo.get_latest_metric_date(website.id, "site")
        if latest is None:
            return {"status": "skipped", "reason": "No GSC data available"}

        (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, days)
        cur_site = await repo.get_daily_metrics(
            website.id, start_date=cur_s, end_date=cur_e, aggregation_level="site"
        )
        prev_site = await repo.get_daily_metrics(
            website.id, start_date=prev_s, end_date=prev_e, aggregation_level="site"
        )
        cur_kw = await repo.get_daily_metrics(
            website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
        )
        open_issues = await repo.list_open_issues(website.id, limit=50)

        comp = compare_periods(
            cur_site,
            prev_site,
            current_start=cur_s,
            current_end=cur_e,
            previous_start=prev_s,
            previous_end=prev_e,
        )
        issue_counts: dict[str, int] = {}
        for iss in open_issues:
            issue_counts[iss.issue_type] = issue_counts.get(iss.issue_type, 0) + 1

        summary_note = (
            None
            if has_new_data
            else "ยังไม่มีข้อมูลวันใหม่จาก Google Search Console ตั้งแต่รอบการซิงค์ก่อนหน้า"
        )
        embed = build_seo_report_embed(
            period_label=f"Last {days} Days ({cur_s} to {cur_e})",
            comparison=comp,
            top_keywords=summarize_keywords(cur_kw)[:5],
            issue_counts=issue_counts,
            ai_summary=summary_note,
            latest_data_date=latest.isoformat(),
            is_demo=any(r.is_demo for r in cur_site),
        )
        chart_bytes = render_seo_trend_chart(
            [r.metric_date for r in cur_site],
            [r.clicks for r in cur_site],
            [r.impressions for r in cur_site],
            title=f"MASARU SEO Trend ({days}d)",
        )
        chart_file = None
        if chart_bytes:
            chart_file = discord.File(io.BytesIO(chart_bytes), filename="seo_trend.png")
            embed.set_image(url="attachment://seo_trend.png")

    sent = await bot.send_to_channel(channel_id, embed=embed, file=chart_file)
    return {"status": "success" if sent else "failed", "channel_id": channel_id}

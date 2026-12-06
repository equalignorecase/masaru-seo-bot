"""Before & After Task Performance Review Job (7 / 14 / 28 days)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.constants import ReviewOutcome, TaskStatus
from database.models.tasks import SEOTask, TaskBaseline
from database.repositories.seo_repo import SEORepository
from engine.performance_analyzer import aggregate_metrics, evaluate_before_after

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.review_tasks")


async def run_review_tasks_job(bot: MasaruSEOBot) -> dict[str, Any]:
    """Evaluate 7, 14, and 28 day post-fix performance for all tasks in Monitoring status."""
    reviewed_count = 0
    async with bot.db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_primary_website()
        if website is None:
            return {"status": "skipped", "reviewed": 0}

        latest_date = await repo.get_latest_metric_date(website.id, "site")
        if latest_date is None:
            return {"status": "skipped", "reviewed": 0}

        stmt = select(SEOTask).where(
            SEOTask.website_id == website.id,
            SEOTask.status == TaskStatus.MONITORING.value,
        )
        tasks = list((await session.execute(stmt)).scalars().all())

        for task in tasks:
            if not task.fixed_at:
                continue
            baseline = (
                await session.execute(select(TaskBaseline).where(TaskBaseline.task_id == task.id))
            ).scalar_one_or_none()
            if baseline is None:
                continue

            fix_date = task.fixed_at.date()
            for window_days in (7, 14, 28):
                post_start = fix_date + timedelta(days=1)
                post_end = post_start + timedelta(days=window_days - 1)
                if latest_date < post_end:
                    await repo.save_task_review(
                        task.id,
                        window_days,
                        {
                            "post_start_date": post_start,
                            "post_end_date": post_end,
                            "before_clicks": baseline.clicks,
                            "before_impressions": baseline.impressions,
                            "before_ctr": baseline.ctr,
                            "before_position": baseline.average_position,
                            "outcome": ReviewOutcome.MONITORING_PENDING.value,
                            "notes": f"รอข้อมูล GSC ถึงวันที่ {post_end.isoformat()}",
                        },
                    )
                    continue

                if task.keyword:
                    post_rows = await repo.get_daily_metrics(
                        website.id,
                        start_date=post_start,
                        end_date=post_end,
                        aggregation_level="keyword",
                        query=task.keyword,
                    )
                elif task.affected_url and task.affected_url.startswith("http"):
                    post_rows = await repo.get_daily_metrics(
                        website.id,
                        start_date=post_start,
                        end_date=post_end,
                        aggregation_level="url",
                        page_url=task.affected_url,
                    )
                else:
                    post_rows = []

                post_agg = aggregate_metrics(post_rows)
                outcome = evaluate_before_after(
                    before_clicks=baseline.clicks,
                    after_clicks=post_agg.clicks,
                    before_impressions=baseline.impressions,
                    after_impressions=post_agg.impressions,
                    before_ctr=baseline.ctr,
                    after_ctr=post_agg.ctr,
                    before_position=baseline.average_position,
                    after_position=post_agg.average_position,
                    post_days_available=post_agg.days_with_data,
                    required_days=window_days,
                )
                await repo.save_task_review(
                    task.id,
                    window_days,
                    {
                        "post_start_date": post_start,
                        "post_end_date": post_end,
                        "before_clicks": baseline.clicks,
                        "after_clicks": post_agg.clicks,
                        "before_impressions": baseline.impressions,
                        "after_impressions": post_agg.impressions,
                        "before_ctr": baseline.ctr,
                        "after_ctr": post_agg.ctr,
                        "before_position": baseline.average_position,
                        "after_position": post_agg.average_position,
                        "outcome": outcome,
                        "notes": "เปรียบเทียบช่วงเวลาจำนวนวันเท่ากัน (อาจมีผลจากปัจจัยภายนอกเช่น Seasonality/Google Updates)",
                    },
                )
                reviewed_count += 1
                if window_days == 28 and outcome != ReviewOutcome.MONITORING_PENDING.value:
                    await repo.transition_task_status(
                        task,
                        TaskStatus.COMPLETED,
                        detail="28-day post-fix performance review completed",
                    )

    return {"status": "success", "reviewed": reviewed_count}

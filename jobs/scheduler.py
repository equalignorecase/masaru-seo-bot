"""APScheduler AsyncIOScheduler setup with job locking, misfire handling, and Asia/Bangkok TZ."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.health import write_health_heartbeat
from database.repositories.seo_repo import SEORepository
from jobs.competitor_audit import run_weekly_competitor_and_backup_job
from jobs.generate_reports import run_generate_report_job
from jobs.monitor_keywords import run_monitor_keywords_job
from jobs.review_tasks import run_review_tasks_job
from jobs.sync_metrics import run_sync_metrics_job
from jobs.technical_audit import run_daily_technical_audit_job

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.scheduler")


class BotSchedulerManager:
    """Manages all recurring jobs safely without duplicating on Discord reconnect."""

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot
        self.scheduler = AsyncIOScheduler(
            timezone=bot.settings.tz,
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": 900,
            },
        )
        self._locks: dict[str, asyncio.Lock] = {}
        self._started = False

    @property
    def running(self) -> bool:
        return bool(self.scheduler.running)

    def _get_lock(self, job_name: str) -> asyncio.Lock:
        if job_name not in self._locks:
            self._locks[job_name] = asyncio.Lock()
        return self._locks[job_name]

    async def _run_guarded(
        self,
        job_name: str,
        fn: Callable[[], Awaitable[dict[str, Any]]],
        *,
        timeout_seconds: float = 600.0,
    ) -> dict[str, Any]:
        lock = self._get_lock(job_name)
        if lock.locked():
            logger.warning("Job '%s' skipped because previous instance is still running.", job_name)
            return {"status": "skipped", "reason": "overlapping_job"}

        async with lock:
            async with self.bot.db.session() as session:
                repo = SEORepository(session)
                job_log = await repo.start_job_log(job_name)
                job_id = job_log.id

            try:
                result = await asyncio.wait_for(fn(), timeout=timeout_seconds)
                async with self.bot.db.session() as session:
                    from database.models.system import JobLog

                    row = await session.get(JobLog, job_id)
                    if row:
                        await SEORepository(session).finish_job_log(
                            row,
                            status=str(result.get("status", "success")),
                            summary=json.dumps(result, ensure_ascii=False, default=str)[:1000],
                        )
                return result
            except Exception as exc:
                logger.exception("Scheduled job '%s' failed", job_name)
                async with self.bot.db.session() as session:
                    from database.models.system import JobLog

                    row = await session.get(JobLog, job_id)
                    if row:
                        await SEORepository(session).finish_job_log(
                            row, status="failed", error_message=str(exc)[:1000]
                        )
                await self.bot.notify_system_error(f"Scheduled Job `{job_name}` ล้มเหลว: {exc}")
                return {"status": "failed", "error": str(exc)}

    async def _every_6_hours_pipeline(self) -> dict[str, Any]:
        sync_res = await run_sync_metrics_job(self.bot)
        mon_res = await run_monitor_keywords_job(self.bot)
        rep_res = await run_generate_report_job(
            self.bot, days=7, has_new_data=bool(sync_res.get("has_new_data", True))
        )
        return {"sync": sync_res, "monitor": mon_res, "report": rep_res}

    async def _daily_pipeline(self) -> dict[str, Any]:
        tech_res = await run_daily_technical_audit_job(self.bot)
        rev_res = await run_review_tasks_job(self.bot)
        return {"technical_audit": tech_res, "task_reviews": rev_res}

    async def _weekly_pipeline(self) -> dict[str, Any]:
        comp_res = await run_weekly_competitor_and_backup_job(self.bot)
        rep_res = await run_generate_report_job(self.bot, days=28, has_new_data=True)
        return {"competitor_and_backup": comp_res, "weekly_report": rep_res}

    async def _heartbeat_job(self) -> None:
        write_health_heartbeat(
            self.bot.settings.health_file_path,
            status="healthy",
            discord_connected=self.bot.is_ready() and not self.bot.is_closed(),
            scheduler_running=self.running,
        )

    def start(self) -> None:
        """Start scheduler idempotently (safe if called multiple times)."""
        if self._started or not self.bot.settings.scheduler_enabled:
            return

        # Every 6 hours: 00:00, 06:00, 12:00, 18:00 Asia/Bangkok
        self.scheduler.add_job(
            self._run_guarded,
            args=["six_hour_seo_cycle", self._every_6_hours_pipeline],
            trigger=CronTrigger(hour="0,6,12,18", minute=0, timezone=self.bot.settings.tz),
            id="six_hour_seo_cycle",
            replace_existing=True,
        )

        # Daily at 03:00 Asia/Bangkok
        self.scheduler.add_job(
            self._run_guarded,
            args=["daily_technical_and_review", self._daily_pipeline],
            trigger=CronTrigger(hour=3, minute=0, timezone=self.bot.settings.tz),
            id="daily_technical_and_review",
            replace_existing=True,
        )

        # Weekly Monday 09:00 Asia/Bangkok
        self.scheduler.add_job(
            self._run_guarded,
            args=["weekly_competitor_and_summary", self._weekly_pipeline],
            trigger=CronTrigger(day_of_week="mon", hour=9, minute=0, timezone=self.bot.settings.tz),
            id="weekly_competitor_and_summary",
            replace_existing=True,
        )

        # Heartbeat every 60 seconds
        self.scheduler.add_job(
            self._heartbeat_job,
            trigger=IntervalTrigger(seconds=60),
            id="health_heartbeat",
            replace_existing=True,
        )

        self.scheduler.start()
        self._started = True
        logger.info("APScheduler started (timezone=%s)", self.bot.settings.app_timezone)

    def shutdown(self) -> None:
        if self._started and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            self._started = False
            logger.info("APScheduler stopped gracefully.")

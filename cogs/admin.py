"""Administration Slash Commands: /sync and /system (unified /settings lives in cogs/setup.py)."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_SYSTEM, COLOR_WARNING
from app.health import check_health_heartbeat
from cogs.permissions import admin_role_check, guild_only_check
from database.repositories.seo_repo import SEORepository
from services.search_console import GSCConfigurationError
from ui.embeds import build_status_embed
from utils.datetime import format_local, local_today

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class AdminCog(commands.Cog):
    sync_group = app_commands.Group(
        name="sync", description="สั่งซิงค์ข้อมูล SEO ทันที (เฉพาะ Admin)"
    )
    system_group = app_commands.Group(
        name="system", description="ตรวจสอบสุขภาพระบบ โควตา API และ Scheduled Jobs"
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @sync_group.command(name="now", description="ดึงข้อมูล Google Search Console และประเมิน SEO Rules ทันที")
    @admin_role_check()
    @app_commands.checks.cooldown(1, 30.0)
    async def sync_now(self, interaction: discord.Interaction, days: int = 14) -> None:
        await interaction.response.defer()
        clamped = max(1, min(90, days))
        end_d = local_today(self.bot.settings.app_timezone)
        start_d = end_d - timedelta(days=clamped - 1)

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            try:
                res = await self.bot.gsc.sync_range(
                    repo,
                    website.id,
                    start_date=start_d,
                    end_date=end_d,
                    sync_mode="manual",
                )
            except GSCConfigurationError as exc:
                await interaction.followup.send(
                    f"ยังไม่สามารถซิงค์ GSC ได้: {exc}", ephemeral=True
                )
                return
            except Exception as exc:
                await interaction.followup.send(f"ซิงค์ข้อมูล GSC ล้มเหลว: {exc}", ephemeral=True)
                return

        # Immediately run deterministic Rule Engine so issues populate without waiting 6h
        from jobs.monitor_keywords import run_monitor_keywords_job

        rule_res = await run_monitor_keywords_job(self.bot)

        embed = build_status_embed(
            "ดึงข้อมูล Google Search Console และวิเคราะห์เสร็จแล้ว",
            f"อัปเดตข้อมูลช่วง `{start_d}` ถึง `{end_d}` เรียบร้อย",
            color=COLOR_SUCCESS,
            fields=[
                ("ข้อมูลที่ดึงได้", f"{res['rows_fetched']:,} แถว", True),
                ("บันทึก/อัปเดต", f"{res['rows_upserted']:,} แถว", True),
                (
                    "ข้อมูลล่าสุดถึงวันที่",
                    res["latest_data_date"].isoformat() if res["latest_data_date"] else "ไม่มีข้อมูล",
                    True,
                ),
                ("ประเด็น SEO ที่พบ", f"{rule_res.get('issues', 0)} รายการ", True),
                ("ส่งแจ้งเตือนแล้ว", f"{rule_res.get('alerts_sent', 0)} รายการ", True),
            ],
        )
        await interaction.followup.send(embed=embed)

    @system_group.command(name="health", description="ตรวจสอบสุขภาพระบบและ Heartbeat")
    @guild_only_check()
    async def system_health(self, interaction: discord.Interaction) -> None:
        is_ok, info = check_health_heartbeat(self.bot.settings.health_file_path)
        embed = build_status_embed(
            "System Health Check",
            f"Status: **{'HEALTHY' if is_ok else 'DEGRADED'}**",
            color=COLOR_SUCCESS if is_ok else COLOR_WARNING,
            fields=[
                ("Discord Latency", f"{round(self.bot.latency * 1000)} ms", True),
                ("Scheduler", "Running" if self.bot.scheduler and self.bot.scheduler.running else "Stopped", True),
                ("Heartbeat Age", f"{info.get('age_seconds', 'N/A')}s", True),
            ],
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @system_group.command(name="quota", description="ตรวจสอบการใช้งาน API Quota และ Tokens วันนี้")
    @guild_only_check()
    async def system_quota(self, interaction: discord.Interaction) -> None:
        today = local_today(self.bot.settings.app_timezone)
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            gsc_n = await repo.get_daily_api_usage_count("gsc", today)
            gem = await repo.get_daily_api_usage_summary("gemini", today)
            idx_n = await repo.get_daily_api_usage_count("indexing", today)
            psi_n = await repo.get_daily_api_usage_count("pagespeed", today)

        embed = build_status_embed(
            f"การใช้งาน API ประจำวัน ({today})",
            "ตัวเลขนี้คือโควตาภายในโปรเจกต์เพื่อคุมการใช้งานแบบ Free-first",
            color=COLOR_INFO,
            fields=[
                (
                    "Gemini AI",
                    f"{gem['requests']} / {self.bot.settings.gemini_daily_request_budget} ครั้ง "
                    f"({gem['tokens_used']:,} tokens)",
                    True,
                ),
                ("URL Inspection", f"{idx_n} / {self.bot.settings.index_inspection_daily_budget}", True),
                ("Google Search Console", str(gsc_n), True),
                ("PageSpeed Insights", str(psi_n), True),
            ],
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @system_group.command(name="jobs", description="แสดงประวัติ Scheduled Jobs ล่าสุด")
    @guild_only_check()
    async def system_jobs(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            jobs = await repo.get_recent_jobs(limit=10)
        lines = [
            f"- `{j.job_name}` [{j.status.upper()}] {format_local(j.started_at, self.bot.settings.app_timezone, '%m-%d %H:%M')} — {(j.summary or j.error_message or '-')[:80]}"
            for j in jobs
        ]
        embed = build_status_embed(
            "Recent Scheduled Jobs",
            "\n".join(lines) if lines else "ยังไม่มีประวัติการทำงานของ Scheduled Jobs",
            color=COLOR_SYSTEM,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(AdminCog(bot))

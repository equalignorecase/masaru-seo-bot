"""Google Index Monitoring Slash Commands: /index inspect, report, issues."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import desc, select

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.models.audit import IndexInspection
from database.repositories.seo_repo import SEORepository
from services.indexing import IndexingBudgetExceededError
from services.search_console import GSCConfigurationError
from ui.embeds import build_status_embed
from utils.datetime import format_local

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class IndexingCog(commands.Cog):
    index = app_commands.Group(name="index", description="ตรวจสอบ Google Index Status ผ่าน URL Inspection API")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @index.command(name="inspect", description="ตรวจสอบสถานะการ Index ของ URL ภายในเว็บไซต์ MASARU")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 5.0)
    async def index_inspect(
        self, interaction: discord.Interaction, url: str, force_refresh: bool = False
    ) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            try:
                res = await self.bot.indexing.inspect_url(
                    repo, website.id, url, use_cache=not force_refresh
                )
            except (GSCConfigurationError, IndexingBudgetExceededError, ValueError) as exc:
                await interaction.followup.send(str(exc), ephemeral=True)
                return
            except Exception as exc:
                await interaction.followup.send(f"URL Inspection API ผิดพลาด: {exc}", ephemeral=True)
                return

        verdict = res.get("verdict") or "UNKNOWN"
        color = COLOR_SUCCESS if verdict == "PASS" else COLOR_WARNING
        embed = build_status_embed(
            "Google Index Inspection",
            f"URL: {res['url']}" + (" (Cached <24h)" if res.get("cached") else ""),
            color=color,
            fields=[
                ("Verdict", str(verdict), True),
                ("Coverage State", str(res.get("coverage_state") or "N/A"), True),
                ("Indexing State", str(res.get("indexing_state") or "N/A"), True),
                ("Page Fetch State", str(res.get("page_fetch_state") or "N/A"), True),
                ("Robots.txt State", str(res.get("robots_txt_state") or "N/A"), True),
                ("Last Crawl Time", format_local(res.get("last_crawl_time"), self.bot.settings.app_timezone), True),
                ("Google Canonical", str(res.get("google_canonical") or "N/A"), False),
                ("User Canonical", str(res.get("user_canonical") or "N/A"), False),
            ],
            footer="ข้อมูลนี้คือสถานะใน Google Index (อาจต่างจากหน้าเว็บปัจจุบันหาก Google ยังไม่ Crawl ใหม่)",
        )
        await interaction.followup.send(embed=embed)

    @index.command(name="report", description="สรุปผลการตรวจสอบ Index ล่าสุดจากฐานข้อมูล")
    @guild_only_check()
    async def index_report(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            stmt = select(IndexInspection).order_by(desc(IndexInspection.inspected_at)).limit(15)
            rows = list((await session.execute(stmt)).scalars().all())
        lines = [
            f"- **[{r.verdict or 'N/A'}]** {r.url} — {r.coverage_state or '-'}"
            for r in rows
        ]
        embed = build_status_embed(
            "Google Index Inspection Report",
            "\n".join(lines) if lines else "ยังไม่มีประวัติการตรวจสอบ Index ใช้ `/index inspect` เพื่อเริ่มตรวจ",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)

    @index.command(name="issues", description="แสดง URL ที่พบปัญหาการ Index (Verdict != PASS)")
    @guild_only_check()
    async def index_issues(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            stmt = (
                select(IndexInspection)
                .where(IndexInspection.verdict != "PASS")
                .order_by(desc(IndexInspection.inspected_at))
                .limit(15)
            )
            rows = list((await session.execute(stmt)).scalars().all())
        lines = [
            f"- **[{r.verdict or 'UNKNOWN'}]** {r.url}\n  Coverage: {r.coverage_state or '-'} | Fetch: {r.page_fetch_state or '-'}"
            for r in rows
        ]
        embed = build_status_embed(
            "Indexing Issues Detected",
            "\n".join(lines) if lines else "ไม่พบปัญหาการ Index จากรายการที่ตรวจสอบแล้ว",
            color=COLOR_WARNING if lines else COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(IndexingCog(bot))

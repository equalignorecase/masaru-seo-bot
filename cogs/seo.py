"""Overview & Reporting Slash Commands: /seo overview, report, compare, status, help."""

from __future__ import annotations

import io
from datetime import date
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_INFO, COLOR_SYSTEM, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from engine.keyword_analyzer import summarize_keywords
from engine.performance_analyzer import compare_periods
from ui.charts import render_seo_trend_chart
from ui.embeds import build_seo_report_embed, build_status_embed
from utils.datetime import comparison_windows, local_today

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class SEOCog(commands.Cog):
    seo = app_commands.Group(name="seo", description="ดูภาพรวมและรายงาน SEO ของเว็บไซต์ MASARU")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    async def _build_report_payload(self, days: int = 7) -> tuple[discord.Embed, discord.File | None]:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                return (
                    build_status_embed(
                        "ยังไม่ได้ตั้งค่าเว็บไซต์",
                        "กรุณากำหนด WEBSITE_URL ในไฟล์ .env และรีสตาร์ทบอท",
                        color=COLOR_WARNING,
                    ),
                    None,
                )

            latest = await repo.get_latest_metric_date(website.id, "site")
            if latest is None:
                return (
                    build_status_embed(
                        "ยังไม่มีข้อมูล Google Search Console",
                        "ยังไม่มีข้อมูลในฐานข้อมูล กรุณาตั้งค่า GSC Credentials แล้วรัน `/sync now`",
                        color=COLOR_WARNING,
                    ),
                    None,
                )

            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, days)
            cur_site = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="site"
            )
            prev_site = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="site"
            )
            cur_kws = await repo.get_daily_metrics(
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
            top_kws = summarize_keywords(cur_kws)[:5]
            issue_counts: dict[str, int] = {}
            for iss in open_issues:
                issue_counts[iss.issue_type] = issue_counts.get(iss.issue_type, 0) + 1

            is_demo = any(r.is_demo for r in cur_site)
            embed = build_seo_report_embed(
                period_label=f"Last {days} Days ({cur_s} to {cur_e})",
                comparison=comp,
                top_keywords=top_kws,
                issue_counts=issue_counts,
                latest_data_date=latest.isoformat(),
                is_demo=is_demo,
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
            return embed, chart_file

    @seo.command(name="overview", description="สรุปภาพรวม SEO ล่าสุด (7 หรือ 28 วัน)")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 5.0)
    @app_commands.choices(
        days=[
            app_commands.Choice(name="7 วันล่าสุด", value=7),
            app_commands.Choice(name="14 วันล่าสุด", value=14),
            app_commands.Choice(name="28 วันล่าสุด", value=28),
            app_commands.Choice(name="90 วันล่าสุด", value=90),
        ]
    )
    async def seo_overview(self, interaction: discord.Interaction, days: int = 7) -> None:
        await interaction.response.defer()
        embed, chart_file = await self._build_report_payload(days)
        if chart_file:
            await interaction.followup.send(embed=embed, file=chart_file)
        else:
            await interaction.followup.send(embed=embed)

    @seo.command(name="report", description="สร้างรายงาน SEO แบบละเอียดพร้อมกราฟ")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    async def seo_report(self, interaction: discord.Interaction, days: int = 7) -> None:
        await interaction.response.defer()
        clamped = max(1, min(90, days))
        embed, chart_file = await self._build_report_payload(clamped)
        if chart_file:
            await interaction.followup.send(embed=embed, file=chart_file)
        else:
            await interaction.followup.send(embed=embed)

    @seo.command(name="compare", description="เปรียบเทียบ SEO ระหว่างสองช่วงเวลา (YYYY-MM-DD)")
    @guild_only_check()
    async def seo_compare(
        self,
        interaction: discord.Interaction,
        current_start: str,
        current_end: str,
        previous_start: str,
        previous_end: str,
    ) -> None:
        await interaction.response.defer()
        try:
            c_s = date.fromisoformat(current_start)
            c_e = date.fromisoformat(current_end)
            p_s = date.fromisoformat(previous_start)
            p_e = date.fromisoformat(previous_end)
        except ValueError:
            await interaction.followup.send(
                "รูปแบบวันที่ไม่ถูกต้อง กรุณาใช้ `YYYY-MM-DD` เช่น `2026-11-01`", ephemeral=True
            )
            return

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=c_s, end_date=c_e, aggregation_level="site"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=p_s, end_date=p_e, aggregation_level="site"
            )
            comp = compare_periods(
                cur_rows,
                prev_rows,
                current_start=c_s,
                current_end=c_e,
                previous_start=p_s,
                previous_end=p_e,
            )
            embed = build_seo_report_embed(
                period_label=f"{c_s}..{c_e} vs {p_s}..{p_e}",
                comparison=comp,
                top_keywords=[],
                issue_counts={},
                latest_data_date=c_e.isoformat(),
                is_demo=any(r.is_demo for r in cur_rows),
            )
            await interaction.followup.send(embed=embed)

    @seo.command(name="status", description="ตรวจสอบสถานะการเชื่อมต่อข้อมูล SEO และ API")
    @guild_only_check()
    async def seo_status(self, interaction: discord.Interaction) -> None:
        s = self.bot.settings
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            latest = (
                await repo.get_latest_metric_date(website.id, "site") if website else None
            )
            gemini_used = await repo.get_daily_api_usage_count("gemini", local_today(s.app_timezone))

        embed = build_status_embed(
            "MASARU SEO Intelligence — System Status",
            "สถานะการเชื่อมต่อบริการและข้อมูลล่าสุด (Read-only SEO Intelligence)",
            color=COLOR_SYSTEM,
            fields=[
                ("Website", s.website_url or "ยังไม่ตั้งค่า", False),
                ("GSC Integration", "พร้อมใช้งาน" if s.gsc_configured else "ยังไม่ตั้งค่า Credentials", True),
                ("Latest GSC Data", latest.isoformat() if latest else "ไม่มีข้อมูล", True),
                ("Gemini AI", f"{s.gemini_model} ({gemini_used}/{s.gemini_daily_request_budget} วันนี้)" if s.gemini_configured else "ปิดใช้งาน / Fallback", True),
                ("Free-Tier Only", "เปิดใช้งาน" if s.free_tier_only else "ปิดใช้งาน", True),
                ("Demo Mode", "เปิด (Dev Only)" if s.demo_mode else "ปิด (Production Safe)", True),
            ],
            footer="ระบบอ่านและวิเคราะห์ข้อมูลเท่านั้น ไม่แก้ไขเว็บไซต์ Shopify โดยอัตโนมัติ",
        )
        await interaction.response.send_message(embed=embed)

    @seo.command(name="help", description="แสดงรายการคำสั่ง Slash Commands ทั้งหมด")
    @guild_only_check()
    async def seo_help(self, interaction: discord.Interaction) -> None:
        embed = build_status_embed(
            "คู่มือคำสั่ง MASARU SEO Intelligence Bot",
            "บอทวิเคราะห์และเสนอแนวทางปรับปรุง SEO สำหรับ Shopify (อ่านและแนะนำเท่านั้น)",
            color=COLOR_INFO,
            fields=[
                ("/seo", "`overview`, `report`, `compare`, `status`, `help`", False),
                ("/keyword", "`add`, `remove`, `list`, `inspect`, `target`, `history`, `discover`, `opportunities`, `rankings`, `wrong-url`, `cannibalization`", False),
                ("/audit", "`page`, `site`, `issues`, `links`, `metadata`", False),
                ("/index & /speed", "`/index inspect|report|issues`, `/speed test|report|history`", False),
                ("/competitor", "`add`, `remove`, `list`, `analyze`, `compare`", False),
                ("/ai", "`analyze`, `recommend`, `optimize`, `content-gap`, `summary`", False),
                ("/task", "`list`, `inspect`, `start`, `fixed`, `dismiss`, `note`, `results`", False),
                ("Admin Only", "`/setup wizard|gsc-file`, `/settings show|threshold|schedule|channel|timezone`, `/sync now`, `/system health|quota|jobs`", False),
            ],
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(SEOCog(bot))

"""Overview & Reporting Slash Commands: /seo overview, report, compare, status, help."""

from __future__ import annotations

import io
from datetime import date
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_SYSTEM, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from engine.keyword_analyzer import summarize_keywords
from engine.performance_analyzer import calculate_change, calculate_ctr, compare_periods
from ui.charts import render_hourly_trend_chart, render_seo_trend_chart
from ui.embeds import build_help_embed, build_seo_report_embed, build_status_embed
from ui.views import HelpCenterView
from utils.datetime import comparison_windows, format_local, local_today, utc_now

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
            period_label = (
                f"วันล่าสุด ({cur_e} เทียบกับ {prev_e})"
                if days == 1
                else f"{days} วันล่าสุด ({cur_s} ถึง {cur_e})"
            )
            embed = build_seo_report_embed(
                period_label=period_label,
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

    async def _build_hourly_24h_payload(self) -> tuple[discord.Embed, discord.File | None]:
        """Fetch live 24-hour rolling GSC hourly data (all countries) matching GSC Web UI."""
        from schemas.metrics import PeriodComparison

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                return (
                    build_status_embed(
                        "ยังไม่ได้ตั้งค่าเว็บไซต์",
                        "กรุณาตั้งค่า WEBSITE_URL ใน `/settings` ก่อน",
                        color=COLOR_WARNING,
                    ),
                    None,
                )

            hourly_rows: list[dict[str, object]] = []
            try:
                fetched = await self.bot.gsc.query_hourly_24h(hours=48, country=None)
                await repo.record_api_usage("gsc", "searchanalytics:hourly_all", status_code=200)
                now_ts = utc_now()
                await repo.upsert_hourly_metrics(
                    [{**r, "website_id": website.id, "collected_at": now_ts} for r in fetched]
                )
                hourly_rows = fetched
            except Exception:
                # Fallback to cached hourly rows in SQLite if API fails
                cached = await repo.get_latest_hourly_metrics(website.id, limit=48)
                hourly_rows = [
                    {
                        "metric_hour": r.metric_hour,
                        "clicks": r.clicks,
                        "impressions": r.impressions,
                        "ctr": r.ctr,
                        "average_position": r.average_position,
                    }
                    for r in cached
                ]

            open_issues = await repo.list_open_issues(website.id, limit=50)

        if not hourly_rows:
            return (
                build_status_embed(
                    "ยังไม่มีข้อมูลรายชั่วโมงจาก GSC",
                    "Google Search Console ยังไม่ส่งข้อมูล `hourly_all` สำหรับ Property นี้ ลองเลือก `7 วันล่าสุด` แทน",
                    color=COLOR_WARNING,
                ),
                None,
            )

        cur_24 = hourly_rows[-24:]
        prev_24 = hourly_rows[-48:-24] if len(hourly_rows) > 24 else []

        def _agg_hours(rows: list[dict[str, object]]) -> tuple[int, int, float, float]:
            clicks = sum(int(r["clicks"]) for r in rows)  # type: ignore[arg-type]
            imps = sum(int(r["impressions"]) for r in rows)  # type: ignore[arg-type]
            ctr = calculate_ctr(clicks, imps)
            w_pos = (
                sum(float(r["average_position"]) * int(r["impressions"]) for r in rows) / imps  # type: ignore[arg-type]
                if imps > 0
                else 0.0
            )
            return clicks, imps, ctr, round(w_pos, 2)

        c_clk, c_imp, c_ctr, c_pos = _agg_hours(cur_24)
        p_clk, p_imp, p_ctr, p_pos = _agg_hours(prev_24) if prev_24 else (0, 0, 0.0, 0.0)

        tz = self.bot.settings.app_timezone
        start_ts = cur_24[0]["metric_hour"]
        end_ts = cur_24[-1]["metric_hour"]
        period_label = (
            f"24 ชั่วโมงล่าสุด ({format_local(start_ts, tz, '%d/%m %H:%M')} – "  # type: ignore[arg-type]
            f"{format_local(end_ts, tz, '%d/%m %H:%M')} ICT | ทุกประเทศ)"  # type: ignore[arg-type]
        )

        comp = PeriodComparison(
            current_start=start_ts.date(),  # type: ignore[union-attr]
            current_end=end_ts.date(),  # type: ignore[union-attr]
            previous_start=prev_24[0]["metric_hour"].date() if prev_24 else start_ts.date(),  # type: ignore[union-attr]
            previous_end=prev_24[-1]["metric_hour"].date() if prev_24 else end_ts.date(),  # type: ignore[union-attr]
            clicks=calculate_change(c_clk, p_clk),
            impressions=calculate_change(c_imp, p_imp),
            ctr=calculate_change(c_ctr, p_ctr),
            average_position=calculate_change(c_pos, p_pos, lower_is_better=True),
            is_data_comparable=len(prev_24) >= 20,
            warning=None,
        )

        issue_counts: dict[str, int] = {}
        for iss in open_issues:
            issue_counts[iss.issue_type] = issue_counts.get(iss.issue_type, 0) + 1

        embed = build_seo_report_embed(
            period_label=period_label,
            comparison=comp,
            top_keywords=[],
            issue_counts=issue_counts,
            latest_data_date=f"{format_local(end_ts, tz, '%Y-%m-%d %H:%M')} (hourly_all • All Countries)",  # type: ignore[arg-type]
            is_demo=False,
        )

        chart_bytes = render_hourly_trend_chart(
            [r["metric_hour"] for r in cur_24],  # type: ignore[misc]
            [int(r["clicks"]) for r in cur_24],  # type: ignore[arg-type]
            [int(r["impressions"]) for r in cur_24],  # type: ignore[arg-type]
            tz_name=tz,
            title="MASARU SEO Trend (Last 24 Hours — All Countries)",
        )
        chart_file = None
        if chart_bytes:
            chart_file = discord.File(io.BytesIO(chart_bytes), filename="seo_trend_24h.png")
            embed.set_image(url="attachment://seo_trend_24h.png")
        return embed, chart_file

    @seo.command(name="overview", description="สรุปภาพรวม SEO (24 ชม. ล่าสุด, 7, 14, 28 หรือ 90 วัน)")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 5.0)
    @app_commands.choices(
        days=[
            app_commands.Choice(name="24 ชั่วโมงล่าสุด (ตรงหน้าเว็บ GSC)", value=1),
            app_commands.Choice(name="7 วันล่าสุด (Final)", value=7),
            app_commands.Choice(name="14 วันล่าสุด (Final)", value=14),
            app_commands.Choice(name="28 วันล่าสุด (Final)", value=28),
            app_commands.Choice(name="90 วันล่าสุด (Final)", value=90),
        ]
    )
    async def seo_overview(self, interaction: discord.Interaction, days: int = 7) -> None:
        await interaction.response.defer()
        if days == 1:
            embed, chart_file = await self._build_hourly_24h_payload()
        else:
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

    @seo.command(name="help", description="เปิดคู่มือคำสั่งและคำศัพท์ SEO แบบเข้าใจง่าย")
    @guild_only_check()
    async def seo_help(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=build_help_embed("daily"), view=HelpCenterView("daily"), ephemeral=True
        )

    @app_commands.command(name="help", description="เปิดคู่มือคำสั่ง MASARU SEO Bot แบบเข้าใจง่าย")
    @guild_only_check()
    async def root_help(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=build_help_embed("daily"), view=HelpCenterView("daily"), ephemeral=True
        )


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(SEOCog(bot))

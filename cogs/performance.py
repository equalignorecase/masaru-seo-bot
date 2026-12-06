"""PageSpeed Monitoring Slash Commands: /speed test, report, history."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import desc, select

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.models.audit import PerformanceAudit
from database.repositories.seo_repo import SEORepository
from ui.embeds import build_status_embed
from utils.datetime import format_local

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


def _fmt_ms(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val / 1000:.2f}s" if val >= 1000 else f"{val:.0f}ms"


class PerformanceCog(commands.Cog):
    speed = app_commands.Group(name="speed", description="ตรวจสอบความเร็วหน้าเว็บผ่าน PageSpeed Insights")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @speed.command(name="test", description="ทดสอบ PageSpeed Insights (Mobile หรือ Desktop)")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    @app_commands.choices(
        strategy=[
            app_commands.Choice(name="Mobile", value="mobile"),
            app_commands.Choice(name="Desktop", value="desktop"),
        ]
    )
    async def speed_test(
        self, interaction: discord.Interaction, url: str, strategy: str = "mobile"
    ) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            try:
                res = await self.bot.pagespeed.test_url(repo, website.id, url, strategy=strategy)
            except Exception as exc:
                await interaction.followup.send(f"ทดสอบ PageSpeed ไม่สำเร็จ: {exc}", ephemeral=True)
                return

        perf = res.get("performance_score") or 0
        color = COLOR_SUCCESS if perf >= 80 else COLOR_WARNING
        recs = "\n".join(f"- {r}" for r in (res.get("recommendations") or [])[:6]) or "ไม่มีคำแนะนำเพิ่มเติม"

        embed = build_status_embed(
            f"PageSpeed Insights ({strategy.title()})",
            f"URL: {res['url']}",
            color=color,
            fields=[
                (
                    "Lighthouse Scores",
                    f"Performance: **{res.get('performance_score', 'N/A')}** | "
                    f"SEO: **{res.get('seo_score', 'N/A')}** | "
                    f"Accessibility: **{res.get('accessibility_score', 'N/A')}** | "
                    f"Best Practices: **{res.get('best_practices_score', 'N/A')}**",
                    False,
                ),
                (
                    "Lab Data (Lighthouse)",
                    f"LCP: {_fmt_ms(res.get('lab_lcp_ms'))} | CLS: {res.get('lab_cls', 'N/A')} | "
                    f"FCP: {_fmt_ms(res.get('lab_fcp_ms'))} | TBT: {_fmt_ms(res.get('lab_tbt_ms'))} | "
                    f"SI: {_fmt_ms(res.get('lab_speed_index_ms'))}",
                    False,
                ),
                (
                    "Field Data (CrUX — แยกจาก Lab Data)",
                    f"LCP: {_fmt_ms(res.get('field_lcp_ms'))} | CLS: {res.get('field_cls') if res.get('field_cls') is not None else 'N/A'} | "
                    f"INP: {_fmt_ms(res.get('field_inp_ms'))}",
                    False,
                ),
                ("Lighthouse Recommendations", recs, False),
            ],
            footer="แยก Lab Data ออกจาก Field Data อย่างชัดเจน (ไม่ใช้ TBT แทน INP)",
        )
        await interaction.followup.send(embed=embed)

    @speed.command(name="report", description="ดูผล PageSpeed ล่าสุดของแต่ละ URL")
    @guild_only_check()
    async def speed_report(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            stmt = select(PerformanceAudit).order_by(desc(PerformanceAudit.audited_at)).limit(10)
            rows = list((await session.execute(stmt)).scalars().all())
        lines = [
            f"- [{r.strategy.upper()}] {r.url} — Perf: **{r.performance_score or 'N/A'}** | LCP: {_fmt_ms(r.lab_lcp_ms)} | INP(Field): {_fmt_ms(r.field_inp_ms)}"
            for r in rows
        ]
        embed = build_status_embed(
            "Latest PageSpeed Report",
            "\n".join(lines) if lines else "ยังไม่มีผลการทดสอบ PageSpeed ใช้ `/speed test` เพื่อเริ่มทดสอบ",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)

    @speed.command(name="history", description="ดูประวัติคะแนน PageSpeed ย้อนหลังของ URL")
    @guild_only_check()
    async def speed_history(self, interaction: discord.Interaction, url: str) -> None:
        async with self.bot.db.session() as session:
            stmt = (
                select(PerformanceAudit)
                .where(PerformanceAudit.url == url.strip())
                .order_by(desc(PerformanceAudit.audited_at))
                .limit(10)
            )
            rows = list((await session.execute(stmt)).scalars().all())
        lines = [
            f"`{format_local(r.audited_at, self.bot.settings.app_timezone, '%Y-%m-%d %H:%M')}` [{r.strategy}] Perf: **{r.performance_score}** | LCP: {_fmt_ms(r.lab_lcp_ms)}"
            for r in rows
        ]
        embed = build_status_embed(
            "PageSpeed History",
            "\n".join(lines) if lines else f"ไม่พบประวัติ PageSpeed สำหรับ {url}",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(PerformanceCog(bot))

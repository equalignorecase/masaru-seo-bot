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
        return "ไม่มีข้อมูล (N/A)"
    return f"{val / 1000:.2f} วินาที" if val >= 1000 else f"{val:.0f} ms"


def _score_badge(score: float | None) -> str:
    if score is None:
        return "N/A"
    if score >= 90:
        return f"**{score:.0f}** (ดีมาก)"
    if score >= 50:
        return f"**{score:.0f}** (ปานกลาง)"
    return f"**{score:.0f}** (ควรปรับปรุง)"


def _strategy_th(strategy: str) -> str:
    return "มือถือ (Mobile)" if strategy == "mobile" else "คอมพิวเตอร์ (Desktop)"


class PerformanceCog(commands.Cog):
    speed = app_commands.Group(name="speed", description="ตรวจสอบความเร็วหน้าเว็บผ่าน PageSpeed Insights")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @speed.command(name="test", description="ทดสอบความเร็ว PageSpeed (ไม่ใส่ URL = ทดสอบหน้าแรกอัตโนมัติ)")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    @app_commands.choices(
        strategy=[
            app_commands.Choice(name="Mobile", value="mobile"),
            app_commands.Choice(name="Desktop", value="desktop"),
        ]
    )
    async def speed_test(
        self,
        interaction: discord.Interaction,
        url: str | None = None,
        strategy: str = "mobile",
        force_refresh: bool = False,
    ) -> None:
        target_url = (url or self.bot.settings.website_url or "").strip()
        if not target_url:
            await interaction.response.send_message(
                "กรุณาระบุ URL หรือตั้งค่า WEBSITE_URL ใน `/settings` ก่อน", ephemeral=True
            )
            return

        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            try:
                res = await self.bot.pagespeed.test_url(
                    repo, website.id, target_url, strategy=strategy, use_cache=not force_refresh
                )
            except Exception as exc:
                await interaction.followup.send(f"ทดสอบ PageSpeed ไม่สำเร็จ: {exc}", ephemeral=True)
                return

        perf = res.get("performance_score") or 0
        color = COLOR_SUCCESS if perf >= 80 else COLOR_WARNING
        recs = "\n".join(f"• {r}" for r in (res.get("recommendations") or [])[:6]) or "ความเร็วอยู่ในเกณฑ์ดี ไม่มีคำแนะนำเร่งด่วน"
        cache_note = " *(จากแคช < 1 ชม.)*" if res.get("cached") else ""
        cls_lab = res.get("lab_cls")
        cls_field = res.get("field_cls")

        embed = build_status_embed(
            f"ผลตรวจความเร็วหน้าเว็บ — {_strategy_th(strategy)}",
            f"หน้าเว็บ: {res['url']}{cache_note}",
            color=color,
            fields=[
                (
                    "คะแนนรวม (เต็ม 100)",
                    f"ความเร็ว (Performance): {_score_badge(res.get('performance_score'))}\n"
                    f"โครงสร้าง SEO: {_score_badge(res.get('seo_score'))}\n"
                    f"การเข้าถึง (Accessibility): {_score_badge(res.get('accessibility_score'))}\n"
                    f"มาตรฐานเว็บ (Best Practices): {_score_badge(res.get('best_practices_score'))}",
                    False,
                ),
                (
                    "ผลจำลองจากระบบ (Lab Data)",
                    f"• โหลดเนื้อหาหลัก (LCP): **{_fmt_ms(res.get('lab_lcp_ms'))}**\n"
                    f"• ความนิ่งของหน้าเว็บ (CLS): **{cls_lab if cls_lab is not None else 'N/A'}**\n"
                    f"• แสดงภาพแรก (FCP): **{_fmt_ms(res.get('lab_fcp_ms'))}**\n"
                    f"• เวลาหน่วงการทำงาน (TBT): **{_fmt_ms(res.get('lab_tbt_ms'))}**\n"
                    f"• ความไวการแสดงผลรวม (SI): **{_fmt_ms(res.get('lab_speed_index_ms'))}**",
                    False,
                ),
                (
                    "ผลจากผู้ใช้งานจริง (Field Data — แยกจาก Lab Data)",
                    f"• โหลดเนื้อหาหลัก (LCP): **{_fmt_ms(res.get('field_lcp_ms'))}**\n"
                    f"• ความนิ่งของหน้าเว็บ (CLS): **{cls_field if cls_field is not None else 'ไม่มีข้อมูล (N/A)'}**\n"
                    f"• ความไวตอบสนองเมื่อคลิก (INP): **{_fmt_ms(res.get('field_inp_ms'))}**",
                    False,
                ),
                ("คำแนะนำปรับปรุงความเร็ว", recs, False),
            ],
            footer="แยกผลจำลอง (Lab Data) ออกจากผลผู้ใช้งานจริง (Field Data) ชัดเจน ไม่ใช้ TBT แทน INP",
        )
        await interaction.followup.send(embed=embed)

    @speed.command(name="report", description="ดูผลตรวจความเร็ว PageSpeed ล่าสุดของแต่ละหน้า")
    @guild_only_check()
    async def speed_report(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            stmt = select(PerformanceAudit).order_by(desc(PerformanceAudit.audited_at)).limit(10)
            rows = list((await session.execute(stmt)).scalars().all())
        lines = [
            f"• [{_strategy_th(r.strategy)}] {r.url}\n"
            f"  ความเร็ว: {_score_badge(r.performance_score)} | โหลดหลัก (LCP): {_fmt_ms(r.lab_lcp_ms)} | ตอบสนองจริง (INP): {_fmt_ms(r.field_inp_ms)}"
            for r in rows
        ]
        embed = build_status_embed(
            "สรุปผลความเร็วหน้าเว็บล่าสุด",
            "\n".join(lines) if lines else "ยังไม่มีผลการทดสอบความเร็ว ใช้ `/speed test` เพื่อเริ่มทดสอบ",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)

    @speed.command(name="history", description="ดูประวัติคะแนนความเร็วย้อนหลังของหน้าเว็บ")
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
            f"`{format_local(r.audited_at, self.bot.settings.app_timezone, '%Y-%m-%d %H:%M')}` "
            f"[{_strategy_th(r.strategy)}] ความเร็ว: {_score_badge(r.performance_score)} | โหลดหลัก (LCP): {_fmt_ms(r.lab_lcp_ms)}"
            for r in rows
        ]
        embed = build_status_embed(
            "ประวัติความเร็วหน้าเว็บย้อนหลัง",
            "\n".join(lines) if lines else f"ไม่พบประวัติความเร็วสำหรับ {url}",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(PerformanceCog(bot))

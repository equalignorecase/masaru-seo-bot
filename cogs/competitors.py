"""Competitor Analysis Slash Commands: /competitor add, remove, list, analyze, compare."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_AI, COLOR_INFO
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from ui.embeds import build_status_embed
from utils.security import SSRFError, validate_url_static
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class CompetitorCog(commands.Cog):
    competitor = app_commands.Group(
        name="competitor", description="จัดการและวิเคราะห์เว็บไซต์คู่แข่งจากหน้าสาธารณะ"
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @competitor.command(name="add", description="เพิ่มโดเมนคู่แข่ง")
    @guild_only_check()
    async def comp_add(
        self, interaction: discord.Interaction, url: str, name: str | None = None
    ) -> None:
        try:
            validated = validate_url_static(url, block_shopify_sensitive_paths=False)
            domain = extract_domain(validated)
        except (SSRFError, ValueError) as exc:
            await interaction.response.send_message(f"URL ไม่ถูกต้อง: {exc}", ephemeral=True)
            return

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            await repo.add_competitor(
                website.id, name=name or domain, domain=domain, base_url=validated
            )
        await interaction.response.send_message(f"เพิ่มคู่แข่ง `{name or domain}` ({domain}) แล้ว")

    @competitor.command(name="remove", description="ลบโดเมนคู่แข่ง")
    @guild_only_check()
    async def comp_remove(self, interaction: discord.Interaction, domain: str) -> None:
        cleaned = extract_domain(domain)
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            ok = await repo.remove_competitor(website.id, cleaned)
        msg = f"ลบคู่แข่ง `{cleaned}` แล้ว" if ok else f"ไม่พบคู่แข่ง `{cleaned}`"
        await interaction.response.send_message(msg, ephemeral=not ok)

    @competitor.command(name="list", description="แสดงรายการคู่แข่งทั้งหมด")
    @guild_only_check()
    async def comp_list(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            comps = await repo.list_competitors(website.id) if website else []
        lines = [f"- **{c.name}** — `{c.domain}` ({c.base_url})" for c in comps]
        embed = build_status_embed(
            "Configured Competitors",
            "\n".join(lines) if lines else "ยังไม่มีรายการคู่แข่ง ใช้ `/competitor add` เพื่อเพิ่ม",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)

    @competitor.command(name="analyze", description="วิเคราะห์หน้าเว็บสาธารณะของคู่แข่ง")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 15.0)
    async def comp_analyze(
        self,
        interaction: discord.Interaction,
        competitor_url: str,
        keyword: str | None = None,
    ) -> None:
        await self._run_comparison(interaction, competitor_url=competitor_url, masaru_url=None, keyword=keyword)

    @competitor.command(name="compare", description="เปรียบเทียบหน้าเว็บ MASARU กับหน้าเว็บคู่แข่ง")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 15.0)
    async def comp_compare(
        self,
        interaction: discord.Interaction,
        masaru_url: str,
        competitor_url: str,
        keyword: str | None = None,
    ) -> None:
        await self._run_comparison(
            interaction, competitor_url=competitor_url, masaru_url=masaru_url, keyword=keyword
        )

    async def _run_comparison(
        self,
        interaction: discord.Interaction,
        *,
        competitor_url: str,
        masaru_url: str | None,
        keyword: str | None,
    ) -> None:
        if not self.bot.settings.competitor_analysis_enabled:
            await interaction.response.send_message("ฟีเจอร์ Competitor Analysis ถูกปิดอยู่", ephemeral=True)
            return

        await interaction.response.defer()
        try:
            comp_domain = extract_domain(competitor_url)
        except ValueError as exc:
            await interaction.followup.send(f"URL คู่แข่งไม่ถูกต้อง: {exc}", ephemeral=True)
            return

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            comp = await repo.add_competitor(
                website.id, name=comp_domain, domain=comp_domain, base_url=f"https://{comp_domain}"
            )
            try:
                result = await self.bot.competitor_analyzer.compare_pages(
                    repo,
                    website.id,
                    comp.id,
                    competitor_url=competitor_url,
                    masaru_url=masaru_url,
                    keyword=keyword,
                )
            except Exception as exc:
                await interaction.followup.send(f"วิเคราะห์คู่แข่งไม่สำเร็จ: {exc}", ephemeral=True)
                return

        obs = result["observations"]
        inf = result["ai_inference"] or {}
        c_obs = obs["competitor"]
        gaps = obs["factual_gaps"]

        obs_text = (
            f"Title: {c_obs['title'] or '(ไม่มี)'} ({c_obs['title_length']} chars)\n"
            f"Words: {c_obs['word_count']:,} | H2: {c_obs['h2_count']} | Internal Links: {c_obs['internal_links_count']}\n"
            f"Schema: {', '.join(c_obs['structured_data_types']) or '-'}"
        )
        topics = "\n".join(
            f"- {t}" for t in (inf.get("content_topics_to_consider") or gaps.get("competitor_h2_topics_not_in_masaru") or [])[:5]
        ) or "-"
        opps = "\n".join(f"- {o}" for o in (inf.get("onpage_seo_opportunities") or [])[:5]) or "-"

        embed = build_status_embed(
            f"Competitor Analysis: {comp_domain}",
            f"Source URL: {competitor_url}" + (f"\nMASARU URL: {masaru_url}" if masaru_url else ""),
            color=COLOR_AI,
            fields=[
                ("Factual On-page Observations", obs_text, False),
                ("Content Topics to Consider (Inference)", topics, False),
                ("On-page SEO Opportunities (Inference)", opps, False),
            ],
            footer=f"Source: {result['source']} | อ้างอิง Public HTML เท่านั้น ไม่ประเมินอันดับ/Traffic/Backlink คู่แข่ง",
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(CompetitorCog(bot))

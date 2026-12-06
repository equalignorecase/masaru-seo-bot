"""Keyword Tracking & Discovery Slash Commands."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from engine.cannibalization import detect_cannibalization
from engine.keyword_analyzer import discover_interesting_keywords, summarize_keywords
from engine.opportunity_engine import find_keyword_opportunities
from engine.url_analyzer import analyze_wrong_landing_page
from ui.embeds import build_status_embed
from ui.labels import label_opportunity_type
from utils.datetime import comparison_windows

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class KeywordCog(commands.Cog):
    keyword = app_commands.Group(name="keyword", description="ติดตาม วิเคราะห์ และค้นหาโอกาส Keyword")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    async def _keyword_autocomplete(
        self, _interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                return []
            kws = await repo.list_keywords(website.id, tracked_only=False, limit=100)
        q_lower = current.lower()
        return [
            app_commands.Choice(name=k.query[:100], value=k.query[:100])
            for k in kws
            if q_lower in k.query.lower()
        ][:25]

    @keyword.command(name="add", description="เพิ่ม Keyword เข้าสู่ระบบติดตาม")
    @guild_only_check()
    @app_commands.choices(
        priority=[
            app_commands.Choice(name="High", value="high"),
            app_commands.Choice(name="Medium", value="medium"),
            app_commands.Choice(name="Low", value="low"),
        ]
    )
    async def kw_add(
        self,
        interaction: discord.Interaction,
        query: str,
        target_url: str | None = None,
        priority: str = "medium",
        category: str | None = None,
        alert_threshold: float | None = None,
    ) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            await repo.add_or_update_keyword(
                website.id,
                query,
                priority=priority,
                category=category,
                target_url=target_url,
                alert_threshold=alert_threshold,
                is_tracked=True,
            )
        await interaction.response.send_message(
            f"เพิ่ม Keyword `{query}` (Priority: {priority}) เรียบร้อยแล้ว"
            + (f"\nTarget URL: {target_url}" if target_url else "")
        )

    @keyword.command(name="remove", description="ลบ Keyword ออกจากการติดตาม")
    @guild_only_check()
    @app_commands.autocomplete(query=_keyword_autocomplete)
    async def kw_remove(self, interaction: discord.Interaction, query: str) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            removed = await repo.remove_keyword(website.id, query)
        msg = f"ลบ Keyword `{query}` แล้ว" if removed else f"ไม่พบ Keyword `{query}` ในระบบ"
        await interaction.response.send_message(msg, ephemeral=not removed)

    @keyword.command(name="list", description="แสดงรายการ Keyword ที่กำลังติดตาม")
    @guild_only_check()
    async def kw_list(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            kws = await repo.list_keywords(website.id, tracked_only=True, limit=30)
            lines: list[str] = []
            for k in kws:
                target = await repo.get_keyword_primary_target(k.id)
                t_str = f" → {target.target_url}" if target else " (ยังไม่ตั้ง Target URL)"
                lines.append(f"- **[{k.priority.upper()}]** `{k.query}`{t_str}")

        desc = "\n".join(lines) if lines else "ยังไม่มี Keyword ที่ติดตาม ใช้ `/keyword add` เพื่อเพิ่ม"
        embed = build_status_embed("Tracked Keywords", desc, color=COLOR_INFO)
        await interaction.response.send_message(embed=embed)

    @keyword.command(name="target", description="กำหนด Target URL ให้กับ Keyword")
    @guild_only_check()
    @app_commands.autocomplete(query=_keyword_autocomplete)
    async def kw_target(
        self, interaction: discord.Interaction, query: str, target_url: str
    ) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            await repo.add_or_update_keyword(website.id, query, target_url=target_url)
        await interaction.response.send_message(
            f"กำหนด Target URL สำหรับ `{query}` เป็น `{target_url}` แล้ว"
        )

    @keyword.command(name="inspect", description="ดูรายละเอียดและ URL ที่ได้รับ Impressions ของ Keyword")
    @guild_only_check()
    @app_commands.autocomplete(query=_keyword_autocomplete)
    async def kw_inspect(
        self, interaction: discord.Interaction, query: str, days: int = 28
    ) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword_url")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC ในฐานข้อมูล", ephemeral=True)
                return
            start_d = latest - timedelta(days=max(1, days) - 1)
            rows = await repo.get_daily_metrics(
                website.id,
                start_date=start_d,
                end_date=latest,
                aggregation_level="keyword_url",
                query=query,
            )
            kw_obj = await repo.get_keyword_by_query(website.id, query)
            target = await repo.get_keyword_primary_target(kw_obj.id) if kw_obj else None
            res = analyze_wrong_landing_page(
                keyword=query,
                target_url=target.target_url if target else None,
                keyword_url_rows=rows,
                min_impressions=self.bot.settings.min_impressions,
                non_target_share_threshold=self.bot.settings.wrong_url_impression_share_threshold,
            )

        url_lines = [
            f"- {u['url']}\n  Clicks: {u['clicks']:,} | Imp: {u['impressions']:,} ({u['impression_share']*100:.0f}%) | Pos: {u['average_position']:.1f}"
            for u in res.get("urls", [])[:5]
        ]
        embed = build_status_embed(
            f"Keyword Inspection: {query}",
            f"สถานะ Landing Page: **{res['status']}**\nTarget URL: {res.get('expected_url') or 'Target URL Not Configured'}",
            color=COLOR_WARNING if res["is_wrong_url"] else COLOR_INFO,
            fields=[
                ("Observed URLs", "\n".join(url_lines) if url_lines else "ไม่พบข้อมูล URL", False)
            ],
            footer="Average Position เป็นค่าเฉลี่ยจาก GSC ไม่ใช่ Live Ranking",
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="history", description="ดูประวัติอันดับเฉลี่ยย้อนหลังของ Keyword")
    @guild_only_check()
    @app_commands.autocomplete(query=_keyword_autocomplete)
    async def kw_history(
        self, interaction: discord.Interaction, query: str, days: int = 14
    ) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC", ephemeral=True)
                return
            start_d = latest - timedelta(days=max(1, min(90, days)) - 1)
            rows = await repo.get_daily_metrics(
                website.id,
                start_date=start_d,
                end_date=latest,
                aggregation_level="keyword",
                query=query,
            )
        lines = [
            f"`{r.metric_date}` | Pos {r.average_position:.1f} | Clicks {r.clicks:,} | Imp {r.impressions:,}"
            for r in rows[-15:]
        ]
        embed = build_status_embed(
            f"Keyword History: {query}",
            "\n".join(lines) if lines else "ไม่พบประวัติของ Keyword นี้ในช่วงเวลาที่ระบุ",
            color=COLOR_INFO,
            footer="Average Position เป็นค่าเฉลี่ยจาก Google Search Console",
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="discover", description="ค้นหา Keyword น่าสนใจอัตโนมัติจากข้อมูล GSC")
    @guild_only_check()
    async def kw_discover(self, interaction: discord.Interaction, days: int = 28) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC", ephemeral=True)
                return
            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, max(7, min(90, days)))
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword"
            )
            tracked = {k.query for k in await repo.list_keywords(website.id, tracked_only=True)}
            disc = discover_interesting_keywords(
                cur_rows,
                prev_rows,
                tracked_queries=tracked,
                min_impressions=50,
                low_ctr_threshold=self.bot.settings.low_ctr_threshold,
            )

        def _fmt(items: list[dict[str, object]]) -> str:
            if not items:
                return "-"
            return "\n".join(
                f"- `{i['query']}` (Pos {i['average_position']}, Imp {i['impressions']:,})"
                for i in items[:5]
            )

        embed = build_status_embed(
            "Automatic Keyword Discovery",
            f"ช่วงข้อมูล {cur_s} ถึง {cur_e} (ไม่สร้าง Search Volume ปลอม)",
            color=COLOR_INFO,
            fields=[
                ("New Keywords", _fmt(disc["newly_discovered"]), False),
                ("Page 2 (Pos 11-20)", _fmt(disc["page_two"]), False),
                ("High Imp / Low CTR", _fmt(disc["high_imp_low_ctr"]), False),
                ("Long-tail Opportunities", _fmt(disc["long_tail"]), False),
            ],
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="opportunities", description="จัดอันดับ Keyword Opportunities พร้อมเหตุผลคะแนน")
    @guild_only_check()
    async def kw_opportunities(self, interaction: discord.Interaction, days: int = 28) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC", ephemeral=True)
                return
            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, max(7, min(90, days)))
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword"
            )
            prios = {k.query: k.priority for k in await repo.list_keywords(website.id, tracked_only=False)}
            opps = find_keyword_opportunities(
                cur_rows,
                prev_rows,
                keyword_priorities=prios,
                min_impressions=self.bot.settings.min_impressions,
                low_ctr_threshold=self.bot.settings.low_ctr_threshold,
                limit=10,
            )

        lines = [
            f"**{idx}. `{o.query}`** — คะแนนโอกาส {o.opportunity_score}/100 ({label_opportunity_type(o.opportunity_type)})\n"
            f"   {o.rationale}"
            for idx, o in enumerate(opps, start=1)
        ]
        embed = build_status_embed(
            "คำค้นหาที่น่าดันอันดับ (Top Keyword Opportunities)",
            "\n".join(lines) if lines else "ยังไม่พบคำค้นหาที่ผ่านเกณฑ์จำนวนการมองเห็นขั้นต่ำ",
            color=COLOR_SUCCESS,
            footer="คะแนนโอกาสคำนวณจากจำนวนคนเห็น อันดับเฉลี่ย อัตราคลิก และการเติบโต (ไม่ใช่คะแนนจาก Google)",
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="rankings", description="แสดงอันดับเฉลี่ยของ Keywords ยอดนิยม")
    @guild_only_check()
    async def kw_rankings(self, interaction: discord.Interaction, days: int = 7) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC", ephemeral=True)
                return
            start_d = latest - timedelta(days=max(1, min(90, days)) - 1)
            rows = await repo.get_daily_metrics(
                website.id, start_date=start_d, end_date=latest, aggregation_level="keyword"
            )
            top = summarize_keywords(rows)[:15]
        lines = [
            f"`{k['query']}` — อันดับเฉลี่ย **{k['average_position']:.1f}** | คลิก {k['clicks']:,} | คนเห็น {k['impressions']:,} | อัตราคลิก {k['ctr']*100:.2f}%"
            for k in top
        ]
        embed = build_status_embed(
            f"อันดับคำค้นหายอดนิยม ({days} วันล่าสุด)",
            "\n".join(lines) if lines else "ไม่มีข้อมูล",
            color=COLOR_INFO,
            footer="อันดับเฉลี่ยจาก Google Search Console ไม่ใช่ผลค้นหาสดแบบเรียลไทม์",
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="wrong-url", description="ตรวจสอบ Keyword ที่ติดอันดับผิดหน้า (Wrong Landing Page)")
    @guild_only_check()
    async def kw_wrong_url(self, interaction: discord.Interaction, days: int = 28) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword_url")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC ระดับ Keyword+URL", ephemeral=True)
                return
            start_d = latest - timedelta(days=max(1, min(90, days)) - 1)
            rows = await repo.get_daily_metrics(
                website.id, start_date=start_d, end_date=latest, aggregation_level="keyword_url"
            )
            kws = await repo.list_keywords(website.id, tracked_only=True)
            wrong_items: list[str] = []
            not_configured = 0
            for k in kws:
                target = await repo.get_keyword_primary_target(k.id)
                if target is None:
                    not_configured += 1
                    continue
                kw_rows = [r for r in rows if r.query == k.query]
                res = analyze_wrong_landing_page(
                    keyword=k.query,
                    target_url=target.target_url,
                    keyword_url_rows=kw_rows,
                    min_impressions=self.bot.settings.min_impressions,
                    non_target_share_threshold=self.bot.settings.wrong_url_impression_share_threshold,
                )
                if res["is_wrong_url"]:
                    wrong_items.append(
                        f"- **`{k.query}`**\n  Expected: `{res['expected_url']}`\n  Observed: `{res['dominant_url']}` ({res['dominant_impression_share']*100:.0f}% imp)"
                    )

        desc = (
            "\n".join(wrong_items[:10])
            if wrong_items
            else "ไม่พบ Wrong Landing Page สำหรับ Keyword ที่ตั้ง Target URL ไว้"
        )
        if not_configured:
            desc += f"\n\n*มี {not_configured} Keyword ที่ยังไม่ได้ตั้ง Target URL (`Target URL Not Configured`)*"
        embed = build_status_embed(
            "Wrong Landing Page Report",
            desc,
            color=COLOR_WARNING if wrong_items else COLOR_SUCCESS,
        )
        await interaction.followup.send(embed=embed)

    @keyword.command(name="cannibalization", description="ตรวจสอบ Keyword ที่มีหลาย URL แข่งกัน")
    @guild_only_check()
    async def kw_cannibalization(self, interaction: discord.Interaction, days: int = 28) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword_url")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC ระดับ Keyword+URL", ephemeral=True)
                return
            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, max(7, min(90, days)))
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword_url"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword_url"
            )
            findings = detect_cannibalization(
                cur_rows,
                previous_keyword_url_rows=prev_rows,
                min_total_impressions=self.bot.settings.min_impressions,
            )

        lines: list[str] = []
        for f in findings[:8]:
            u_str = ", ".join(
                f"{u['url']} ({u['impression_share']*100:.0f}%)" for u in f["urls"][:2]
            )
            lines.append(
                f"- **[{f['level'].upper()}] `{f['keyword']}`** (Confidence: {f['confidence']})\n  {u_str}"
            )
        embed = build_status_embed(
            "Keyword Cannibalization Analysis",
            "\n".join(lines) if lines else "ไม่พบสัญญาณ Keyword Cannibalization ที่น่ากังวล",
            color=COLOR_WARNING if findings else COLOR_SUCCESS,
            footer="การมีหลาย URL ไม่ใช่ Cannibalization เสมอไป กรุณาตรวจสอบ Search Intent และ Canonical ก่อนแก้ไข",
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(KeywordCog(bot))

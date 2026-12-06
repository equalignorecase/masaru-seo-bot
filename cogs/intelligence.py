"""AI Intelligence Slash Commands: /ai analyze, recommend, optimize, content-gap, summary."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_AI, COLOR_INFO, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from engine.opportunity_engine import find_keyword_opportunities
from ui.embeds import build_recommendation_embed, build_status_embed
from ui.views import SEOTaskView
from utils.datetime import comparison_windows
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class IntelligenceCog(commands.Cog):
    ai = app_commands.Group(
        name="ai", description="วิเคราะห์และเสนอคำแนะนำ SEO ด้วย Gemini AI (แนะนำเท่านั้น ไม่แก้เว็บ)"
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @ai.command(name="analyze", description="วิเคราะห์ปัญหา SEO ของ Keyword หรือ URL และสร้าง Task")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    async def ai_analyze(
        self,
        interaction: discord.Interaction,
        keyword: str,
        url: str | None = None,
    ) -> None:
        await interaction.response.defer()
        snap_data: dict[str, object] = {}
        if url:
            try:
                domain = extract_domain(url)
                snap_data = await self.bot.crawler.crawl_page(url, allowed_domains=[domain])
            except Exception:
                snap_data = {}

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return

            payload = {
                "issue_type": "manual_ai_analysis",
                "severity": "medium",
                "keyword": keyword,
                "affected_url": url or website.base_url,
                "current_title": snap_data.get("title", ""),
                "current_description": snap_data.get("meta_description", ""),
                "headings": snap_data.get("headings", {}),
                "content_summary": snap_data.get("content_summary", ""),
                "evidence": {"requested_by": str(interaction.user.id)},
            }
            bundle = await self.bot.recommendation_engine.analyze_issue(repo, website.id, payload)
            data = bundle.analysis

            task = await repo.create_task(
                website.id,
                issue_type=str(data.get("issue_type", "manual_ai_analysis")),
                severity=str(data.get("severity", "medium")),
                keyword=keyword,
                affected_url=str(data.get("affected_url", url or "")),
                evidence=payload["evidence"],
                ai_recommendation=str(data.get("summary", "")),
                suggested_title=str(data.get("suggested_title", "")),
                suggested_description=str(data.get("suggested_description", "")),
            )

        embed = build_recommendation_embed(
            task_code=task.task_code,
            priority=str(data.get("severity", "medium")).title(),
            keyword=keyword,
            affected_url=str(data.get("affected_url", url or "-")),
            metrics_line=f"Search Intent: {data.get('search_intent', 'unknown')} | Confidence: {data.get('confidence', 'medium')}",
            problem_summary=str(data.get("summary", "")),
            current_title=str(data.get("current_title", "")),
            suggested_title=str(data.get("suggested_title", "")),
            suggested_description=str(data.get("suggested_description", "")),
            rationale="; ".join(data.get("possible_causes", [])[:3]),
            additional_recommendations=list(data.get("recommendations", []))[:5],
            status="Pending",
            source=bundle.source,
        )
        view = SEOTaskView(task.task_code, target_url=task.affected_url)
        await interaction.followup.send(embed=embed, view=view)

    @ai.command(name="recommend", description="สร้างคำแนะนำสำหรับ Open Issue ล่าสุด")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    async def ai_recommend(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            issues = await repo.list_open_issues(website.id, limit=1)
            if not issues:
                await interaction.followup.send(
                    "ยังไม่มี Open SEO Issue ในระบบ (รัน `/sync now` หรือ `/audit site` ก่อน)",
                    ephemeral=True,
                )
                return
            top_issue = issues[0]
            payload = {
                "issue_type": top_issue.issue_type,
                "severity": top_issue.severity,
                "keyword": top_issue.keyword or "",
                "affected_url": top_issue.affected_url or website.base_url,
                "summary": top_issue.summary,
            }
            bundle = await self.bot.recommendation_engine.analyze_issue(
                repo, website.id, payload, issue_id=top_issue.id
            )
            data = bundle.analysis
            task = await repo.create_task(
                website.id,
                issue_type=top_issue.issue_type,
                severity=top_issue.severity,
                keyword=top_issue.keyword,
                affected_url=top_issue.affected_url,
                ai_recommendation=str(data.get("summary", "")),
                suggested_title=str(data.get("suggested_title", "")),
                suggested_description=str(data.get("suggested_description", "")),
                issue_id=top_issue.id,
            )

        embed = build_recommendation_embed(
            task_code=task.task_code,
            priority=task.severity.title(),
            keyword=task.keyword or "-",
            affected_url=task.affected_url or "-",
            metrics_line=f"Issue Type: {task.issue_type}",
            problem_summary=str(data.get("summary", top_issue.summary)),
            current_title=str(data.get("current_title", "")),
            suggested_title=str(data.get("suggested_title", "")),
            suggested_description=str(data.get("suggested_description", "")),
            rationale="; ".join(data.get("possible_causes", [])[:2]),
            additional_recommendations=list(data.get("recommendations", []))[:5],
            status="Pending",
            source=bundle.source,
        )
        view = SEOTaskView(task.task_code, target_url=task.affected_url)
        await interaction.followup.send(embed=embed, view=view)

    @ai.command(
        name="optimize",
        description="เสนอตัวเลือก SEO Title และ Meta Description 1-3 รูปแบบ (แนะนำเท่านั้น ไม่แก้เว็บ)",
    )
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    async def ai_optimize(
        self, interaction: discord.Interaction, url: str, keyword: str
    ) -> None:
        await interaction.response.defer()
        try:
            domain = extract_domain(url)
            snap = await self.bot.crawler.crawl_page(url, allowed_domains=[domain])
        except Exception as exc:
            await interaction.followup.send(f"ไม่สามารถอ่านหน้าเว็บเพื่อสร้างคำแนะนำได้: {exc}", ephemeral=True)
            return

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            out, source = await self.bot.recommendation_engine.suggest_metadata(
                repo,
                website.id,
                {
                    "affected_url": snap["final_url"],
                    "keyword": keyword,
                    "page_type": snap.get("page_type", "other"),
                    "current_title": snap.get("title", ""),
                    "current_description": snap.get("meta_description", ""),
                    "headings": snap.get("headings", {}),
                    "content_summary": snap.get("content_summary", ""),
                },
            )
            first = out.variants[0]
            task = await repo.create_task(
                website.id,
                issue_type="metadata_optimization",
                severity="medium",
                keyword=keyword,
                affected_url=snap["final_url"],
                ai_recommendation=first.rationale,
                suggested_title=first.title,
                suggested_description=first.description,
            )

        fields: list[tuple[str, str, bool]] = [
            ("Title ปัจจุบัน", out.current_title or "(ไม่มี)", False),
            ("Meta Description ปัจจุบัน", out.current_description or "(ไม่มี)", False),
        ]
        for idx, v in enumerate(out.variants[:3], start=1):
            warn = f"\n*หมายเหตุ: {v.length_warning}*" if v.length_warning else ""
            fields.append(
                (
                    f"ตัวเลือกที่ {idx}",
                    f"**Title ({v.title_length} chars):** `{v.title}`\n"
                    f"**Desc ({v.description_length} chars):** `{v.description}`\n"
                    f"**เหตุผล:** {v.rationale}{warn}",
                    False,
                )
            )
        embed = build_status_embed(
            f"Metadata Suggestions — {task.task_code}",
            f"Keyword: `{keyword}` | Page Type: `{out.page_type}` | Intent: `{out.search_intent}`",
            color=COLOR_AI,
            fields=fields,
            footer=f"Source: {source} | คำสั่งนี้สร้างคำแนะนำเท่านั้น ผู้ใช้คัดลอกไปใส่ใน Shopify Admin เอง",
        )
        view = SEOTaskView(task.task_code, target_url=snap["final_url"])
        await interaction.followup.send(embed=embed, view=view)

    @ai.command(name="content-gap", description="วิเคราะห์โอกาส Content Gap จากข้อมูล GSC")
    @guild_only_check()
    async def ai_content_gap(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send("ยังไม่มีข้อมูล GSC สำหรับวิเคราะห์ Content Gap", ephemeral=True)
                return
            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, 28)
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword"
            )
            opps = find_keyword_opportunities(cur_rows, prev_rows, min_impressions=100, limit=8)

        lines = [
            f"- **`{o.query}`** ({o.opportunity_type}, Score {o.opportunity_score}) — {o.rationale}"
            for o in opps
        ]
        embed = build_status_embed(
            "Content Gap & Keyword Opportunities",
            "\n".join(lines) if lines else "ยังไม่พบโอกาสใหม่ในช่วง 28 วันล่าสุด",
            color=COLOR_INFO,
        )
        await interaction.followup.send(embed=embed)

    @ai.command(name="summary", description="สรุปสถานะและประเด็น SEO สำคัญเป็นภาษาไทย")
    @guild_only_check()
    async def ai_summary(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            issues = await repo.list_open_issues(website.id, limit=10)
            tasks = await repo.list_tasks(website.id, limit=10)
            latest = await repo.get_latest_metric_date(website.id, "site")
            cutoff = (latest - timedelta(days=6)) if latest else None

        pending_tasks = sum(1 for t in tasks if t.status == "pending")
        monitoring_tasks = sum(1 for t in tasks if t.status == "monitoring")
        embed = build_status_embed(
            "MASARU SEO Executive Summary",
            f"ข้อมูลล่าสุดถึง: `{latest.isoformat() if latest else 'N/A'}`"
            + (f" (7 วันเริ่ม {cutoff})" if cutoff else ""),
            color=COLOR_WARNING if issues else COLOR_AI,
            fields=[
                ("Open Issues", str(len(issues)), True),
                ("Pending Tasks", str(pending_tasks), True),
                ("Monitoring Tasks", str(monitoring_tasks), True),
                (
                    "Top Priorities",
                    "\n".join(f"- [{i.severity.upper()}] {i.title}" for i in issues[:5])
                    or "ไม่พบปัญหาเร่งด่วน",
                    False,
                ),
            ],
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(IntelligenceCog(bot))

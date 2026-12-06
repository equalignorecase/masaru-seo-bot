"""AI Intelligence Slash Commands: /ai analyze, recommend, optimize, content-gap, summary."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from app.constants import COLOR_AI, COLOR_INFO, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.models.tasks import SEOTask
from database.repositories.seo_repo import SEORepository
from engine.opportunity_engine import find_keyword_opportunities
from ui.embeds import build_recommendation_embed, build_status_embed
from ui.labels import label_issue_type, label_opportunity_type
from ui.pagination import EmbedPaginatorView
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

    async def _issue_keyword_autocomplete(
        self, _interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                return []
            issues = await repo.list_open_issues(website.id, limit=50)
        cur = current.lower()
        seen: set[str] = set()
        choices: list[app_commands.Choice[str]] = []
        for iss in issues:
            kw = (iss.keyword or "").strip()
            if kw and kw not in seen and cur in kw.lower():
                seen.add(kw)
                choices.append(
                    app_commands.Choice(
                        name=f"{kw} ({label_issue_type(iss.issue_type)})"[:100],
                        value=kw[:100],
                    )
                )
        return choices[:25]

    @ai.command(
        name="recommend",
        description="ให้ AI วิเคราะห์หน้าเว็บจริงของปัญหา SEO และเสนอ Title/คำอธิบายพร้อมจุดแก้บน Shopify",
    )
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    @app_commands.autocomplete(keyword=_issue_keyword_autocomplete)
    async def ai_recommend(
        self, interaction: discord.Interaction, keyword: str | None = None
    ) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            issues = await repo.list_open_issues(website.id, limit=50)
            if not issues:
                await interaction.followup.send(
                    "ยังไม่มีประเด็น SEO ที่เปิดอยู่ในระบบ (รัน `/sync now` หรือ `/audit site` ก่อน)",
                    ephemeral=True,
                )
                return

            top_issue = None
            if keyword:
                kw_clean = keyword.strip().lower()
                top_issue = next(
                    (i for i in issues if (i.keyword or "").strip().lower() == kw_clean), None
                )
                if top_issue is None:
                    await interaction.followup.send(
                        f"ไม่พบประเด็น SEO ที่เปิดอยู่สำหรับคำค้นหา `{keyword}`", ephemeral=True
                    )
                    return
            else:
                # Prefer an open issue that does not have a Task created yet
                existing_issue_ids = set(
                    (
                        await session.execute(
                            select(SEOTask.issue_id).where(SEOTask.issue_id.is_not(None))
                        )
                    )
                    .scalars()
                    .all()
                )
                top_issue = next(
                    (i for i in issues if i.id not in existing_issue_ids), issues[0]
                )

            # Retroactively resolve real GSC ranking URL if missing on older issues
            resolved_url = top_issue.affected_url
            if (not resolved_url or not resolved_url.startswith("http")) and top_issue.keyword:
                dom_url = await repo.get_dominant_url_for_keyword(website.id, top_issue.keyword)
                if dom_url:
                    resolved_url = dom_url
                    top_issue.affected_url = dom_url
            target_url = (
                resolved_url
                if resolved_url and resolved_url.startswith("http")
                else website.base_url
            )

            # Crawl live page so Gemini sees real current Title, Meta Description, H1, content
            snap_data: dict[str, object] = {}
            if target_url and target_url.startswith(("http://", "https://")):
                try:
                    domain = extract_domain(target_url)
                    snap_data = await self.bot.crawler.crawl_page(
                        target_url, allowed_domains=[domain], check_robots=True
                    )
                except Exception:
                    snap_data = {}

            payload = {
                "issue_type": top_issue.issue_type,
                "severity": top_issue.severity,
                "keyword": top_issue.keyword or "",
                "affected_url": target_url,
                "page_type": snap_data.get("page_type", "other"),
                "current_title": snap_data.get("title", ""),
                "current_description": snap_data.get("meta_description", ""),
                "headings": snap_data.get("headings", {}),
                "content_summary": snap_data.get("content_summary", ""),
                "summary": top_issue.summary,
                "evidence": json.loads(top_issue.evidence_json or "{}"),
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
                affected_url=target_url,
                evidence=payload["evidence"],
                ai_recommendation=str(data.get("summary", "")),
                suggested_title=str(data.get("suggested_title", "")),
                suggested_description=str(data.get("suggested_description", "")),
                issue_id=top_issue.id,
            )

        embed = build_recommendation_embed(
            task_code=task.task_code,
            priority=task.severity,
            keyword=task.keyword or "-",
            affected_url=target_url or "-",
            metrics_line=f"**ประเภทปัญหา:** {label_issue_type(task.issue_type)}",
            problem_summary=str(data.get("summary", top_issue.summary)),
            current_title=str(data.get("current_title") or snap_data.get("title") or ""),
            suggested_title=str(data.get("suggested_title", "")),
            suggested_description=str(data.get("suggested_description", "")),
            rationale="; ".join(data.get("possible_causes", [])[:2]),
            additional_recommendations=list(data.get("recommendations", []))[:5],
            status="pending",
            source=bundle.source,
        )
        view = SEOTaskView(task.task_code, target_url=target_url)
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

    @ai.command(
        name="content-gap",
        description="วิเคราะห์แผนคอนเทนต์เจาะลึกด้วย Gemini AI + ตาราง 30 คำค้นหาพร้อม URL และไฟล์ CSV",
    )
    @guild_only_check()
    @app_commands.checks.cooldown(1, 15.0)
    async def ai_content_gap(
        self, interaction: discord.Interaction, days: int = 28, limit: int = 30
    ) -> None:
        await interaction.response.defer()
        clamped_days = max(7, min(90, days))
        clamped_limit = max(10, min(50, limit))

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.followup.send("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            latest = await repo.get_latest_metric_date(website.id, "keyword")
            if latest is None:
                await interaction.followup.send(
                    "ยังไม่มีข้อมูล GSC สำหรับวิเคราะห์ Content Gap (รัน `/sync now` ก่อน)",
                    ephemeral=True,
                )
                return

            (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, clamped_days)
            cur_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
            )
            prev_rows = await repo.get_daily_metrics(
                website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword"
            )
            kw_url_rows = await repo.get_daily_metrics(
                website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword_url"
            )

            # Map each keyword to its dominant ranking URL
            url_impressions: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
            for r in kw_url_rows:
                if r.query and r.page_url:
                    url_impressions[r.query][r.page_url] += r.impressions
            dominant_url_map = {
                q: max(urls.items(), key=lambda kv: kv[1])[0]
                for q, urls in url_impressions.items()
                if urls
            }

            opps = find_keyword_opportunities(
                cur_rows, prev_rows, min_impressions=100, limit=clamped_limit
            )
            for o in opps:
                o.page_url = dominant_url_map.get(o.query)

            if not opps:
                await interaction.followup.send(
                    f"ยังไม่พบคำค้นหาโอกาสใหม่ในช่วง {clamped_days} วันล่าสุด", ephemeral=True
                )
                return

            ai_payload = {
                "period": f"{cur_s} to {cur_e}",
                "website_url": website.base_url,
                "opportunities": [
                    {
                        "query": o.query,
                        "page_url": o.page_url or "",
                        "type": o.opportunity_type,
                        "score": o.opportunity_score,
                        "impressions": o.impressions,
                        "clicks": o.clicks,
                        "ctr_pct": round(o.ctr * 100, 2),
                        "average_position": o.average_position,
                    }
                    for o in opps[:20]
                ],
            }
            ai_plan, source = await self.bot.recommendation_engine.analyze_content_gap(
                repo, website.id, ai_payload
            )

        # Page 1: Deep AI Content Strategy Embed
        prio_lines = "\n".join(f"{i}. {a}" for i, a in enumerate(ai_plan.priority_actions[:5], 1)) or "-"
        page_imp_lines: list[str] = []
        for p in ai_plan.page_improvements[:4]:
            adds = "; ".join(p.recommended_additions[:2])
            page_imp_lines.append(f"• **`{p.target_keyword}`** ({p.page_url})\n  {adds}")
        article_lines: list[str] = []
        for art in ai_plan.new_article_ideas[:4]:
            h2s = ", ".join(art.suggested_h2_topics[:3])
            kws = ", ".join(art.target_keywords[:3])
            article_lines.append(
                f"• **{art.title}**\n  คำเป้าหมาย: `{kws}` | หัวข้อย่อย: {h2s}"
            )

        src_label = "Gemini AI" if source == "gemini" else "Rule-based Fallback"
        embeds: list[discord.Embed] = [
            build_status_embed(
                f"แผนปรับปรุงคอนเทนต์เจาะลึก (Content Gap — {clamped_days} วัน)",
                ai_plan.executive_summary,
                color=COLOR_AI,
                fields=[
                    ("ลำดับสิ่งที่ควรทำก่อน", prio_lines, False),
                    (
                        "หน้าสินค้า / หมวดหมู่เดิมที่ควรเติมเนื้อหา",
                        "\n".join(page_imp_lines) or "-",
                        False,
                    ),
                    (
                        "หัวข้อบทความใหม่ที่ควรเขียน",
                        "\n".join(article_lines) or "-",
                        False,
                    ),
                ],
                footer=f"หน้า 1 | Source: {src_label} | กด 'ถัดไป' เพื่อดูตาราง {len(opps)} คำค้นหาพร้อม URL + โหลด CSV ด้านบน",
            )
        ]

        # Pages 2..N: Paginated Keyword Opportunities (10 per page)
        per_page = 10
        for start_idx in range(0, len(opps), per_page):
            chunk = opps[start_idx : start_idx + per_page]
            lines: list[str] = []
            for idx, o in enumerate(chunk, start=start_idx + 1):
                url_part = f"\n   หน้าเว็บ: {o.page_url}" if o.page_url else ""
                lines.append(
                    f"**{idx}. `{o.query}`** — คะแนน {o.opportunity_score}/100 ({label_opportunity_type(o.opportunity_type)})\n"
                    f"   อันดับเฉลี่ย {o.average_position:.1f} | คนเห็น {o.impressions:,} | คลิก {o.clicks:,} | CTR {o.ctr*100:.2f}%{url_part}"
                )
            embeds.append(
                build_status_embed(
                    f"รายการคำค้นหาโอกาส ({start_idx + 1}–{start_idx + len(chunk)} จาก {len(opps)})",
                    "\n\n".join(lines),
                    color=COLOR_INFO,
                    footer=f"ช่วงข้อมูล {cur_s} ถึง {cur_e} | ข้อมูลทั้งหมดอยู่ในไฟล์ CSV ที่แนบมาด้วย",
                )
            )

        # Build UTF-8 BOM CSV so Thai opens cleanly in Excel on Windows & macOS
        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(
            ["Rank", "Keyword", "Type", "Opportunity Score", "Impressions", "Clicks", "CTR (%)", "Avg Position", "Ranking URL", "Rationale"]
        )
        for idx, o in enumerate(opps, start=1):
            writer.writerow(
                [
                    idx,
                    o.query,
                    label_opportunity_type(o.opportunity_type),
                    o.opportunity_score,
                    o.impressions,
                    o.clicks,
                    round(o.ctr * 100, 2),
                    o.average_position,
                    o.page_url or "",
                    o.rationale,
                ]
            )
        csv_file = discord.File(
            io.BytesIO(csv_buf.getvalue().encode("utf-8-sig")),
            filename="content_gap_opportunities.csv",
        )

        view = EmbedPaginatorView(embeds, author_id=interaction.user.id, timeout=600.0)
        await interaction.followup.send(embed=embeds[0], view=view, file=csv_file)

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

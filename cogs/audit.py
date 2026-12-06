"""Technical SEO Audit Slash Commands: /audit page, site, issues, links, metadata."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from cogs.permissions import guild_only_check
from database.repositories.seo_repo import SEORepository
from engine.rule_engine import SEORuleEngine
from services.sitemap import SitemapService
from ui.embeds import build_status_embed
from ui.labels import label_severity
from utils.security import SSRFError
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class AuditCog(commands.Cog):
    audit = app_commands.Group(name="audit", description="ตรวจสอบ Technical SEO จากหน้าเว็บไซต์สาธารณะ")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    @audit.command(name="page", description="ตรวจสอบ On-page Technical SEO ของหน้าเว็บที่ระบุ")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 5.0)
    async def audit_page(self, interaction: discord.Interaction, url: str) -> None:
        await interaction.response.defer()
        try:
            domain = extract_domain(url)
            snap = await self.bot.crawler.crawl_page(
                url, allowed_domains=[domain], check_robots=True, check_broken_links=True
            )
        except (SSRFError, ValueError) as exc:
            await interaction.followup.send(f"URL ไม่ผ่านการตรวจสอบความปลอดภัย: {exc}", ephemeral=True)
            return
        except Exception as exc:
            await interaction.followup.send(f"ไม่สามารถเข้าถึงหน้าเว็บได้: {exc}", ephemeral=True)
            return

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website:
                page = await repo.get_or_create_page(
                    website.id, snap["final_url"], page_type=snap.get("page_type", "other")
                )
                await repo.save_page_snapshot(page, snap)

        issues = SEORuleEngine().evaluate_technical_snapshots([snap])
        issue_text = "\n".join(f"- [{i.severity.upper()}] {i.title}" for i in issues) or "ไม่พบปัญหาหลัก"
        js_note = "\n*คำเตือน: หน้านี้อาจใช้ JavaScript Rendering เนื้อหาบางส่วนอาจอ่านไม่ได้จาก HTML Crawler*" if snap.get("js_rendering_warning") else ""

        embed = build_status_embed(
            "Page Technical SEO Audit",
            f"URL: {snap['final_url']} (HTTP {snap['http_status']}){js_note}",
            color=COLOR_WARNING if issues else COLOR_SUCCESS,
            fields=[
                ("Title", f"{snap.get('title') or '(ไม่มี)'} ({len(snap.get('title') or '')} ตัวอักษร)", False),
                ("Meta Description", f"{(snap.get('meta_description') or '(ไม่มี)')[:300]} ({len(snap.get('meta_description') or '')} ตัวอักษร)", False),
                ("H1 / Words", f"H1: {len(snap.get('h1') or [])} | Words: {snap.get('word_count', 0)}", True),
                ("Canonical", snap.get("canonical_url") or "(ไม่มี)", True),
                ("Images Missing Alt", f"{snap.get('images_missing_alt', 0)}/{snap.get('images_total', 0)}", True),
                ("Structured Data", ", ".join(snap.get("structured_data_types") or []) or "ไม่พบ JSON-LD", True),
                ("Detected Issues", issue_text, False),
            ],
        )
        await interaction.followup.send(embed=embed)

    @audit.command(name="site", description="สแกน Sitemap และตรวจสอบ Technical SEO แบบ Batch")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 30.0)
    async def audit_site(self, interaction: discord.Interaction, max_pages: int = 15) -> None:
        await interaction.response.defer()
        base_url = self.bot.settings.website_url
        if not base_url:
            await interaction.followup.send("กรุณาตั้งค่า WEBSITE_URL ใน .env ก่อน", ephemeral=True)
            return

        limit = max(1, min(max_pages, self.bot.settings.crawler_max_pages))
        domain = extract_domain(base_url)
        sitemap_urls = await self.bot.crawler.robots.discover_sitemaps(base_url)
        sm_service = SitemapService(
            user_agent=self.bot.settings.crawler_user_agent,
            timeout=float(self.bot.settings.crawler_request_timeout),
            max_urls=limit * 3,
        )
        sm_result = await sm_service.discover_urls(sitemap_urls, allowed_domain=domain)
        targets = sm_service.prioritize_urls(sm_result["urls"], limit=limit) or [base_url]
        snapshots = await self.bot.crawler.crawl_batch(targets, allowed_domains=[domain], max_pages=limit)
        valid_snaps = [s for s in snapshots if s.get("http_status", 0) > 0]
        issues = SEORuleEngine().evaluate_technical_snapshots(valid_snaps)

        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website:
                for snap in valid_snaps:
                    page = await repo.get_or_create_page(
                        website.id,
                        snap["final_url"],
                        page_type=snap.get("page_type", "other"),
                        in_sitemap=True,
                    )
                    await repo.save_page_snapshot(page, snap)
                await repo.save_technical_audit(
                    website.id,
                    audit_scope="site",
                    pages_crawled=len(valid_snaps),
                    issues=[
                        {
                            "page_url": i.affected_url or base_url,
                            "issue_type": i.issue_type,
                            "severity": i.severity,
                            "details": i.summary,
                            "fingerprint": i.fingerprint,
                        }
                        for i in issues
                    ],
                    summary={"sitemaps_checked": sm_result["sitemaps_checked"], "by_type": sm_result["by_page_type"]},
                )

        by_issue: dict[str, int] = {}
        for iss in issues:
            by_issue[iss.issue_type] = by_issue.get(iss.issue_type, 0) + 1
        issue_lines = "\n".join(f"- {k}: {v}" for k, v in by_issue.items()) or "ไม่พบปัญหา Technical SEO"

        embed = build_status_embed(
            "Site Technical SEO Audit Summary",
            f"สแกนสำเร็จ {len(valid_snaps)}/{len(targets)} หน้า (จาก Sitemap {len(sm_result['urls'])} URLs)",
            color=COLOR_WARNING if issues else COLOR_SUCCESS,
            fields=[("Issues Summary", issue_lines, False)],
        )
        await interaction.followup.send(embed=embed)

    @audit.command(name="issues", description="แสดงรายการ Technical & SEO Issues ที่เปิดอยู่")
    @guild_only_check()
    async def audit_issues(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            issues = await repo.list_open_issues(website.id, limit=15) if website else []
        lines = [
            f"- **[{label_severity(i.severity)}]** {i.title}\n  {i.summary}" for i in issues
        ]
        embed = build_status_embed(
            "รายการประเด็น SEO ที่รอแก้ไข",
            "\n".join(lines) if lines else "ไม่พบประเด็น SEO ที่เปิดอยู่ในขณะนี้",
            color=COLOR_WARNING if lines else COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)

    @audit.command(name="links", description="ตรวจสอบ Internal Links และ Broken Links บนหน้าเว็บ")
    @guild_only_check()
    @app_commands.checks.cooldown(1, 10.0)
    async def audit_links(self, interaction: discord.Interaction, url: str) -> None:
        await interaction.response.defer()
        try:
            domain = extract_domain(url)
            snap = await self.bot.crawler.crawl_page(
                url, allowed_domains=[domain], check_robots=True, check_broken_links=True, max_links_to_check=20
            )
        except Exception as exc:
            await interaction.followup.send(f"ตรวจสอบลิงก์ไม่สำเร็จ: {exc}", ephemeral=True)
            return

        broken = snap.get("broken_links") or []
        broken_text = (
            "\n".join(f"- {b['url']} (HTTP {b['status']})" for b in broken[:10])
            or "ไม่พบลิงก์เสียในช่วงที่ตรวจสอบ"
        )
        embed = build_status_embed(
            "ผลการตรวจสอบลิงก์บนหน้าเว็บ",
            f"หน้าเว็บ: {snap['final_url']}",
            color=COLOR_WARNING if broken else COLOR_SUCCESS,
            fields=[
                ("ลิงก์ภายในเว็บ (Internal Links)", f"{snap.get('internal_links_count', 0)} ลิงก์", True),
                ("ลิงก์ออกนอกเว็บ (External Links)", f"{snap.get('external_links_count', 0)} ลิงก์", True),
                ("ลิงก์เสียที่พบ (สุ่มตรวจสูงสุด 20 ลิงก์)", broken_text, False),
            ],
            footer="ระบบข้ามลิงก์ตะกร้า/ชำระเงิน/บัญชี (/cart, /checkout, /account) โดยอัตโนมัติ",
        )
        await interaction.followup.send(embed=embed)

    @audit.command(name="metadata", description="ตรวจสอบ Title, Meta Description, Canonical และ Open Graph")
    @guild_only_check()
    async def audit_metadata(self, interaction: discord.Interaction, url: str) -> None:
        await interaction.response.defer()
        try:
            domain = extract_domain(url)
            snap = await self.bot.crawler.crawl_page(url, allowed_domains=[domain], check_robots=True)
        except Exception as exc:
            await interaction.followup.send(f"ไม่สามารถอ่าน Metadata ได้: {exc}", ephemeral=True)
            return

        og = snap.get("open_graph") or {}
        embed = build_status_embed(
            "Metadata Audit",
            f"URL: {snap['final_url']} ({snap.get('page_type', 'other')})",
            color=COLOR_INFO,
            fields=[
                ("Title", f"{snap.get('title') or '(ว่าง)'} [{len(snap.get('title') or '')} chars]", False),
                ("Meta Description", f"{snap.get('meta_description') or '(ว่าง)'} [{len(snap.get('meta_description') or '')} chars]", False),
                ("Canonical", snap.get("canonical_url") or "(ไม่มี)", False),
                ("Meta Robots / X-Robots", f"{snap.get('meta_robots') or '-'} / {snap.get('x_robots_tag') or '-'}", False),
                ("og:title", og.get("og:title", "(ไม่มี)"), False),
            ],
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(AuditCog(bot))

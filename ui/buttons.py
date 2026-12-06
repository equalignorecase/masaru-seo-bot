"""Persistent DynamicItem Buttons for SEO Task workflow (survive bot restarts)."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import TYPE_CHECKING

import discord

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING, TaskStatus
from database.repositories.seo_repo import SEORepository
from engine.performance_analyzer import aggregate_metrics
from ui.embeds import build_recommendation_embed, build_status_embed
from ui.labels import label_issue_type, label_task_status
from ui.modals import TaskNoteModal
from utils.datetime import local_today
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

_BUTTON_STYLES: dict[str, tuple[str, discord.ButtonStyle]] = {
    "start": ("เริ่มแก้ไข", discord.ButtonStyle.primary),
    "details": ("ดูข้อมูลเพิ่มเติม", discord.ButtonStyle.secondary),
    "copy": ("แสดงข้อความสำหรับคัดลอก", discord.ButtonStyle.secondary),
    "fixed": ("แก้ไขแล้ว", discord.ButtonStyle.success),
    "note": ("เพิ่มหมายเหตุ", discord.ButtonStyle.secondary),
    "dismiss": ("ข้ามรายการ", discord.ButtonStyle.danger),
}


class TaskActionButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"masaru:task:(?P<action>start|details|copy|fixed|note|dismiss):(?P<code>[A-Z0-9\-]+)",
):
    """Persistent task action button routed by custom_id."""

    def __init__(self, action: str, task_code: str) -> None:
        label, style = _BUTTON_STYLES[action]
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"masaru:task:{action}:{task_code}",
            )
        )
        self.action = action
        self.task_code = task_code

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        _item: discord.ui.Item[discord.ui.View],
        match: re.Match[str],
    ) -> TaskActionButton:
        return cls(action=match["action"], task_code=match["code"])

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: MasaruSEOBot = interaction.client  # type: ignore[assignment]

        if self.action == "note":
            await interaction.response.send_modal(TaskNoteModal(bot, self.task_code))
            return

        if self.action == "copy":
            async with bot.db.session() as session:
                repo = SEORepository(session)
                task = await repo.get_task_by_code(self.task_code)
                if task is None:
                    await interaction.response.send_message(
                        f"ไม่พบงาน `{self.task_code}`", ephemeral=True
                    )
                    return
                parts = [f"**ข้อความสำหรับคัดลอกไปใส่ใน Shopify ({task.task_code})**"]
                if task.suggested_title:
                    parts.append(f"**SEO Title:**\n```\n{task.suggested_title}\n```")
                if task.suggested_description:
                    parts.append(f"**Meta Description:**\n```\n{task.suggested_description}\n```")
                if len(parts) == 1:
                    parts.append("ยังไม่มีข้อความ Title/Description ที่แนะนำสำหรับงานนี้")
                await interaction.response.send_message("\n".join(parts), ephemeral=True)
            return

        if self.action == "details":
            async with bot.db.session() as session:
                repo = SEORepository(session)
                task = await repo.get_task_by_code(self.task_code)
                if task is None:
                    await interaction.response.send_message(
                        f"ไม่พบงาน `{self.task_code}`", ephemeral=True
                    )
                    return
                evidence = json.loads(task.evidence_json or "{}")
                ev_text = "\n".join(f"- {k}: {v}" for k, v in evidence.items()) or "ไม่มีข้อมูลเพิ่มเติม"
                embed = build_status_embed(
                    f"รายละเอียดงาน {task.task_code}",
                    task.ai_recommendation or "ไม่มีคำแนะนำเพิ่มเติม",
                    color=COLOR_INFO,
                    fields=[
                        ("สถานะ", task.status, True),
                        ("ความรุนแรง", task.severity, True),
                        ("การตรวจสอบหน้าเว็บ", str(task.metadata_verification_detail or "ยังไม่ตรวจสอบ"), False),
                        ("หลักฐาน (Evidence)", ev_text[:1000], False),
                    ],
                )
                await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        # State-changing actions (start, fixed, dismiss)
        await interaction.response.defer(ephemeral=True)
        async with bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(self.task_code)
            if task is None:
                await interaction.followup.send(f"ไม่พบงาน `{self.task_code}`", ephemeral=True)
                return

            if self.action == "start":
                try:
                    await repo.transition_task_status(
                        task,
                        TaskStatus.IN_PROGRESS,
                        actor_user_id=interaction.user.id,
                        detail="Started via Discord button",
                    )
                except ValueError as exc:
                    await interaction.followup.send(str(exc), ephemeral=True)
                    return
                await interaction.followup.send(
                    f"เปลี่ยนสถานะงาน `{task.task_code}` เป็น **In Progress** แล้ว", ephemeral=True
                )
                return

            if self.action == "dismiss":
                try:
                    await repo.transition_task_status(
                        task,
                        TaskStatus.DISMISSED,
                        actor_user_id=interaction.user.id,
                        detail="Dismissed via Discord button",
                    )
                except ValueError as exc:
                    await interaction.followup.send(str(exc), ephemeral=True)
                    return
                await interaction.followup.send(
                    f"ข้ามรายการงาน `{task.task_code}` (Dismissed) แล้ว", ephemeral=True
                )
                return

            if self.action == "fixed":
                await handle_mark_task_fixed(bot, repo, task, interaction.user.id)
                verify_msg = task.metadata_verification_detail or "ไม่สามารถตรวจสอบหน้าเว็บได้ในขณะนี้"
                embed = build_status_embed(
                    f"บันทึกการแก้ไขงาน {task.task_code} แล้ว",
                    "เปลี่ยนสถานะเป็น **Monitoring** เพื่อเริ่มติดตามผลในช่วง 7, 14 และ 28 วัน",
                    color=COLOR_SUCCESS if task.metadata_verified else COLOR_WARNING,
                    fields=[
                        ("ผลการตรวจสอบหน้าเว็บจริง (แยกจากการกดปุ่ม)", verify_msg, False),
                    ],
                )
                await interaction.followup.send(embed=embed, ephemeral=True)


async def handle_mark_task_fixed(
    bot: MasaruSEOBot,
    repo: SEORepository,
    task: object,
    actor_user_id: int,
) -> None:
    """Record baseline metrics, re-crawl target page to verify metadata separately, and start monitoring."""
    from database.models.tasks import SEOTask

    assert isinstance(task, SEOTask)

    # 1. Capture 28-day baseline metrics from DB
    end_d = local_today(bot.settings.app_timezone)
    start_d = end_d - timedelta(days=27)
    rows = []
    if task.keyword:
        rows = await repo.get_daily_metrics(
            task.website_id,
            start_date=start_d,
            end_date=end_d,
            aggregation_level="keyword",
            query=task.keyword,
        )
    elif task.affected_url and task.affected_url.startswith("http"):
        rows = await repo.get_daily_metrics(
            task.website_id,
            start_date=start_d,
            end_date=end_d,
            aggregation_level="url",
            page_url=task.affected_url,
        )
    agg = aggregate_metrics(rows)

    # 2. Fetch prior snapshot (before) and live page (after) for independent verification
    title_before: str | None = None
    desc_before: str | None = None
    title_after: str | None = None
    desc_after: str | None = None

    if task.affected_url and task.affected_url.startswith(("http://", "https://")):
        prev_snap = await repo.get_latest_page_snapshot(task.website_id, task.affected_url)
        if prev_snap:
            title_before = prev_snap.title
            desc_before = prev_snap.meta_description
        try:
            domain = extract_domain(task.affected_url)
            live = await bot.crawler.crawl_page(
                task.affected_url, allowed_domains=[domain], check_robots=True
            )
            title_after = live.get("title")
            desc_after = live.get("meta_description")
            page = await repo.get_or_create_page(
                task.website_id, task.affected_url, page_type=live.get("page_type", "other")
            )
            await repo.save_page_snapshot(page, live)

            changed = (title_before != title_after) or (desc_before != desc_after)
            if title_before is None and title_after:
                task.metadata_verified = True
                task.metadata_verification_detail = (
                    f"ดึงข้อมูลหน้าเว็บสำเร็จ (Title ปัจจุบัน: {title_after[:120]}) — ไม่มี Snapshot เดิมสำหรับเปรียบเทียบ"
                )
            elif changed:
                task.metadata_verified = True
                task.metadata_verification_detail = "ยืนยันแล้ว: ตรวจพบการเปลี่ยนแปลง Title หรือ Meta Description บนหน้าเว็บจริง"
            else:
                task.metadata_verified = False
                task.metadata_verification_detail = (
                    "ยังไม่พบการเปลี่ยนแปลง Title/Description บนหน้าเว็บจริงเมื่อเทียบกับ Snapshot ก่อนหน้า "
                    "(อาจเกิดจาก Cache หรือยังไม่ได้บันทึกบน Shopify)"
                )
        except Exception as exc:
            task.metadata_verified = False
            task.metadata_verification_detail = f"ไม่สามารถตรวจสอบหน้าเว็บอัตโนมัติได้: {exc}"
    else:
        task.metadata_verified = None
        task.metadata_verification_detail = "งานนี้ไม่มี URL เฉพาะเจาะจงสำหรับตรวจสอบ Metadata"

    await repo.save_task_baseline(
        task.id,
        {
            "baseline_start_date": start_d,
            "baseline_end_date": end_d,
            "clicks": agg.clicks,
            "impressions": agg.impressions,
            "ctr": agg.ctr,
            "average_position": agg.average_position,
            "observed_urls": [task.affected_url] if task.affected_url else [],
            "title_before": title_before,
            "description_before": desc_before,
            "title_after": title_after,
            "description_after": desc_after,
        },
    )

    if TaskStatus(task.status) in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS):
        await repo.transition_task_status(
            task,
            TaskStatus.FIXED,
            actor_user_id=actor_user_id,
            detail="Marked as fixed by user",
        )
    await repo.transition_task_status(
        task,
        TaskStatus.MONITORING,
        actor_user_id=actor_user_id,
        detail="Baseline captured; 7/14/28-day monitoring started",
    )


class AlertAnalyzeButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"masaru:alert:analyze:(?P<issue_id>[0-9]+)",
):
    """Persistent button on alert cards to ask Gemini AI for a plain-Thai fix & create a Task."""

    def __init__(self, issue_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="ให้ AI ช่วยคิดวิธีแก้",
                style=discord.ButtonStyle.primary,
                custom_id=f"masaru:alert:analyze:{issue_id}",
            )
        )
        self.issue_id = issue_id

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        _item: discord.ui.Item[discord.ui.View],
        match: re.Match[str],
    ) -> AlertAnalyzeButton:
        return cls(issue_id=int(match["issue_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        from database.models.intelligence import SEOIssue
        from ui.views import SEOTaskView

        bot: MasaruSEOBot = interaction.client  # type: ignore[assignment]
        await interaction.response.defer()

        async with bot.db.session() as session:
            repo = SEORepository(session)
            issue = await session.get(SEOIssue, self.issue_id)
            if issue is None:
                await interaction.followup.send("ไม่พบรายการแจ้งเตือนนี้ในฐานข้อมูลแล้ว", ephemeral=True)
                return

            website = await repo.get_primary_website()
            resolved_url = issue.affected_url
            if (not resolved_url or not resolved_url.startswith("http")) and issue.keyword:
                dom_url = await repo.get_dominant_url_for_keyword(issue.website_id, issue.keyword)
                if dom_url:
                    resolved_url = dom_url
                    issue.affected_url = dom_url
            target_url = (
                resolved_url
                if resolved_url and resolved_url.startswith("http")
                else (website.base_url if website else "")
            )

            snap_data: dict[str, object] = {}
            if target_url and target_url.startswith(("http://", "https://")):
                try:
                    domain = extract_domain(target_url)
                    snap_data = await bot.crawler.crawl_page(
                        target_url, allowed_domains=[domain], check_robots=True
                    )
                except Exception:
                    snap_data = {}

            payload = {
                "issue_type": issue.issue_type,
                "severity": issue.severity,
                "keyword": issue.keyword or "",
                "affected_url": target_url,
                "page_type": snap_data.get("page_type", "other"),
                "current_title": snap_data.get("title", ""),
                "current_description": snap_data.get("meta_description", ""),
                "headings": snap_data.get("headings", {}),
                "content_summary": snap_data.get("content_summary", ""),
                "summary": issue.summary,
                "evidence": json.loads(issue.evidence_json or "{}"),
            }
            bundle = await bot.recommendation_engine.analyze_issue(
                repo, issue.website_id, payload, issue_id=issue.id
            )
            data = bundle.analysis
            task = await repo.create_task(
                issue.website_id,
                issue_type=issue.issue_type,
                severity=issue.severity,
                keyword=issue.keyword,
                affected_url=target_url,
                evidence=payload["evidence"],
                ai_recommendation=str(data.get("summary", "")),
                suggested_title=str(data.get("suggested_title", "")),
                suggested_description=str(data.get("suggested_description", "")),
                issue_id=issue.id,
            )

        embed = build_recommendation_embed(
            task_code=task.task_code,
            priority=task.severity,
            keyword=task.keyword or "-",
            affected_url=target_url or "-",
            metrics_line=f"**ประเภทปัญหา:** {label_issue_type(task.issue_type)}",
            problem_summary=str(data.get("summary", issue.summary)),
            current_title=str(data.get("current_title") or snap_data.get("title") or ""),
            suggested_title=str(data.get("suggested_title", "")),
            suggested_description=str(data.get("suggested_description", "")),
            rationale="; ".join(data.get("possible_causes", [])[:2]),
            additional_recommendations=list(data.get("recommendations", []))[:5],
            status=label_task_status(task.status),
            source=bundle.source,
        )
        view = SEOTaskView(task.task_code, target_url=target_url)
        await interaction.followup.send(embed=embed, view=view)

"""SEO Task Management & Before/After Performance Slash Commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING, TaskStatus
from cogs.permissions import guild_only_check
from database.models.tasks import TaskBaseline, TaskNote, TaskPerformanceReview
from database.repositories.seo_repo import SEORepository
from ui.buttons import handle_mark_task_fixed
from ui.embeds import build_status_embed
from ui.labels import label_issue_type, label_severity, label_task_status
from ui.views import SEOTaskView
from utils.datetime import format_local

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class TaskCog(commands.Cog):
    task = app_commands.Group(name="task", description="จัดการงานปรับปรุง SEO และติดตามผล Before/After")

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    async def _task_autocomplete(
        self, _interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                return []
            tasks = await repo.list_tasks(website.id, limit=25)
        cur = current.upper()
        return [
            app_commands.Choice(
                name=f"{t.task_code} [{t.status}] {(t.keyword or t.issue_type)[:50]}",
                value=t.task_code,
            )
            for t in tasks
            if cur in t.task_code
        ][:25]

    @task.command(name="list", description="แสดงรายการงาน SEO ตามสถานะ")
    @guild_only_check()
    @app_commands.choices(
        status=[
            app_commands.Choice(name="ทั้งหมด", value="all"),
            app_commands.Choice(name="Pending", value="pending"),
            app_commands.Choice(name="In Progress", value="in_progress"),
            app_commands.Choice(name="Monitoring", value="monitoring"),
            app_commands.Choice(name="Completed", value="completed"),
            app_commands.Choice(name="Dismissed", value="dismissed"),
        ]
    )
    async def task_list(self, interaction: discord.Interaction, status: str = "all") -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            website = await repo.get_primary_website()
            if website is None:
                await interaction.response.send_message("ยังไม่ได้ตั้งค่าเว็บไซต์", ephemeral=True)
                return
            tasks = await repo.list_tasks(
                website.id, status=None if status == "all" else status, limit=20
            )

        lines = [
            f"- **`{t.task_code}`** [{label_task_status(t.status)} | {label_severity(t.severity)}] "
            f"{t.keyword or label_issue_type(t.issue_type)}"
            for t in tasks
        ]
        embed = build_status_embed(
            f"รายการงาน SEO ({label_task_status(status) if status != 'all' else 'ทั้งหมด'})",
            "\n".join(lines) if lines else "ไม่มีรายการงาน SEO ในสถานะนี้",
            color=COLOR_INFO,
        )
        await interaction.response.send_message(embed=embed)

    @task.command(name="inspect", description="ดูรายละเอียดงาน SEO พร้อมปุ่มจัดการ")
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_inspect(self, interaction: discord.Interaction, task_code: str) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.response.send_message(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            notes = list(
                (
                    await session.execute(
                        select(TaskNote).where(TaskNote.task_id == task.id).limit(5)
                    )
                ).scalars().all()
            )

        notes_str = "\n".join(f"- {n.note_text}" for n in notes) or "ไม่มีหมายเหตุ"
        embed = build_status_embed(
            f"SEO Task: {task.task_code}",
            task.ai_recommendation or "ไม่มีคำแนะนำเพิ่มเติม",
            color=COLOR_INFO,
            fields=[
                ("Status / Severity", f"{task.status} / {task.severity}", True),
                ("Keyword", task.keyword or "-", True),
                ("URL", task.affected_url or "-", False),
                ("Suggested Title", task.suggested_title or "-", False),
                ("Suggested Description", task.suggested_description or "-", False),
                ("Metadata Verification", task.metadata_verification_detail or "ยังไม่ตรวจสอบ", False),
                ("Notes", notes_str, False),
            ],
            footer=f"Created: {format_local(task.created_at, self.bot.settings.app_timezone)}",
        )
        view = SEOTaskView(task.task_code, target_url=task.affected_url)
        await interaction.response.send_message(embed=embed, view=view)

    @task.command(name="start", description="เริ่มดำเนินงาน SEO (เปลี่ยนเป็น In Progress)")
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_start(self, interaction: discord.Interaction, task_code: str) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.response.send_message(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            try:
                await repo.transition_task_status(
                    task, TaskStatus.IN_PROGRESS, actor_user_id=interaction.user.id
                )
            except ValueError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return
        await interaction.response.send_message(
            f"เปลี่ยนสถานะ `{task.task_code}` เป็น **In Progress** แล้ว"
        )

    @task.command(
        name="fixed",
        description="บันทึกว่าแก้ไขบน Shopify แล้ว เก็บ Baseline ตรวจสอบหน้าเว็บจริง และเริ่ม Monitoring",
    )
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_fixed(self, interaction: discord.Interaction, task_code: str) -> None:
        await interaction.response.defer()
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.followup.send(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            await handle_mark_task_fixed(self.bot, repo, task, interaction.user.id)
            verify_detail = task.metadata_verification_detail or "-"
            verified = task.metadata_verified

        embed = build_status_embed(
            f"บันทึกการแก้ไข {task.task_code} และเริ่มติดตามผลแล้ว",
            "สถานะ: **Monitoring** (ติดตามผลย้อนหลังเทียบ 7, 14 และ 28 วัน)",
            color=COLOR_SUCCESS if verified else COLOR_WARNING,
            fields=[("ผลการตรวจสอบหน้าเว็บจริง", verify_detail, False)],
        )
        await interaction.followup.send(embed=embed)

    @task.command(name="dismiss", description="ข้ามรายการงาน SEO")
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_dismiss(self, interaction: discord.Interaction, task_code: str) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.response.send_message(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            try:
                await repo.transition_task_status(
                    task, TaskStatus.DISMISSED, actor_user_id=interaction.user.id
                )
            except ValueError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return
        await interaction.response.send_message(f"ข้ามรายการ `{task.task_code}` แล้ว")

    @task.command(name="note", description="เพิ่มหมายเหตุในงาน SEO")
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_note(
        self, interaction: discord.Interaction, task_code: str, note: str
    ) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.response.send_message(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            await repo.add_task_note(task.id, interaction.user.id, note)
        await interaction.response.send_message(f"เพิ่มหมายเหตุใน `{task.task_code}` แล้ว", ephemeral=True)

    @task.command(name="results", description="ดูผลเปรียบเทียบ Before & After (7/14/28 วัน) ของงาน SEO")
    @guild_only_check()
    @app_commands.autocomplete(task_code=_task_autocomplete)
    async def task_results(self, interaction: discord.Interaction, task_code: str) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(task_code)
            if task is None:
                await interaction.response.send_message(f"ไม่พบงาน `{task_code}`", ephemeral=True)
                return
            baseline = (
                await session.execute(select(TaskBaseline).where(TaskBaseline.task_id == task.id))
            ).scalar_one_or_none()
            reviews = list(
                (
                    await session.execute(
                        select(TaskPerformanceReview)
                        .where(TaskPerformanceReview.task_id == task.id)
                        .order_by(TaskPerformanceReview.window_days.asc())
                    )
                ).scalars().all()
            )

        fields: list[tuple[str, str, bool]] = []
        if baseline:
            fields.append(
                (
                    "Baseline (ก่อนแก้ไข)",
                    f"Clicks: {baseline.clicks:,} | Imp: {baseline.impressions:,} | "
                    f"CTR: {baseline.ctr*100:.2f}% | Pos: {baseline.average_position:.1f}\n"
                    f"Title Before: {baseline.title_before or '-'}\n"
                    f"Title After: {baseline.title_after or '-'}",
                    False,
                )
            )
        if reviews:
            for r in reviews:
                fields.append(
                    (
                        f"หลังแก้ไข {r.window_days} วัน — {r.outcome}",
                        f"Clicks: {r.before_clicks:,} → {r.after_clicks:,} | "
                        f"Imp: {r.before_impressions:,} → {r.after_impressions:,} | "
                        f"CTR: {r.before_ctr*100:.2f}% → {r.after_ctr*100:.2f}% | "
                        f"Pos: {r.before_position:.1f} → {r.after_position:.1f}",
                        False,
                    )
                )
        else:
            fields.append(("สถานะการติดตามผล", "Monitoring Pending (รอข้อมูลหลังแก้ไขครบ 7/14/28 วัน)", False))

        embed = build_status_embed(
            f"Before & After Performance — {task.task_code}",
            f"Keyword: {task.keyword or '-'} | URL: {task.affected_url or '-'}",
            color=COLOR_INFO,
            fields=fields,
            footer="หมายเหตุ: การเปลี่ยนแปลงอาจมีผลจาก Seasonality, Search Demand หรือ Google Updates ด้วย",
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(TaskCog(bot))

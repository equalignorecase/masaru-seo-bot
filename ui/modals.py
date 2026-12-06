"""Discord Modals for Task Note entry."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from database.repositories.seo_repo import SEORepository

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


class TaskNoteModal(discord.ui.Modal, title="เพิ่มหมายเหตุสำหรับงาน SEO"):
    note_input: discord.ui.TextInput[TaskNoteModal] = discord.ui.TextInput(
        label="รายละเอียดหมายเหตุ",
        style=discord.TextStyle.paragraph,
        placeholder="เช่น ปรับ Title และ Meta Description บน Shopify เรียบร้อยแล้ว",
        max_length=1000,
        required=True,
    )

    def __init__(self, bot: MasaruSEOBot, task_code: str) -> None:
        super().__init__()
        self.bot = bot
        self.task_code = task_code

    async def on_submit(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            repo = SEORepository(session)
            task = await repo.get_task_by_code(self.task_code)
            if task is None:
                await interaction.response.send_message(
                    f"ไม่พบงาน `{self.task_code}`", ephemeral=True
                )
                return
            await repo.add_task_note(task.id, interaction.user.id, str(self.note_input.value))

        await interaction.response.send_message(
            f"บันทึกหมายเหตุในงาน `{self.task_code}` เรียบร้อยแล้ว", ephemeral=True
        )

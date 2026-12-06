"""Persistent Discord Views for SEO Tasks and Alert Cards."""

from __future__ import annotations

import discord

from ui.buttons import AlertAnalyzeButton, TaskActionButton
from ui.embeds import build_help_embed


class HelpCenterView(discord.ui.View):
    """Clean 3-tab switcher for /help and /seo help."""

    def __init__(self, active_tab: str = "daily") -> None:
        super().__init__(timeout=600.0)
        self._set_active(active_tab)

    def _set_active(self, tab: str) -> None:
        self.btn_daily.style = (
            discord.ButtonStyle.primary if tab == "daily" else discord.ButtonStyle.secondary
        )
        self.btn_all.style = (
            discord.ButtonStyle.primary if tab == "all" else discord.ButtonStyle.secondary
        )
        self.btn_glossary.style = (
            discord.ButtonStyle.primary if tab == "glossary" else discord.ButtonStyle.secondary
        )

    @discord.ui.button(label="ใช้บ่อย", style=discord.ButtonStyle.primary)
    async def btn_daily(
        self, interaction: discord.Interaction, _button: discord.ui.Button[HelpCenterView]
    ) -> None:
        self._set_active("daily")
        await interaction.response.edit_message(embed=build_help_embed("daily"), view=self)

    @discord.ui.button(label="คำสั่งทั้งหมด", style=discord.ButtonStyle.secondary)
    async def btn_all(
        self, interaction: discord.Interaction, _button: discord.ui.Button[HelpCenterView]
    ) -> None:
        self._set_active("all")
        await interaction.response.edit_message(embed=build_help_embed("all"), view=self)

    @discord.ui.button(label="คำศัพท์ SEO", style=discord.ButtonStyle.secondary)
    async def btn_glossary(
        self, interaction: discord.Interaction, _button: discord.ui.Button[HelpCenterView]
    ) -> None:
        self._set_active("glossary")
        await interaction.response.edit_message(embed=build_help_embed("glossary"), view=self)


class SEOAlertView(discord.ui.View):
    """Persistent view attached to alert cards in #ranking-alerts."""

    def __init__(self, issue_id: int) -> None:
        super().__init__(timeout=None)
        self.add_item(AlertAnalyzeButton(issue_id))


class SEOTaskView(discord.ui.View):
    """Interactive view attached to AI Recommendation & Task embeds (persistent across restarts)."""

    def __init__(self, task_code: str, *, target_url: str | None = None) -> None:
        super().__init__(timeout=None)
        if target_url and target_url.startswith(("http://", "https://")):
            self.add_item(
                discord.ui.Button(
                    label="เปิดหน้าเว็บไซต์",
                    style=discord.ButtonStyle.link,
                    url=target_url,
                )
            )
        self.add_item(TaskActionButton("start", task_code))
        self.add_item(TaskActionButton("details", task_code))
        self.add_item(TaskActionButton("copy", task_code))
        self.add_item(TaskActionButton("fixed", task_code))
        self.add_item(TaskActionButton("note", task_code))
        self.add_item(TaskActionButton("dismiss", task_code))

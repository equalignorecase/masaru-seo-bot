"""Reusable Discord Embed Paginator View for large result sets."""

from __future__ import annotations

import discord


class EmbedPaginatorView(discord.ui.View):
    """Simple prev/next button paginator for lists of Discord embeds."""

    def __init__(self, embeds: list[discord.Embed], *, author_id: int, timeout: float = 180.0) -> None:
        super().__init__(timeout=timeout)
        self.embeds = embeds
        self.author_id = author_id
        self.index = 0
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        self.prev_button.disabled = self.index <= 0
        self.next_button.disabled = self.index >= len(self.embeds) - 1
        self.page_indicator.label = f"หน้า {self.index + 1}/{len(self.embeds)}"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "เฉพาะผู้เรียกคำสั่งเท่านั้นที่สามารถเปลี่ยนหน้าได้", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="ก่อนหน้า", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[EmbedPaginatorView]
    ) -> None:
        if self.index > 0:
            self.index -= 1
            self._sync_buttons()
        await interaction.response.edit_message(embed=self.embeds[self.index], view=self)

    @discord.ui.button(label="หน้า 1/1", style=discord.ButtonStyle.secondary, disabled=True)
    async def page_indicator(
        self, _interaction: discord.Interaction, _button: discord.ui.Button[EmbedPaginatorView]
    ) -> None:
        return

    @discord.ui.button(label="ถัดไป", style=discord.ButtonStyle.secondary)
    async def next_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[EmbedPaginatorView]
    ) -> None:
        if self.index < len(self.embeds) - 1:
            self.index += 1
            self._sync_buttons()
        await interaction.response.edit_message(embed=self.embeds[self.index], view=self)

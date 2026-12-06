"""Persistent Task View combining URL Link Button and DynamicItem action buttons."""

from __future__ import annotations

import discord

from ui.buttons import TaskActionButton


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

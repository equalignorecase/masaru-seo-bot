"""Shared Discord permission, guild allowlist, and error helpers for Cogs."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands

from utils.security import is_admin_member, is_guild_allowed

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot


def guild_only_check() -> app_commands.Check:
    """Restrict slash commands to the configured DISCORD_GUILD_ID allowlist."""

    async def predicate(interaction: discord.Interaction) -> bool:
        bot: MasaruSEOBot = interaction.client  # type: ignore[assignment]
        if not is_guild_allowed(interaction.guild_id, bot.settings.discord_guild_id):
            raise app_commands.CheckFailure("คำสั่งนี้ใช้งานได้เฉพาะใน Discord Server ที่ได้รับอนุญาตเท่านั้น")
        return True

    return app_commands.check(predicate)


def admin_role_check() -> app_commands.Check:
    """Restrict /settings and /sync commands to DISCORD_ADMIN_ROLE_ID (or Manage Guild)."""

    async def predicate(interaction: discord.Interaction) -> bool:
        bot: MasaruSEOBot = interaction.client  # type: ignore[assignment]
        if not is_guild_allowed(interaction.guild_id, bot.settings.discord_guild_id):
            raise app_commands.CheckFailure("คำสั่งนี้ใช้งานได้เฉพาะใน Discord Server ที่ได้รับอนุญาตเท่านั้น")

        member = interaction.user
        if not isinstance(member, discord.Member):
            raise app_commands.CheckFailure("คำสั่งนี้ต้องเรียกใช้ภายใน Discord Server")

        role_ids = [r.id for r in member.roles]
        has_manage = bool(member.guild_permissions.manage_guild)
        if not is_admin_member(role_ids, has_manage, bot.settings.discord_admin_role_id):
            raise app_commands.CheckFailure("คุณไม่มีสิทธิ์ Admin สำหรับคำสั่งนี้")
        return True

    return app_commands.check(predicate)

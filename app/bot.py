"""MASARU SEO Intelligence Discord Bot class wiring DB, Services, Engines, Cogs, and Scheduler."""

from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from app.config import Settings
from app.constants import COLOR_CRITICAL
from app.health import write_health_heartbeat
from database.repositories.seo_repo import SEORepository
from database.session import DatabaseManager
from engine.competitor_analyzer import CompetitorAnalyzer
from engine.recommendation_engine import RecommendationEngine
from jobs.scheduler import BotSchedulerManager
from services.crawler import CrawlerService
from services.gemini import GeminiService
from services.indexing import IndexingService
from services.pagespeed import PageSpeedService
from services.search_console import SearchConsoleService
from ui.buttons import AlertAnalyzeButton, TaskActionButton
from ui.embeds import build_status_embed
from utils.security import redact_secrets

logger = logging.getLogger("masaru.bot")

COG_EXTENSIONS: tuple[str, ...] = (
    "cogs.seo",
    "cogs.keywords",
    "cogs.audit",
    "cogs.indexing",
    "cogs.performance",
    "cogs.competitors",
    "cogs.intelligence",
    "cogs.tasks",
    "cogs.admin",
    "cogs.setup",
)


class MasaruSEOBot(commands.Bot):
    """Modular Monolith Discord Bot for MASARU Powertools SEO Intelligence."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        # Request minimal Discord intents (no privileged message_content/members needed for slash cmds)
        intents = discord.Intents.default()
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)

        self.settings = settings
        self.db = db

        # Services
        self.gsc = SearchConsoleService(settings)
        self.gemini = GeminiService(settings)
        self.crawler = CrawlerService(settings)
        self.indexing = IndexingService(settings, self.gsc)
        self.pagespeed = PageSpeedService(settings)

        # Engines
        self.recommendation_engine = RecommendationEngine(self.gemini)
        self.competitor_analyzer = CompetitorAnalyzer(self.crawler, self.gemini)

        # Scheduler
        self.scheduler = BotSchedulerManager(self)

        # Global slash command error handler
        self.tree.on_error = self.on_app_command_error  # type: ignore[method-assign]

    async def apply_runtime_config_updates(self, updates: dict[str, str]) -> Settings:
        """Persist updates to .env/.env.local, validate with Pydantic, and live-reload services."""
        from utils.env_manager import upsert_env_values

        # Validate candidate settings first before writing to disk
        merged = self.settings.model_dump()
        for key, val in updates.items():
            merged[key.lower()] = val
        new_settings = Settings.model_validate(merged)

        upsert_env_values(updates)
        self.settings = new_settings

        # Re-initialize dependent services cleanly with new settings
        self.gsc = SearchConsoleService(new_settings)
        self.gemini = GeminiService(new_settings)
        self.crawler = CrawlerService(new_settings)
        self.indexing = IndexingService(new_settings, self.gsc)
        self.pagespeed = PageSpeedService(new_settings)
        self.recommendation_engine = RecommendationEngine(self.gemini)
        self.competitor_analyzer = CompetitorAnalyzer(self.crawler, self.gemini)

        async with self.db.session() as session:
            repo = SEORepository(session)
            await repo.get_or_create_website(
                name=new_settings.app_name,
                base_url=new_settings.website_url or "https://unconfigured.invalid",
                gsc_property=new_settings.gsc_property or None,
                default_country=new_settings.gsc_default_country,
                timezone=new_settings.app_timezone,
            )

        return new_settings

    async def setup_hook(self) -> None:
        # Ensure primary website record exists
        async with self.db.session() as session:
            repo = SEORepository(session)
            await repo.get_or_create_website(
                name=self.settings.app_name,
                base_url=self.settings.website_url or "https://unconfigured.invalid",
                gsc_property=self.settings.gsc_property or None,
                default_country=self.settings.gsc_default_country,
                timezone=self.settings.app_timezone,
            )

        # Register persistent DynamicItems for Task & Alert buttons (survive restarts)
        self.add_dynamic_items(TaskActionButton, AlertAnalyzeButton)

        # Load all Cogs
        for ext in COG_EXTENSIONS:
            await self.load_extension(ext)
            logger.debug("Loaded cog extension: %s", ext)
        logger.info("Loaded %d command cogs.", len(COG_EXTENSIONS))

        # Sync slash commands to configured guild (fast); clear stale global commands ONCE
        if self.settings.discord_guild_id:
            guild = discord.Object(id=self.settings.discord_guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)

            async with self.db.session() as session:
                repo = SEORepository(session)
                already_cleared = await repo.get_bot_setting("global_commands_cleared")

            if already_cleared != "1":
                self.tree.clear_commands(guild=None)
                await self.tree.sync()
                async with self.db.session() as session:
                    await SEORepository(session).set_bot_setting("global_commands_cleared", "1")
                logger.info(
                    "Synced slash commands to guild %s (cleared global duplicates once)",
                    self.settings.discord_guild_id,
                )
            else:
                logger.info("Synced slash commands to guild %s", self.settings.discord_guild_id)
        else:
            await self.tree.sync()
            logger.info("Synced slash commands globally")

        # Start scheduler once (never duplicated on reconnect)
        self.scheduler.start()
        write_health_heartbeat(
            self.settings.health_file_path,
            status="healthy",
            discord_connected=False,
            scheduler_running=self.scheduler.running,
        )

    async def on_ready(self) -> None:
        logger.info("Connected to Discord as %s (ID: %s)", self.user, self.user.id if self.user else None)
        write_health_heartbeat(
            self.settings.health_file_path,
            status="healthy",
            discord_connected=True,
            scheduler_running=self.scheduler.running,
        )

    async def close(self) -> None:
        logger.info("Shutting down MASARU SEO Bot gracefully...")
        self.scheduler.shutdown()
        write_health_heartbeat(
            self.settings.health_file_path,
            status="stopping",
            discord_connected=False,
            scheduler_running=False,
        )
        await self.db.close()
        await super().close()

    async def send_to_channel(
        self,
        channel_id: int,
        *,
        embed: discord.Embed | None = None,
        content: str | None = None,
        file: discord.File | None = None,
        view: discord.ui.View | None = None,
    ) -> bool:
        """Safely send a message to a Discord text channel."""
        try:
            channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
            if isinstance(channel, discord.abc.Messageable):
                kwargs: dict[str, object] = {}
                if embed is not None:
                    kwargs["embed"] = embed
                if content is not None:
                    kwargs["content"] = redact_secrets(content)
                if file is not None:
                    kwargs["file"] = file
                if view is not None:
                    kwargs["view"] = view
                await channel.send(**kwargs)  # type: ignore[arg-type]
                return True
        except Exception as exc:
            logger.warning("Failed to send message to channel %s: %s", channel_id, exc)
        return False

    async def notify_system_error(self, summary: str) -> None:
        """Send critical redacted error alert to #system-logs channel without stack traces."""
        log_channel = self.settings.resolve_channel_id("system_logs")
        if not log_channel:
            return
        safe_msg = redact_secrets(
            summary,
            extra_secrets=[
                self.settings.discord_bot_token,
                self.settings.gemini_api_key,
                self.settings.pagespeed_api_key,
            ],
        )
        embed = build_status_embed("System Error", safe_msg[:1500], color=COLOR_CRITICAL)
        await self.send_to_channel(log_channel, embed=embed)

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        """User-friendly Thai error responses without leaking stack traces or credentials."""
        if isinstance(error, app_commands.CommandOnCooldown):
            msg = f"กรุณารออีก {error.retry_after:.1f} วินาทีก่อนเรียกคำสั่งนี้อีกครั้ง"
        elif isinstance(error, app_commands.CheckFailure):
            msg = str(error) or "คุณไม่มีสิทธิ์ใช้งานคำสั่งนี้"
        else:
            logger.exception("Unhandled slash command error: %s", error)
            msg = "เกิดข้อผิดพลาดระหว่างประมวลผลคำสั่ง กรุณาตรวจสอบ System Logs"

        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

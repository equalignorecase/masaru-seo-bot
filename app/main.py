"""Application entrypoint with startup config validation, DB init, and graceful shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys

from pydantic import ValidationError

from app.bot import MasaruSEOBot
from app.config import Settings
from database.session import DatabaseManager
from utils.logger import setup_logging


async def _async_main() -> int:
    try:
        settings = Settings()
    except ValidationError as exc:
        print("Configuration validation error (.env):", file=sys.stderr)
        print(exc, file=sys.stderr)
        return 1

    logger = setup_logging(log_level=settings.log_level)
    logger.info("Starting %s (env=%s, tz=%s)", settings.app_name, settings.app_env, settings.app_timezone)

    for warning in settings.startup_warnings():
        logger.warning("Startup check: %s", warning)

    if not settings.discord_bot_token:
        logger.error("DISCORD_BOT_TOKEN is missing. Please configure .env before starting the bot.")
        return 1

    db = DatabaseManager(settings.database_url)
    await db.create_all()

    bot = MasaruSEOBot(settings=settings, db=db)

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _request_shutdown() -> None:
        logger.info("Received shutdown signal.")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        # Windows event loop does not support add_signal_handler for SIGTERM
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, _request_shutdown)

    async with bot:
        bot_task = asyncio.create_task(bot.start(settings.discord_bot_token))
        stop_task = asyncio.create_task(stop_event.wait())
        done, pending = await asyncio.wait(
            {bot_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        if bot_task in done and bot_task.exception():
            raise bot_task.exception()  # type: ignore[misc]

    return 0


def run() -> None:
    try:
        exit_code = asyncio.run(_async_main())
    except KeyboardInterrupt:
        exit_code = 0
    raise SystemExit(exit_code)


if __name__ == "__main__":
    run()

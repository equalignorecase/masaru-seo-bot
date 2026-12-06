"""Structured logging setup with rotating file handler and secret redaction."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from utils.datetime import utc_now
from utils.security import redact_secrets


class RedactingJsonFormatter(logging.Formatter):
    """Structured JSON formatter that redacts sensitive tokens and credentials."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": utc_now().isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        extra_context = getattr(record, "context", None)
        if isinstance(extra_context, dict):
            payload["context"] = {
                k: redact_secrets(str(v)) for k, v in extra_context.items()
            }
        return json.dumps(payload, ensure_ascii=False)


class RedactingConsoleFormatter(logging.Formatter):
    """Minimal, readable console formatter with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        base = f"[{self.formatTime(record, '%H:%M:%S')}] [{record.levelname}] {record.getMessage()}"
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return redact_secrets(base)


class ConsoleNoiseFilter(logging.Filter):
    """Keep Terminal clean: allow app logs + warnings/errors, silence noisy library chatter."""

    _QUIET_PREFIXES = (
        "apscheduler",
        "discord",
        "alembic",
        "httpx",
        "httpcore",
        "google_genai",
        "googleapiclient",
        "urllib3",
        "matplotlib",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        # Suppress irrelevant Discord voice-library warnings (bot does not use voice)
        if record.name.startswith("discord") and (
            "PyNaCl is not installed" in msg or "davey is not installed" in msg
        ):
            return False
        if record.levelno >= logging.WARNING:
            return True
        return not record.name.startswith(self._QUIET_PREFIXES)


def setup_logging(
    log_level: str = "INFO",
    log_dir: str | Path = "./logs",
    log_filename: str = "masaru_seo_bot.log",
) -> logging.Logger:
    """Configure root logging with clean console and rotating JSON file output."""
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    root.handlers.clear()

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(RedactingConsoleFormatter())
    console_handler.addFilter(ConsoleNoiseFilter())
    root.addHandler(console_handler)

    file_handler = RotatingFileHandler(
        log_path / log_filename,
        maxBytes=5 * 1024 * 1024,  # 5 MB per file
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(RedactingJsonFormatter())
    root.addHandler(file_handler)

    # Prevent high-frequency scheduler heartbeat and HTTP internals from bloating log files
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
    logging.getLogger("apscheduler.scheduler").setLevel(logging.WARNING)
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    return logging.getLogger("masaru")

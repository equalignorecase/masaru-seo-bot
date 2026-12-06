"""Shared pytest fixtures for unit and integration tests (no external network calls)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.config import Settings
from database.session import DatabaseManager


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_seo.db"
    return Settings(
        app_env="test",
        discord_bot_token="test-token",
        discord_guild_id=123456789,
        discord_admin_role_id=987654321,
        website_url="https://masaru.example.com",
        gsc_property="sc-domain:masaru.example.com",
        gemini_api_key="test-gemini-key",
        gemini_model="gemini-2.5-flash",
        gemini_daily_request_budget=5,
        database_url=f"sqlite+aiosqlite:///{db_file}",
        health_file_path=str(tmp_path / "health.json"),
        crawler_delay_seconds=0.1,
        free_tier_only=True,
        demo_mode=False,
    )


@pytest.fixture
async def db_manager(test_settings: Settings) -> AsyncIterator[DatabaseManager]:
    manager = DatabaseManager(test_settings.database_url)
    await manager.create_all()
    try:
        yield manager
    finally:
        await manager.close()

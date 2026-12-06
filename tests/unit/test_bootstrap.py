"""Unit tests for cross-platform scripts/bootstrap.py preflight checks."""

from __future__ import annotations

from pathlib import Path

from scripts.bootstrap import _env_has_token, _resolve_env_file, _write_token_to_env


def test_bootstrap_env_token_helpers(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.local"
    env_file.write_text("APP_ENV=development\nDISCORD_BOT_TOKEN=\n", encoding="utf-8")

    assert _resolve_env_file(tmp_path) == env_file
    assert _env_has_token(env_file) is False

    _write_token_to_env(env_file, "dummy-token-123")
    assert _env_has_token(env_file) is True
    assert "DISCORD_BOT_TOKEN=dummy-token-123" in env_file.read_text(encoding="utf-8")

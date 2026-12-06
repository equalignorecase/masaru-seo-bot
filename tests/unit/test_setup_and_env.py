"""Unit tests for env_manager (.env/.env.local atomic updates) and GSC JSON validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utils.env_manager import (
    resolve_active_env_path,
    save_gsc_credentials_json,
    upsert_env_values,
)


def test_resolve_active_env_path_prefers_env_local_when_only_it_exists(tmp_path: Path) -> None:
    assert resolve_active_env_path(tmp_path) == tmp_path / ".env"

    (tmp_path / ".env.local").write_text("DISCORD_BOT_TOKEN=abc\n", encoding="utf-8")
    assert resolve_active_env_path(tmp_path) == tmp_path / ".env.local"

    (tmp_path / ".env").write_text("DISCORD_BOT_TOKEN=xyz\n", encoding="utf-8")
    assert resolve_active_env_path(tmp_path) == tmp_path / ".env"


def test_upsert_env_values_preserves_comments_and_updates_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.local"
    env_file.write_text(
        "# Comment line\nWEBSITE_URL=https://old.example.com\nLOG_LEVEL=INFO\n",
        encoding="utf-8",
    )

    upsert_env_values(
        {
            "WEBSITE_URL": "https://masaru.example.com",
            "GEMINI_MODEL": "gemini-2.5-flash",
        },
        env_path=env_file,
    )
    content = env_file.read_text(encoding="utf-8")
    assert "# Comment line" in content
    assert "WEBSITE_URL=https://masaru.example.com" in content
    assert "LOG_LEVEL=INFO" in content
    assert "GEMINI_MODEL=gemini-2.5-flash" in content


def test_save_gsc_credentials_json_validation(tmp_path: Path) -> None:
    valid_sa = json.dumps(
        {
            "type": "service_account",
            "client_email": "bot@proj.iam.gserviceaccount.com",
            "private_key": "-----BEGIN PRIVATE KEY-----\nDUMMY\n-----END PRIVATE KEY-----\n",
        }
    ).encode("utf-8")
    saved = save_gsc_credentials_json(valid_sa, auth_type="service_account", credentials_dir=tmp_path)
    assert saved.is_file()
    assert saved.name == "gsc_service_account.json"

    valid_oauth = json.dumps({"refresh_token": "1//dummy", "client_id": "id"}).encode("utf-8")
    saved_oauth = save_gsc_credentials_json(valid_oauth, auth_type="oauth", credentials_dir=tmp_path)
    assert saved_oauth.name == "gsc_oauth_token.json"

    with pytest.raises(ValueError):
        save_gsc_credentials_json(b"not json", auth_type="service_account", credentials_dir=tmp_path)

    with pytest.raises(ValueError):
        save_gsc_credentials_json(
            json.dumps({"type": "wrong"}).encode("utf-8"),
            auth_type="service_account",
            credentials_dir=tmp_path,
        )

    with pytest.raises(ValueError):
        save_gsc_credentials_json(b"x" * 120_000, auth_type="service_account", credentials_dir=tmp_path)


def test_discord_modal_titles_and_labels_within_45_chars() -> None:
    import discord

    from cogs.setup import APIKeysModal, WebsiteGSCModal
    from ui.modals import TaskNoteModal

    for modal_cls in (WebsiteGSCModal, APIKeysModal, TaskNoteModal):
        assert 1 <= len(modal_cls.title) <= 45, f"{modal_cls.__name__} title > 45 chars"
        for attr in modal_cls.__dict__.values():
            if isinstance(attr, discord.ui.TextInput):
                assert 1 <= len(attr.label) <= 45, (
                    f"{modal_cls.__name__} label too long ({len(attr.label)}): {attr.label}"
                )

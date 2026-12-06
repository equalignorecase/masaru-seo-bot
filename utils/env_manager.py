"""Safe .env / .env.local updater and GSC credentials JSON validator/writer."""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path

MAX_CREDENTIAL_FILE_BYTES = 100_000
_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def resolve_active_env_path(base_dir: Path | None = None) -> Path:
    """Choose .env.local if it exists and .env does not, otherwise .env."""
    root = base_dir or Path.cwd()
    env_file = root / ".env"
    env_local = root / ".env.local"
    if env_local.is_file() and not env_file.is_file():
        return env_local
    return env_file


def _format_env_value(value: str) -> str:
    cleaned = value.replace("\r", "").replace("\n", "").strip()
    if any(ch in cleaned for ch in (" ", "#", '"', "'")) and not (
        cleaned.startswith('"') and cleaned.endswith('"')
    ):
        escaped = cleaned.replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def upsert_env_values(
    updates: dict[str, str],
    *,
    env_path: Path | None = None,
) -> Path:
    """Atomically update or append key=value pairs in .env / .env.local while preserving comments."""
    target = env_path or resolve_active_env_path()
    for key in updates:
        if not _ENV_KEY_RE.match(key):
            raise ValueError(f"Invalid environment variable key: {key!r}")

    existing_lines: list[str] = []
    if target.is_file():
        existing_lines = target.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []

    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key_part = line.split("=", 1)[0].strip()
        if key_part in remaining:
            new_lines.append(f"{key_part}={_format_env_value(remaining.pop(key_part))}")
        else:
            new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        for key, val in remaining.items():
            new_lines.append(f"{key}={_format_env_value(val)}")

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.tmp")
    tmp_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    tmp_path.replace(target)

    # Also update current process os.environ so pydantic Settings() reloads cleanly
    for key, val in updates.items():
        os.environ[key] = val.strip()

    return target


def save_gsc_credentials_json(
    raw_bytes: bytes,
    *,
    auth_type: str,
    credentials_dir: Path | None = None,
) -> Path:
    """Validate and save uploaded Google Search Console JSON credentials outside git."""
    if len(raw_bytes) > MAX_CREDENTIAL_FILE_BYTES:
        raise ValueError("ไฟล์ JSON มีขนาดใหญ่เกิน 100 KB")

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"ไฟล์ไม่ใช่ JSON ที่ถูกต้อง: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("โครงสร้าง JSON ไม่ถูกต้อง (ต้องเป็น JSON object)")

    if auth_type == "service_account":
        if parsed.get("type") != "service_account" or not parsed.get("client_email") or not parsed.get("private_key"):
            raise ValueError(
                "ไฟล์ไม่ใช่ Google Service Account JSON ที่ครบถ้วน (ต้องมี type, client_email, private_key)"
            )
        filename = "gsc_service_account.json"
    elif auth_type == "oauth":
        if not (parsed.get("refresh_token") or parsed.get("token")):
            raise ValueError(
                "ไฟล์ OAuth Token JSON ต้องมี refresh_token หรือ token (หากมีเฉพาะ client_secret.json ให้รัน scripts/oauth_setup.py ก่อน)"
            )
        filename = "gsc_oauth_token.json"
    else:
        raise ValueError("auth_type ต้องเป็น 'service_account' หรือ 'oauth'")

    dest_dir = credentials_dir or (Path.cwd() / "credentials")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename
    dest_path.write_bytes(raw_bytes)
    with contextlib.suppress(OSError):
        os.chmod(dest_path, 0o600)
    return dest_path

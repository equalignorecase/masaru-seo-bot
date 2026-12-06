"""Health heartbeat writer & checker (no extra HTTP server required)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from utils.datetime import utc_now


def write_health_heartbeat(
    path: str | Path,
    *,
    status: str = "healthy",
    discord_connected: bool = False,
    scheduler_running: bool = False,
    extra: dict[str, Any] | None = None,
) -> None:
    """Write atomic-ish JSON heartbeat file for OS health checks."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "status": status,
        "discord_connected": discord_connected,
        "scheduler_running": scheduler_running,
        "updated_at": utc_now().isoformat(),
    }
    if extra:
        payload.update(extra)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)


def check_health_heartbeat(
    path: str | Path,
    *,
    max_age_seconds: int = 180,
) -> tuple[bool, dict[str, Any]]:
    """Verify heartbeat exists, is fresh, and reports healthy status."""
    target = Path(path)
    if not target.is_file():
        return False, {"status": "missing", "reason": "Heartbeat file not found"}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        updated_at = datetime.fromisoformat(data["updated_at"])
        age = (utc_now() - updated_at).total_seconds()
        is_ok = data.get("status") == "healthy" and age <= max_age_seconds
        data["age_seconds"] = round(age, 1)
        return is_ok, data
    except Exception as exc:
        return False, {"status": "error", "reason": str(exc)}

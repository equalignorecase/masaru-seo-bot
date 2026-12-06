"""Safe SQLite online backup utility using sqlite3.Connection.backup()."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from utils.datetime import utc_now


def backup_sqlite_database(
    database_url: str,
    *,
    backup_dir: str | Path = "./backups",
    keep_last: int = 8,
) -> Path | None:
    """Create a consistent SQLite backup copy and rotate old backups."""
    if ":///" not in database_url or ":memory:" in database_url:
        return None
    src_path = Path(database_url.split(":///", 1)[1])
    if not src_path.is_file():
        return None

    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%d_%H%M%S")
    dst_path = out_dir / f"seo_backup_{stamp}.db"

    with sqlite3.connect(src_path) as src_conn, sqlite3.connect(dst_path) as dst_conn:
        src_conn.backup(dst_conn)

    # Rotate older backups
    backups = sorted(out_dir.glob("seo_backup_*.db"), reverse=True)
    for old in backups[keep_last:]:
        old.unlink(missing_ok=True)

    return dst_path


if __name__ == "__main__":
    from app.config import get_settings

    settings = get_settings()
    path = backup_sqlite_database(settings.database_url)
    print(f"[{datetime.now().isoformat()}] Backup created: {path}")

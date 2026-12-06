"""OS health check script reading heartbeat JSON (exit 0 = healthy, 1 = unhealthy)."""

from __future__ import annotations

import os
import sys

from app.health import check_health_heartbeat


def main() -> int:
    path = os.getenv("HEALTH_FILE_PATH", "./data/health.json")
    ok, info = check_health_heartbeat(path, max_age_seconds=180)
    if ok:
        print(f"OK: {info}")
        return 0
    print(f"UNHEALTHY: {info}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Root launcher so users can start the bot with `python3 main.py` or `python main.py`."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent


def _find_venv_python() -> Path | None:
    candidates = (
        ROOT_DIR / ".venv" / "Scripts" / "python.exe",  # Windows
        ROOT_DIR / ".venv" / "bin" / "python",          # macOS / Linux
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _reexec_in_venv_if_needed() -> None:
    """If .venv exists and current interpreter is outside it, re-run inside .venv."""
    if os.environ.get("MASARU_SKIP_VENV_REEXEC") == "1":
        return
    venv_python = _find_venv_python()
    if venv_python is None:
        return
    try:
        # Compare sys.prefix (NOT sys.executable.resolve(), because .venv/bin/python
        # is a symlink to the system Python binary on macOS/Linux).
        if Path(sys.prefix).resolve() == (ROOT_DIR / ".venv").resolve():
            return
    except OSError:
        return

    env = {**os.environ, "MASARU_SKIP_VENV_REEXEC": "1"}
    raise SystemExit(
        subprocess.call(
            [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]],
            env=env,
        )
    )


def _run_migrations_if_available() -> None:
    alembic_ini = ROOT_DIR / "alembic.ini"
    if not alembic_ini.is_file():
        return
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(ROOT_DIR / "migrations"))
    command.upgrade(cfg, "head")


def main() -> None:
    _reexec_in_venv_if_needed()

    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

    (ROOT_DIR / "data").mkdir(parents=True, exist_ok=True)
    (ROOT_DIR / "logs").mkdir(parents=True, exist_ok=True)

    # Load .env / .env.local so Alembic sees DATABASE_URL if configured
    from dotenv import load_dotenv

    for env_name in (".env", ".env.local"):
        env_path = ROOT_DIR / env_name
        if env_path.is_file():
            load_dotenv(env_path, override=False)

    _run_migrations_if_available()

    from app.main import run

    run()


if __name__ == "__main__":
    main()

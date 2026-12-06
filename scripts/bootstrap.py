"""Cross-platform preflight check & bootstrap installer for MASARU SEO Intelligence Bot.

Uses Python standard library ONLY so it runs cleanly before any pip packages are installed.
"""

from __future__ import annotations

import argparse
import ctypes
import getpass
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 12)
MIN_DISK_MB = 500
MIN_RAM_MB = 512


def _print_step(title: str) -> None:
    print(f"\n=== {title} ===")


def _get_ram_mb() -> int | None:
    """Return total system RAM in MB using stdlib only (macOS, Linux, Windows)."""
    system = platform.system()
    try:
        if system == "Darwin":
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            return int(out) // (1024 * 1024)
        if system == "Linux":
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb // 1024
        if system == "Windows":
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return int(status.ullTotalPhys) // (1024 * 1024)
    except Exception:
        return None
    return None


def _check_tcp(host: str, port: int = 443, timeout: float = 5.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _venv_python_path(root: Path = ROOT_DIR) -> Path:
    if platform.system() == "Windows":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def _resolve_env_file(root: Path = ROOT_DIR) -> Path:
    env_file = root / ".env"
    env_local = root / ".env.local"
    if env_local.is_file() and not env_file.is_file():
        return env_local
    return env_file


def _env_has_token(env_path: Path) -> bool:
    if not env_path.is_file():
        return False
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("DISCORD_BOT_TOKEN="):
            return bool(s.split("=", 1)[1].strip().strip('"').strip("'"))
    return False


def _write_token_to_env(env_path: Path, token: str) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    updated = False
    new_lines: list[str] = []
    for line in lines:
        if line.strip().startswith("DISCORD_BOT_TOKEN="):
            new_lines.append(f"DISCORD_BOT_TOKEN={token.strip()}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"DISCORD_BOT_TOKEN={token.strip()}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def run_preflight_checks(root: Path = ROOT_DIR) -> dict[str, object]:
    """Check OS, Python >= 3.12, pip, Disk, RAM, write access, Git, and Internet."""
    _print_step("1. System & Resource Preflight Checks")
    issues: list[str] = []

    py_ver = sys.version_info[:2]
    py_ok = py_ver >= MIN_PYTHON
    print(f"[{'OK' if py_ok else 'FAIL'}] Python: {platform.python_version()} ({sys.executable})")
    if not py_ok:
        issues.append(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required")

    print(f"[INFO] OS: {platform.system()} {platform.release()} ({platform.machine()})")

    # Disk space
    disk = shutil.disk_usage(root)
    free_mb = disk.free // (1024 * 1024)
    disk_ok = free_mb >= MIN_DISK_MB
    print(f"[{'OK' if disk_ok else 'WARN'}] Free Disk Space: {free_mb:,} MB (min {MIN_DISK_MB} MB)")

    # RAM
    ram_mb = _get_ram_mb()
    if ram_mb is not None:
        ram_ok = ram_mb >= MIN_RAM_MB
        print(f"[{'OK' if ram_ok else 'WARN'}] Total RAM: {ram_mb:,} MB (min {MIN_RAM_MB} MB)")
    else:
        print("[INFO] Total RAM: N/A")

    # Write permission
    write_ok = os.access(root, os.W_OK)
    print(f"[{'OK' if write_ok else 'FAIL'}] Workspace Write Permission: {root}")
    if not write_ok:
        issues.append(f"No write permission in {root}")

    # pip check
    pip_proc = subprocess.run(
        [sys.executable, "-m", "pip", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    pip_ok = pip_proc.returncode == 0
    print(f"[{'OK' if pip_ok else 'WARN'}] pip: {pip_proc.stdout.strip() if pip_ok else 'not found (will repair via ensurepip)'}")

    # git (optional)
    git_path = shutil.which("git")
    print(f"[{'OK' if git_path else 'INFO'}] git: {git_path or 'not installed (optional)'}")

    # Network checks
    pypi_ok = _check_tcp("pypi.org", 443)
    discord_ok = _check_tcp("discord.com", 443)
    print(f"[{'OK' if pypi_ok else 'WARN'}] Network pypi.org:443")
    print(f"[{'OK' if discord_ok else 'WARN'}] Network discord.com:443")
    if not pypi_ok:
        issues.append("Cannot reach pypi.org:443 (check internet/firewall)")

    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "pip_ok": pip_ok,
        "free_mb": free_mb,
        "ram_mb": ram_mb,
        "pypi_ok": pypi_ok,
        "discord_ok": discord_ok,
    }


def _run_cmd(cmd: list[str], *, cwd: Path = ROOT_DIR) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(cwd), check=True)


def install_environment(*, pip_ok: bool) -> Path:
    """Repair pip if needed, create .venv, install dependencies, init dirs & DB."""
    if not pip_ok:
        _print_step("2a. Repairing pip via ensurepip")
        _run_cmd([sys.executable, "-m", "ensurepip", "--upgrade"])

    _print_step("2. Virtual Environment & Dependencies")
    venv_py = _venv_python_path(ROOT_DIR)
    if not venv_py.is_file():
        _run_cmd([sys.executable, "-m", "venv", str(ROOT_DIR / ".venv")])
    else:
        print(f"[OK] Existing .venv found: {venv_py}")

    _run_cmd([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    _run_cmd([str(venv_py), "-m", "pip", "install", "-e", ".[dev]"])

    _print_step("3. Runtime Folders, .env & Database Migration")
    for folder in ("data", "logs", "backups", "credentials"):
        (ROOT_DIR / folder).mkdir(parents=True, exist_ok=True)

    env_path = _resolve_env_file(ROOT_DIR)
    example_path = ROOT_DIR / ".env.example"
    if not env_path.is_file():
        if example_path.is_file():
            shutil.copyfile(example_path, env_path)
            print(f"[OK] Created {env_path.name} from .env.example")
        else:
            env_path.write_text("DISCORD_BOT_TOKEN=\n", encoding="utf-8")
            print(f"[OK] Created minimal {env_path.name}")
    else:
        print(f"[OK] Using existing {env_path.name}")

    _run_cmd([str(venv_py), "-m", "alembic", "upgrade", "head"])

    _print_step("4. Smoke Verification")
    _run_cmd(
        [
            str(venv_py),
            "-c",
            "import importlib; from app.bot import COG_EXTENSIONS; "
            "[importlib.import_module(e) for e in COG_EXTENSIONS]; "
            "print(f'Verified {len(COG_EXTENSIONS)} cogs successfully')",
        ]
    )
    return venv_py


def main() -> int:
    parser = argparse.ArgumentParser(description="MASARU SEO Bot Setup & Preflight Checker")
    parser.add_argument("--check-only", action="store_true", help="Run resource checks only")
    parser.add_argument("--yes", "-y", action="store_true", help="Non-interactive mode")
    parser.add_argument("--no-launch", action="store_true", help="Do not prompt to start the bot")
    args = parser.parse_args()

    checks = run_preflight_checks(ROOT_DIR)
    if not checks["ok"]:
        print("\n[ERROR] Preflight failed:")
        for item in checks["issues"]:  # type: ignore[union-attr]
            print(f"  - {item}")
        return 1

    if args.check_only:
        print("\n[OK] All preflight checks passed (--check-only).")
        return 0

    venv_py = install_environment(pip_ok=bool(checks["pip_ok"]))

    env_path = _resolve_env_file(ROOT_DIR)
    is_tty = sys.stdin.isatty() and not args.yes

    if is_tty and not _env_has_token(env_path):
        _print_step("5. Discord Bot Token (Optional Now)")
        print(f"ไม่พบ DISCORD_BOT_TOKEN ใน {env_path.name}")
        print("วาง Token เพื่อบันทึกทันที (ตัวอักษรจะถูกซ่อน) หรือกด Enter เพื่อข้ามไปใส่ทีหลัง:")
        token = getpass.getpass("DISCORD_BOT_TOKEN: ").strip()
        if token:
            _write_token_to_env(env_path, token)
            print(f"[OK] Saved DISCORD_BOT_TOKEN to {env_path.name}")

    print("\n========================================================")
    print("Setup Complete! Next steps:")
    if platform.system() == "Windows":
        print("  Run bot:   python main.py")
    else:
        print("  Run bot:   python3 main.py")
    print("  In Discord: /setup wizard  (ตั้งค่า Website, Channels, AI Keys)")
    print("========================================================")

    if is_tty and not args.no_launch and _env_has_token(env_path):
        ans = input("\nต้องการเปิดบอททันทีตอนนี้เลยหรือไม่? [y/N]: ").strip().lower()
        if ans in ("y", "yes"):
            return subprocess.call([str(venv_py), str(ROOT_DIR / "main.py")], cwd=str(ROOT_DIR))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

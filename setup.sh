#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

AUTO_YES=0
for arg in "$@"; do
  if [[ "$arg" == "--yes" || "$arg" == "-y" ]]; then
    AUTO_YES=1
  fi
done

find_python312_plus() {
  local candidates=(
    "python3"
    "python3.14"
    "python3.13"
    "python3.12"
    "/opt/homebrew/bin/python3"
    "/opt/homebrew/bin/python3.12"
    "/usr/local/bin/python3"
  )
  for bin in "${candidates[@]}"; do
    if command -v "$bin" >/dev/null 2>&1; then
      if "$bin" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >/dev/null 2>&1; then
        command -v "$bin"
        return 0
      fi
    fi
  done
  return 1
}

install_python() {
  local os_name
  os_name="$(uname -s)"
  echo "[WARN] Python 3.12+ not found on this machine."

  if [[ "$AUTO_YES" -ne 1 ]]; then
    read -r -p "Install Python 3.12 automatically? [Y/n]: " reply
    reply="${reply:-Y}"
    if [[ ! "$reply" =~ ^[Yy]$ ]]; then
      echo "Please install Python 3.12+ from https://www.python.org/downloads/ and re-run ./setup.sh"
      exit 1
    fi
  fi

  if [[ "$os_name" == "Darwin" ]]; then
    if ! command -v brew >/dev/null 2>&1; then
      echo "[INFO] Homebrew not found. Install Homebrew from https://brew.sh or Python from https://www.python.org/downloads/macos/"
      exit 1
    fi
    brew install python@3.12
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y python3.12 python3.12-venv python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3.12 python3-pip
  else
    echo "Unsupported package manager. Install Python 3.12+ manually from https://www.python.org/downloads/"
    exit 1
  fi
}

PYTHON_BIN=""
if ! PYTHON_BIN="$(find_python312_plus)"; then
  install_python
  PYTHON_BIN="$(find_python312_plus)" || {
    echo "[ERROR] Python 3.12+ still not found in PATH after installation."
    exit 1
  }
fi

echo "[OK] Using Python: $PYTHON_BIN"
exec "$PYTHON_BIN" "$ROOT_DIR/scripts/bootstrap.py" "$@"

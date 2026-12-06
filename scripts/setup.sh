#!/usr/bin/env bash
set -euo pipefail

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example — please fill in your credentials."
fi

mkdir -p data logs backups credentials
alembic upgrade head
echo "Setup complete. Start bot with: source .venv/bin/activate && python -m app.main"

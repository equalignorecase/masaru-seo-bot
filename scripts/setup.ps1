$ErrorActionPreference = "Stop"

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"

if (-Not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example - please fill in your credentials."
}

New-Item -ItemType Directory -Force -Path data, logs, backups, credentials | Out-Null
alembic upgrade head
Write-Host "Setup complete. Start bot with: .\.venv\Scripts\Activate.ps1; python -m app.main"

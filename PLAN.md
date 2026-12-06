# MASARU SEO Intelligence Bot — Implementation Plan

## 1. Architecture Overview

Modular Monolith in Python (`asyncio`), backed by a single SQLite database (`SQLAlchemy 2.x` + `aiosqlite` + `Alembic`) and exposed through a `discord.py 2.x` Slash Command interface.

```
Google Search Console + Public HTML Crawler + URL Inspection + PageSpeed Insights
        │
        ▼
services/ (External API clients, rate limiting, retries, SSRF-safe HTTP)
        │
        ▼
database/ (SQLAlchemy 2.x async models, repositories, WAL + FK SQLite, Alembic)
        │
        ▼
engine/ (Deterministic Rule Engine, Keyword/URL/Cannibalization/Opportunity/Competitor/Performance Analyzers)
        │
        ▼
services/gemini.py + engine/recommendation_engine.py (Structured JSON + Pydantic + Rule-based fallback)
        │
        ▼
ui/ + cogs/ (Minimal Thai Discord Embeds, Persistent Views/Buttons, Modals, Pagination, Matplotlib Charts)
        │
        ▼
jobs/ (APScheduler Asia/Bangkok: 6h / 24h / 7d jobs with DB locking & misfire handling)
```

### Strict Constraints
- Read-only SEO intelligence: NO Shopify Admin API, NO Shopify tokens/apps, NO automatic website modification, NO Web Dashboard.
- Free-first: `FREE_TIER_ONLY=true` enforces free-tier Gemini allowlist + daily SQLite budget cap + automatic rule-based fallback.
- RBAC: All members in `DISCORD_GUILD_ID` can run commands/buttons except `/settings` and `/sync`, which require `DISCORD_ADMIN_ROLE_ID` (or Manage Guild).
- Auth: Supports both Service Account JSON (`GSC_AUTH_TYPE=service_account`) and OAuth 2.0 User Credentials (`GSC_AUTH_TYPE=oauth`).
- Demo Mode: `DEMO_MODE=true` is blocked in `APP_ENV=production`; when enabled in `development`, seeded records are explicitly tagged `[DEMO DATA]`.

## 2. Database Schema (31 Tables)

- **Configuration**: `websites`, `bot_settings`, `channel_settings`, `seo_thresholds`
- **Search Analytics**: `keywords`, `keyword_targets`, `search_metric_daily`, `search_metric_hourly`, `page_metrics`, `data_sync_runs`
- **SEO Audit**: `pages`, `page_snapshots`, `technical_audits`, `technical_issues`, `index_inspections`, `performance_audits`
- **Competitor**: `competitors`, `competitor_pages`, `competitor_snapshots`, `competitor_analyses`
- **Intelligence**: `seo_issues`, `ai_analyses`, `seo_recommendations`, `keyword_opportunities`
- **Task Management**: `seo_tasks`, `task_events`, `task_notes`, `task_baselines`, `task_performance_reviews`
- **System**: `notification_logs`, `job_logs`, `api_usage_logs`, `application_events`

## 3. Dependencies & Rationale

| Package | Rationale |
|---|---|
| `discord.py>=2.4` | Official async Discord API library with Slash Commands, Views, Modals |
| `httpx` | Async HTTP client with timeout, redirect control, and streaming size caps |
| `pydantic` / `pydantic-settings` | Strict config validation and Gemini Structured Output validation |
| `SQLAlchemy 2.x` + `aiosqlite` + `alembic` | Async ORM, relational integrity, WAL mode, and schema migrations |
| `google-genai` | Official Google Gen AI SDK with structured JSON schema output |
| `google-auth` / `google-auth-oauthlib` / `google-api-python-client` | Official Google Search Console & URL Inspection API clients |
| `beautifulsoup4` + `lxml` | Fast HTML and XML sitemap parsing |
| `APScheduler 3.x` | Mature `AsyncIOScheduler` with timezone support (`Asia/Bangkok`) |
| `matplotlib` | In-memory PNG trend chart generation for Discord attachments |
| `PyYAML` / `tzdata` | YAML settings support and cross-platform Windows/Linux timezone data |
| `pytest` / `pytest-asyncio` / `respx` / `ruff` | Automated unit/integration testing and fast linting |

## 4. Development Roadmap & Progress

- [x] **Phase 0: Initialization & Plan** — Git repo, `.venv`, `pyproject.toml`, `.env.example`, `.gitignore`, `PLAN.md`
- [x] **Phase 1: Foundation** — `app/config.py`, `app/constants.py`, `utils/*` (logger, security/SSRF, rate_limiter, validators, datetime), `database/*` (33 SQLAlchemy models, session, Alembic migration), `app/bot.py`, `app/main.py`, health heartbeat
- [x] **Phase 2: Core SEO Monitoring** — `services/search_console.py` (SA + OAuth, backfill, incremental sync, pagination), `database/repositories/*`, `engine/keyword_analyzer.py`, `engine/performance_analyzer.py`, `ui/embeds.py`, `ui/charts.py`, `ui/pagination.py`, `cogs/seo.py`, `cogs/keywords.py`, `cogs/admin.py`
- [x] **Phase 3: SEO Intelligence** — `engine/rule_engine.py`, `engine/url_analyzer.py` (Wrong Landing Page), `engine/cannibalization.py`, `engine/opportunity_engine.py`, `services/gemini.py`, `engine/recommendation_engine.py`, `prompts/*.txt`, `schemas/*`, `cogs/intelligence.py`
- [x] **Phase 4: Technical SEO** — `services/robots.py`, `services/sitemap.py`, `services/crawler.py` (SSRF-safe, Shopify-aware HTML parser), `services/indexing.py` (URL Inspection API with daily budget), `services/pagespeed.py`, `cogs/audit.py`, `cogs/indexing.py`, `cogs/performance.py`
- [x] **Phase 5: Competitor Intelligence** — `engine/competitor_analyzer.py`, `cogs/competitors.py`, content gap & on-page comparison
- [x] **Phase 6: Task Management & Before/After** — `ui/views.py`, `ui/buttons.py`, `ui/modals.py` (Persistent Views), `cogs/tasks.py`, manual fix verification + 7/14/28d before/after review
- [x] **Phase 7: Production Readiness** — `jobs/*` (APScheduler 6h/24h/7d, DB locking, deduplicated alerts), `scripts/*` (setup.ps1, setup.sh, backup.py, oauth_setup.py, seed_demo.py, healthcheck.py), comprehensive `tests/` (unit + integration + failure scenarios), complete `README.md`

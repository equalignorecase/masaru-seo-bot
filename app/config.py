"""Application configuration loaded from environment variables and validated via Pydantic."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.constants import FREE_TIER_GEMINI_MODELS


class Settings(BaseSettings):
    """Typed, validated runtime settings for MASARU SEO Intelligence Bot."""

    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "MASARU SEO Intelligence"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_timezone: str = "Asia/Bangkok"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Discord
    discord_bot_token: str = ""
    discord_guild_id: int | None = None
    discord_admin_role_id: int | None = None
    discord_report_channel_id: int | None = None
    discord_alert_channel_id: int | None = None
    discord_ai_channel_id: int | None = None
    discord_task_channel_id: int | None = None
    discord_log_channel_id: int | None = None

    # Website & Google Search Console
    website_url: str = ""
    gsc_property: str = ""
    gsc_auth_type: Literal["service_account", "oauth"] = "service_account"
    google_application_credentials: str = ""
    gsc_oauth_client_secrets_path: str = ""
    gsc_oauth_token_path: str = ""
    google_gsc_client_id: str = ""
    google_gsc_client_secret: str = ""
    google_gsc_redirect_uri: str = "http://localhost:8080/"
    gsc_default_country: str = "tha"

    # Google Gemini AI
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_daily_request_budget: int = Field(default=30, ge=0, le=10000)
    ai_enabled: bool = True

    # Google PageSpeed Insights
    pagespeed_api_key: str = ""
    pagespeed_enabled: bool = True

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/seo.db"

    # Scheduling
    scheduler_enabled: bool = True
    report_interval_hours: int = Field(default=6, ge=1, le=24)

    # Crawler
    crawler_max_pages: int = Field(default=200, ge=1, le=5000)
    crawler_concurrency: int = Field(default=3, ge=1, le=20)
    crawler_request_timeout: int = Field(default=20, ge=3, le=120)
    crawler_delay_seconds: float = Field(default=2.0, ge=0.1, le=30.0)
    crawler_max_response_bytes: int = Field(default=5_242_880, ge=65_536, le=20_971_520)
    crawler_user_agent: str = "MasaruSEOBot/1.0 (+https://example.invalid/seo-bot)"

    # Index Inspection
    index_inspection_daily_budget: int = Field(default=50, ge=1, le=2000)

    # SEO Rule Thresholds
    ranking_drop_threshold: float = Field(default=3.0, ge=0.5, le=100.0)
    traffic_drop_threshold: float = Field(default=30.0, ge=5.0, le=100.0)
    low_ctr_threshold: float = Field(default=0.01, ge=0.0001, le=1.0)
    min_impressions: int = Field(default=200, ge=1, le=1_000_000)
    wrong_url_impression_share_threshold: float = Field(default=0.5, ge=0.1, le=1.0)
    alert_cooldown_hours: int = Field(default=24, ge=1, le=720)

    # Feature flags & safety
    competitor_analysis_enabled: bool = True
    free_tier_only: bool = True
    demo_mode: bool = False

    # Healthcheck file path
    health_file_path: str = "./data/health.json"

    @field_validator(
        "discord_guild_id",
        "discord_admin_role_id",
        "discord_report_channel_id",
        "discord_alert_channel_id",
        "discord_ai_channel_id",
        "discord_task_channel_id",
        "discord_log_channel_id",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("app_timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid timezone: {value}") from exc
        return value

    @field_validator("website_url")
    @classmethod
    def _validate_website_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if cleaned and not cleaned.startswith(("http://", "https://")):
            raise ValueError("WEBSITE_URL must start with http:// or https://")
        return cleaned

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> Settings:
        if self.app_env == "production" and self.demo_mode:
            raise ValueError("DEMO_MODE=true is forbidden when APP_ENV=production.")
        if (
            self.free_tier_only
            and self.ai_enabled
            and self.gemini_model
            and self.gemini_model not in FREE_TIER_GEMINI_MODELS
        ):
            allowed = ", ".join(sorted(FREE_TIER_GEMINI_MODELS))
            raise ValueError(
                f"GEMINI_MODEL '{self.gemini_model}' is not in the verified free-tier allowlist "
                f"({allowed}) while FREE_TIER_ONLY=true."
            )
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.app_timezone)

    @property
    def gsc_configured(self) -> bool:
        if not self.gsc_property:
            return False
        if self.gsc_auth_type == "service_account":
            return bool(
                self.google_application_credentials
                and Path(self.google_application_credentials).is_file()
            )
        return bool(
            self.gsc_oauth_token_path and Path(self.gsc_oauth_token_path).is_file()
        )

    @property
    def gemini_configured(self) -> bool:
        return bool(self.ai_enabled and self.gemini_api_key and self.gemini_model)

    @property
    def pagespeed_configured(self) -> bool:
        return bool(self.pagespeed_enabled)

    def resolve_channel_id(self, channel_kind: str) -> int | None:
        """Resolve a channel ID by category, falling back to report channel."""
        mapping: dict[str, int | None] = {
            "report": self.discord_report_channel_id,
            "seo_overview": self.discord_report_channel_id,
            "seo_reports": self.discord_report_channel_id,
            "alert": self.discord_alert_channel_id,
            "ranking_alerts": self.discord_alert_channel_id,
            "keyword_tracking": self.discord_alert_channel_id or self.discord_report_channel_id,
            "ai": self.discord_ai_channel_id,
            "ai_recommendations": self.discord_ai_channel_id,
            "technical_seo": self.discord_ai_channel_id or self.discord_report_channel_id,
            "competitor_analysis": self.discord_ai_channel_id or self.discord_report_channel_id,
            "task": self.discord_task_channel_id,
            "seo_tasks": self.discord_task_channel_id,
            "log": self.discord_log_channel_id,
            "system_logs": self.discord_log_channel_id,
        }
        return mapping.get(channel_kind) or self.discord_report_channel_id

    def startup_warnings(self) -> list[str]:
        """Return human-readable startup warnings for optional or incomplete integrations."""
        warnings: list[str] = []
        if not self.website_url:
            warnings.append("WEBSITE_URL is not configured; crawling and site audits will be limited.")
        if not self.gsc_configured:
            warnings.append(
                "Google Search Console credentials or GSC_PROPERTY not configured; "
                "GSC sync will remain inactive until configured."
            )
        if not self.gemini_configured:
            warnings.append(
                "Gemini API is disabled or missing GEMINI_API_KEY; "
                "rule-based recommendations will be used as fallback."
            )
        if not self.discord_guild_id:
            warnings.append(
                "DISCORD_GUILD_ID is not set; guild allowlist restriction is not active."
            )
        if self.demo_mode:
            warnings.append(
                "DEMO_MODE is enabled (development only). Demo records will be tagged [DEMO DATA]."
            )
        return warnings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

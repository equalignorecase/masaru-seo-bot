"""Shared constants, enums, and Discord color definitions."""

from enum import StrEnum

# Discord Embed Colors (Minimal, Clean, Professional)
COLOR_SUCCESS = 0x2ECC71   # Green: Improved / Success
COLOR_WARNING = 0xF1C40F   # Yellow: Warning
COLOR_CRITICAL = 0xE74C3C  # Red: Critical Issue
COLOR_INFO = 0x3498DB      # Blue: Information
COLOR_AI = 0x9B59B6        # Purple: AI Recommendation
COLOR_SYSTEM = 0x95A5A6    # Gray: System Status

# Discord Limits (Official API limits)
DISCORD_EMBED_TITLE_MAX = 256
DISCORD_EMBED_DESC_MAX = 4096
DISCORD_EMBED_FIELD_NAME_MAX = 256
DISCORD_EMBED_FIELD_VALUE_MAX = 1024
DISCORD_EMBED_FIELDS_MAX = 25
DISCORD_EMBED_TOTAL_MAX = 6000
DISCORD_MESSAGE_MAX = 2000

# Free-tier Gemini model allowlist (verified free-tier models; configurable via env if needed)
FREE_TIER_GEMINI_MODELS: frozenset[str] = frozenset(
    {
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
    }
)

# Shopify path prefixes disallowed for crawling
DISALLOWED_SHOPIFY_PATHS: tuple[str, ...] = (
    "/checkout",
    "/checkouts",
    "/cart",
    "/account",
    "/admin",
    "/orders",
    "/wallets",
    "/password",
)

# Default channel categories
CHANNEL_TYPES: tuple[str, ...] = (
    "seo_overview",
    "seo_reports",
    "keyword_tracking",
    "ranking_alerts",
    "ai_recommendations",
    "technical_seo",
    "competitor_analysis",
    "seo_tasks",
    "bot_commands",
    "system_logs",
)


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    HIGH = "high"
    CRITICAL = "critical"


class IssueType(StrEnum):
    RANKING_DROP = "ranking_drop"
    TRAFFIC_DROP = "traffic_drop"
    LOW_CTR = "low_ctr"
    KEYWORD_OPPORTUNITY = "keyword_opportunity"
    WRONG_LANDING_PAGE = "wrong_landing_page"
    CANNIBALIZATION = "cannibalization"
    MISSING_TITLE = "missing_title"
    MISSING_META_DESCRIPTION = "missing_meta_description"
    DUPLICATE_TITLE = "duplicate_title"
    DUPLICATE_DESCRIPTION = "duplicate_description"
    BROKEN_INTERNAL_LINK = "broken_internal_link"
    REDIRECT_CHAIN = "redirect_chain"
    MISSING_CANONICAL = "missing_canonical"
    CANONICAL_CONFLICT = "canonical_conflict"
    UNEXPECTED_NOINDEX = "unexpected_noindex"
    SITEMAP_ISSUE = "sitemap_issue"
    STRUCTURED_DATA_ERROR = "structured_data_error"
    SLOW_PAGE_PERFORMANCE = "slow_page_performance"
    INDEXING_ISSUE = "indexing_issue"


class TaskStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    FIXED = "fixed"
    MONITORING = "monitoring"
    COMPLETED = "completed"
    DISMISSED = "dismissed"


class SearchIntent(StrEnum):
    INFORMATIONAL = "informational"
    COMMERCIAL = "commercial"
    TRANSACTIONAL = "transactional"
    NAVIGATIONAL = "navigational"
    UNKNOWN = "unknown"


class FreshnessStatus(StrEnum):
    FINAL = "final"
    PRELIMINARY = "preliminary"


class ReviewOutcome(StrEnum):
    IMPROVED = "improved"
    DECLINED = "declined"
    NO_SIGNIFICANT_CHANGE = "no_significant_observed_change"
    INSUFFICIENT_DATA = "insufficient_data"
    MONITORING_PENDING = "monitoring_pending"


class CannibalizationLevel(StrEnum):
    INFORMATIONAL = "informational"
    POTENTIAL_ISSUE = "potential_issue"
    HIGH_PRIORITY = "high_priority"


# Valid state transitions for SEO Tasks
VALID_TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset(
        {TaskStatus.IN_PROGRESS, TaskStatus.FIXED, TaskStatus.DISMISSED}
    ),
    TaskStatus.IN_PROGRESS: frozenset(
        {TaskStatus.FIXED, TaskStatus.PENDING, TaskStatus.DISMISSED}
    ),
    TaskStatus.FIXED: frozenset({TaskStatus.MONITORING, TaskStatus.COMPLETED}),
    TaskStatus.MONITORING: frozenset({TaskStatus.COMPLETED, TaskStatus.IN_PROGRESS}),
    TaskStatus.COMPLETED: frozenset({TaskStatus.IN_PROGRESS}),
    TaskStatus.DISMISSED: frozenset({TaskStatus.PENDING}),
}

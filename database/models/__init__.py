"""Export all SQLAlchemy ORM models so Alembic and metadata discovery find every table."""

from database.models.audit import (
    IndexInspection,
    Page,
    PageSnapshot,
    PerformanceAudit,
    TechnicalAudit,
    TechnicalIssue,
)
from database.models.competitor import (
    Competitor,
    CompetitorAnalysis,
    CompetitorPage,
    CompetitorSnapshot,
)
from database.models.config import BotSetting, ChannelSetting, SEOThreshold, Website
from database.models.intelligence import (
    AIAnalysis,
    KeywordOpportunity,
    SEOIssue,
    SEORecommendation,
)
from database.models.search import (
    DataSyncRun,
    Keyword,
    KeywordTarget,
    PageMetric,
    SearchMetricDaily,
    SearchMetricHourly,
)
from database.models.system import (
    APIUsageLog,
    ApplicationEvent,
    JobLog,
    NotificationLog,
)
from database.models.tasks import (
    SEOTask,
    TaskBaseline,
    TaskEvent,
    TaskNote,
    TaskPerformanceReview,
)

__all__ = [
    "AIAnalysis",
    "APIUsageLog",
    "ApplicationEvent",
    "BotSetting",
    "ChannelSetting",
    "Competitor",
    "CompetitorAnalysis",
    "CompetitorPage",
    "CompetitorSnapshot",
    "DataSyncRun",
    "IndexInspection",
    "JobLog",
    "Keyword",
    "KeywordOpportunity",
    "KeywordTarget",
    "NotificationLog",
    "Page",
    "PageMetric",
    "PageSnapshot",
    "PerformanceAudit",
    "SEOIssue",
    "SEORecommendation",
    "SEOTask",
    "SEOThreshold",
    "SearchMetricDaily",
    "SearchMetricHourly",
    "TaskBaseline",
    "TaskEvent",
    "TaskNote",
    "TaskPerformanceReview",
    "TechnicalAudit",
    "TechnicalIssue",
    "Website",
]

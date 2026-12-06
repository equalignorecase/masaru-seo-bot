"""Search Analytics tables: keywords, keyword_targets, metrics, sync runs."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.constants import FreshnessStatus, SearchIntent
from database.base import Base, TimestampMixin
from utils.datetime import utc_now


class Keyword(Base, TimestampMixin):
    __tablename__ = "keywords"
    __table_args__ = (UniqueConstraint("website_id", "query", name="uq_website_keyword_query"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    query: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    is_tracked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_auto_discovered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_brand: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority: Mapped[str] = mapped_column(String(32), default="medium", nullable=False)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    search_intent: Mapped[str] = mapped_column(
        String(32), default=SearchIntent.UNKNOWN.value, nullable=False
    )
    alert_position_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class KeywordTarget(Base, TimestampMixin):
    __tablename__ = "keyword_targets"
    __table_args__ = (UniqueConstraint("keyword_id", "target_url", name="uq_keyword_target_url"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    keyword_id: Mapped[int] = mapped_column(
        ForeignKey("keywords.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


class SearchMetricDaily(Base):
    __tablename__ = "search_metric_daily"
    __table_args__ = (
        UniqueConstraint(
            "website_id",
            "metric_date",
            "query",
            "page_url",
            "country",
            "device",
            "search_type",
            "aggregation_level",
            "freshness_status",
            name="uq_gsc_daily_grain",
        ),
        Index("ix_gsc_daily_site_date_level", "website_id", "metric_date", "aggregation_level"),
        Index("ix_gsc_daily_query_date", "query", "metric_date"),
        Index("ix_gsc_daily_page_date", "page_url", "metric_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False
    )
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    query: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    page_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    country: Mapped[str] = mapped_column(String(10), default="tha", nullable=False)
    device: Mapped[str] = mapped_column(String(32), default="ALL", nullable=False)
    search_type: Mapped[str] = mapped_column(String(32), default="web", nullable=False)
    # Aggregation level prevents double counting: site | keyword | url | keyword_url
    aggregation_level: Mapped[str] = mapped_column(String(32), nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    average_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    freshness_status: Mapped[str] = mapped_column(
        String(32), default=FreshnessStatus.FINAL.value, nullable=False
    )
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class SearchMetricHourly(Base):
    __tablename__ = "search_metric_hourly"
    __table_args__ = (
        UniqueConstraint(
            "website_id",
            "metric_hour",
            "country",
            "device",
            "search_type",
            "freshness_status",
            name="uq_gsc_hourly_grain",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    country: Mapped[str] = mapped_column(String(10), default="tha", nullable=False)
    device: Mapped[str] = mapped_column(String(32), default="ALL", nullable=False)
    search_type: Mapped[str] = mapped_column(String(32), default="web", nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    average_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    freshness_status: Mapped[str] = mapped_column(
        String(32), default=FreshnessStatus.PRELIMINARY.value, nullable=False
    )
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class PageMetric(Base):
    __tablename__ = "page_metrics"
    __table_args__ = (
        UniqueConstraint(
            "website_id",
            "metric_date",
            "page_url",
            "country",
            "device",
            "freshness_status",
            name="uq_page_metric_grain",
        ),
        Index("ix_page_metrics_url_date", "page_url", "metric_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False
    )
    metric_date: Mapped[date] = mapped_column(Date, nullable=False)
    page_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    country: Mapped[str] = mapped_column(String(10), default="tha", nullable=False)
    device: Mapped[str] = mapped_column(String(32), default="ALL", nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    average_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    freshness_status: Mapped[str] = mapped_column(
        String(32), default=FreshnessStatus.FINAL.value, nullable=False
    )
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class DataSyncRun(Base):
    __tablename__ = "data_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(64), default="gsc", nullable=False)
    sync_mode: Mapped[str] = mapped_column(String(32), default="incremental", nullable=False)
    date_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    latest_data_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    rows_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_upserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

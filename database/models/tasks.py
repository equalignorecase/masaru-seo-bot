"""Task Management tables: seo_tasks, task_events, task_notes, task_baselines, reviews."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.constants import TaskStatus
from database.base import Base, TimestampMixin
from utils.datetime import utc_now


class SEOTask(Base, TimestampMixin):
    __tablename__ = "seo_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    issue_id: Mapped[int | None] = mapped_column(
        ForeignKey("seo_issues.id", ondelete="SET NULL"), nullable=True
    )
    recommendation_id: Mapped[int | None] = mapped_column(
        ForeignKey("seo_recommendations.id", ondelete="SET NULL"), nullable=True
    )
    issue_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=TaskStatus.PENDING.value, nullable=False, index=True
    )
    keyword: Mapped[str | None] = mapped_column(String(500), nullable=True)
    affected_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    evidence_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    suggested_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fixed_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    metadata_verification_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    monitoring_status: Mapped[str] = mapped_column(String(64), default="not_started", nullable=False)
    discord_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    discord_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TaskEvent(Base):
    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("seo_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class TaskNote(Base):
    __tablename__ = "task_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("seo_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class TaskBaseline(Base):
    __tablename__ = "task_baselines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("seo_tasks.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    baseline_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    baseline_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    average_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    observed_urls_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    title_before: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    description_before: Mapped[str | None] = mapped_column(Text, nullable=True)
    title_after: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    description_after: Mapped[str | None] = mapped_column(Text, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class TaskPerformanceReview(Base):
    __tablename__ = "task_performance_reviews"
    __table_args__ = (UniqueConstraint("task_id", "window_days", name="uq_task_review_window"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("seo_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)  # 7 | 14 | 28
    post_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    post_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    before_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    after_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    before_impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    after_impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    before_ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    after_ctr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    before_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    after_position: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

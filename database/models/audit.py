"""SEO Audit tables: pages, snapshots, technical audits/issues, index inspections, performance."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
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

from database.base import Base, TimestampMixin
from utils.datetime import utc_now


class Page(Base, TimestampMixin):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("website_id", "url", name="uq_website_page_url"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    page_type: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
    in_sitemap: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority_rank: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PageSnapshot(Base):
    __tablename__ = "page_snapshots"
    __table_args__ = (Index("ix_page_snapshots_page_crawled", "page_id", "crawled_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        ForeignKey("pages.id", ondelete="CASCADE"), nullable=False
    )
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    final_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    redirect_chain_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    meta_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    h1_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    headings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    meta_robots: Mapped[str | None] = mapped_column(String(255), nullable=True)
    x_robots_tag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    og_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    images_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    images_missing_alt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    internal_links_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    external_links_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    broken_links_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    json_ld_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    json_ld_errors_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    js_rendering_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    crawled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class TechnicalAudit(Base):
    __tablename__ = "technical_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    audit_scope: Mapped[str] = mapped_column(String(32), default="site", nullable=False)
    pages_crawled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    issues_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TechnicalIssue(Base):
    __tablename__ = "technical_issues"
    __table_args__ = (Index("ix_tech_issues_audit_type", "audit_id", "issue_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_id: Mapped[int] = mapped_column(
        ForeignKey("technical_audits.id", ondelete="CASCADE"), nullable=False
    )
    page_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    issue_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class IndexInspection(Base):
    __tablename__ = "index_inspections"
    __table_args__ = (Index("ix_index_inspections_url_time", "url", "inspected_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    verdict: Mapped[str | None] = mapped_column(String(64), nullable=True)
    coverage_state: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_crawl_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    google_canonical: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    user_canonical: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    robots_txt_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    indexing_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_fetch_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rich_results_issues_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_response_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    inspected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class PerformanceAudit(Base):
    __tablename__ = "performance_audits"
    __table_args__ = (Index("ix_perf_audits_url_strat_time", "url", "strategy", "audited_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    strategy: Mapped[str] = mapped_column(String(16), nullable=False)  # mobile | desktop
    performance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    accessibility_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    best_practices_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    seo_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Lab data (Lighthouse)
    lab_lcp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    lab_cls: Mapped[float | None] = mapped_column(Float, nullable=True)
    lab_fcp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    lab_tbt_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    lab_speed_index_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Field data (CrUX) — separate from Lab data; N/A when absent
    field_lcp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    field_cls: Mapped[float | None] = mapped_column(Float, nullable=True)
    field_inp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    field_fcp_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommendations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    audited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

"""Core async repository for websites, metrics, keywords, issues, tasks, and system logs."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, desc, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import VALID_TASK_TRANSITIONS, FreshnessStatus, TaskStatus
from database.models import (
    AIAnalysis,
    APIUsageLog,
    ApplicationEvent,
    BotSetting,
    ChannelSetting,
    Competitor,
    CompetitorAnalysis,
    CompetitorPage,
    CompetitorSnapshot,
    DataSyncRun,
    IndexInspection,
    JobLog,
    Keyword,
    KeywordOpportunity,
    KeywordTarget,
    NotificationLog,
    Page,
    PageMetric,
    PageSnapshot,
    PerformanceAudit,
    SearchMetricDaily,
    SearchMetricHourly,
    SEOIssue,
    SEORecommendation,
    SEOTask,
    SEOThreshold,
    TaskBaseline,
    TaskEvent,
    TaskNote,
    TaskPerformanceReview,
    TechnicalAudit,
    TechnicalIssue,
    Website,
)
from utils.datetime import local_today, utc_now


class SEORepository:
    """Data-access methods grouped cleanly over an AsyncSession."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # --- Website & Config ---

    async def get_or_create_website(
        self,
        *,
        name: str,
        base_url: str,
        gsc_property: str | None = None,
        default_country: str = "tha",
        timezone: str = "Asia/Bangkok",
    ) -> Website:
        normalized_base = (base_url or "https://unconfigured.invalid").rstrip("/")
        stmt = select(Website).where(Website.base_url == normalized_base)
        website = (await self.session.execute(stmt)).scalar_one_or_none()
        if website is None:
            website = Website(
                name=name,
                base_url=normalized_base,
                gsc_property=gsc_property,
                default_country=default_country,
                timezone=timezone,
            )
            self.session.add(website)
            await self.session.flush()
        else:
            if gsc_property and website.gsc_property != gsc_property:
                website.gsc_property = gsc_property
            website.default_country = default_country
            website.timezone = timezone
        return website

    async def get_primary_website(self) -> Website | None:
        stmt = select(Website).where(Website.is_active.is_(True)).order_by(Website.id.asc()).limit(1)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def set_bot_setting(self, key: str, value: str, description: str | None = None) -> BotSetting:
        stmt = select(BotSetting).where(BotSetting.key == key)
        setting = (await self.session.execute(stmt)).scalar_one_or_none()
        if setting is None:
            setting = BotSetting(key=key, value=value, description=description)
            self.session.add(setting)
        else:
            setting.value = value
            if description is not None:
                setting.description = description
        await self.session.flush()
        return setting

    async def get_bot_setting(self, key: str, default: str | None = None) -> str | None:
        stmt = select(BotSetting.value).where(BotSetting.key == key)
        val = (await self.session.execute(stmt)).scalar_one_or_none()
        return val if val is not None else default

    async def set_channel_setting(
        self, guild_id: int, channel_type: str, channel_id: int
    ) -> ChannelSetting:
        stmt = select(ChannelSetting).where(
            and_(
                ChannelSetting.guild_id == guild_id,
                ChannelSetting.channel_type == channel_type,
            )
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = ChannelSetting(
                guild_id=guild_id, channel_type=channel_type, channel_id=channel_id
            )
            self.session.add(row)
        else:
            row.channel_id = channel_id
            row.is_enabled = True
        await self.session.flush()
        return row

    async def get_channel_id(self, guild_id: int, channel_type: str) -> int | None:
        stmt = select(ChannelSetting.channel_id).where(
            and_(
                ChannelSetting.guild_id == guild_id,
                ChannelSetting.channel_type == channel_type,
                ChannelSetting.is_enabled.is_(True),
            )
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def upsert_threshold(
        self,
        website_id: int,
        rule_name: str,
        threshold_value: float,
        min_impressions: int = 200,
    ) -> SEOThreshold:
        stmt = select(SEOThreshold).where(
            and_(
                SEOThreshold.website_id == website_id,
                SEOThreshold.rule_name == rule_name,
            )
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = SEOThreshold(
                website_id=website_id,
                rule_name=rule_name,
                threshold_value=threshold_value,
                min_impressions=min_impressions,
            )
            self.session.add(row)
        else:
            row.threshold_value = threshold_value
            row.min_impressions = min_impressions
        await self.session.flush()
        return row

    async def get_thresholds(self, website_id: int) -> dict[str, SEOThreshold]:
        stmt = select(SEOThreshold).where(SEOThreshold.website_id == website_id)
        rows = (await self.session.execute(stmt)).scalars().all()
        return {r.rule_name: r for r in rows}

    # --- Keywords ---

    async def add_or_update_keyword(
        self,
        website_id: int,
        query: str,
        *,
        priority: str = "medium",
        category: str | None = None,
        target_url: str | None = None,
        alert_threshold: float | None = None,
        is_tracked: bool = True,
        is_auto_discovered: bool = False,
        is_demo: bool = False,
    ) -> Keyword:
        cleaned = query.strip()
        stmt = select(Keyword).where(
            and_(Keyword.website_id == website_id, Keyword.query == cleaned)
        )
        kw = (await self.session.execute(stmt)).scalar_one_or_none()
        if kw is None:
            kw = Keyword(
                website_id=website_id,
                query=cleaned,
                priority=priority,
                category=category,
                alert_position_threshold=alert_threshold,
                is_tracked=is_tracked,
                is_auto_discovered=is_auto_discovered,
                is_demo=is_demo,
            )
            self.session.add(kw)
            await self.session.flush()
        else:
            kw.is_tracked = is_tracked
            kw.priority = priority
            if category is not None:
                kw.category = category
            if alert_threshold is not None:
                kw.alert_position_threshold = alert_threshold
        if target_url:
            await self.set_keyword_target(kw.id, target_url)
        return kw

    async def set_keyword_target(self, keyword_id: int, target_url: str) -> KeywordTarget:
        stmt = select(KeywordTarget).where(
            and_(
                KeywordTarget.keyword_id == keyword_id,
                KeywordTarget.target_url == target_url,
            )
        )
        target = (await self.session.execute(stmt)).scalar_one_or_none()
        # Demote existing primary targets
        existing = (
            await self.session.execute(
                select(KeywordTarget).where(KeywordTarget.keyword_id == keyword_id)
            )
        ).scalars().all()
        for item in existing:
            item.is_primary = item.target_url == target_url
        if target is None:
            target = KeywordTarget(keyword_id=keyword_id, target_url=target_url, is_primary=True)
            self.session.add(target)
        else:
            target.is_primary = True
        await self.session.flush()
        return target

    async def get_keyword_primary_target(self, keyword_id: int) -> KeywordTarget | None:
        stmt = (
            select(KeywordTarget)
            .where(and_(KeywordTarget.keyword_id == keyword_id, KeywordTarget.is_primary.is_(True)))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def remove_keyword(self, website_id: int, query: str) -> bool:
        stmt = select(Keyword).where(
            and_(Keyword.website_id == website_id, Keyword.query == query.strip())
        )
        kw = (await self.session.execute(stmt)).scalar_one_or_none()
        if kw is None:
            return False
        await self.session.delete(kw)
        await self.session.flush()
        return True

    async def list_keywords(
        self, website_id: int, *, tracked_only: bool = True, limit: int = 200
    ) -> list[Keyword]:
        stmt = select(Keyword).where(Keyword.website_id == website_id)
        if tracked_only:
            stmt = stmt.where(Keyword.is_tracked.is_(True))
        stmt = stmt.order_by(Keyword.priority.asc(), Keyword.query.asc()).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_keyword_by_query(self, website_id: int, query: str) -> Keyword | None:
        stmt = select(Keyword).where(
            and_(Keyword.website_id == website_id, Keyword.query == query.strip())
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # --- Search Metrics Upsert & Query ---

    async def upsert_daily_metrics(self, rows: list[dict[str, Any]]) -> int:
        """Upsert GSC daily rows safely using SQLite ON CONFLICT without duplicates."""
        if not rows:
            return 0
        count = 0
        chunk_size = 200
        for idx in range(0, len(rows), chunk_size):
            batch = rows[idx : idx + chunk_size]
            stmt = sqlite_insert(SearchMetricDaily).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=[
                    "website_id",
                    "metric_date",
                    "query",
                    "page_url",
                    "country",
                    "device",
                    "search_type",
                    "aggregation_level",
                    "freshness_status",
                ],
                set_={
                    "clicks": stmt.excluded.clicks,
                    "impressions": stmt.excluded.impressions,
                    "ctr": stmt.excluded.ctr,
                    "average_position": stmt.excluded.average_position,
                    "collected_at": stmt.excluded.collected_at,
                },
            )
            await self.session.execute(stmt)
            count += len(batch)
        return count

    async def upsert_page_metrics(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        count = 0
        for idx in range(0, len(rows), 200):
            batch = rows[idx : idx + 200]
            stmt = sqlite_insert(PageMetric).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=[
                    "website_id",
                    "metric_date",
                    "page_url",
                    "country",
                    "device",
                    "freshness_status",
                ],
                set_={
                    "clicks": stmt.excluded.clicks,
                    "impressions": stmt.excluded.impressions,
                    "ctr": stmt.excluded.ctr,
                    "average_position": stmt.excluded.average_position,
                    "collected_at": stmt.excluded.collected_at,
                },
            )
            await self.session.execute(stmt)
            count += len(batch)
        return count

    async def upsert_hourly_metrics(self, rows: list[dict[str, Any]]) -> int:
        """Upsert hourly GSC rows safely without duplicates."""
        if not rows:
            return 0
        count = 0
        for idx in range(0, len(rows), 200):
            batch = rows[idx : idx + 200]
            stmt = sqlite_insert(SearchMetricHourly).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=[
                    "website_id",
                    "metric_hour",
                    "country",
                    "device",
                    "search_type",
                    "freshness_status",
                ],
                set_={
                    "clicks": stmt.excluded.clicks,
                    "impressions": stmt.excluded.impressions,
                    "ctr": stmt.excluded.ctr,
                    "average_position": stmt.excluded.average_position,
                    "collected_at": stmt.excluded.collected_at,
                },
            )
            await self.session.execute(stmt)
            count += len(batch)
        return count

    async def get_latest_hourly_metrics(
        self, website_id: int, *, limit: int = 48
    ) -> list[SearchMetricHourly]:
        stmt = (
            select(SearchMetricHourly)
            .where(SearchMetricHourly.website_id == website_id)
            .order_by(desc(SearchMetricHourly.metric_hour))
            .limit(limit)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        rows.reverse()
        return rows

    async def get_latest_metric_date(
        self, website_id: int, aggregation_level: str = "site", *, final_only: bool = True
    ) -> date | None:
        conditions = [
            SearchMetricDaily.website_id == website_id,
            SearchMetricDaily.aggregation_level == aggregation_level,
        ]
        if final_only:
            conditions.append(SearchMetricDaily.freshness_status == FreshnessStatus.FINAL.value)
        stmt = select(func.max(SearchMetricDaily.metric_date)).where(and_(*conditions))
        latest = (await self.session.execute(stmt)).scalar_one_or_none()
        if latest is None and final_only:
            # Fallback if only preliminary rows exist
            return await self.get_latest_metric_date(
                website_id, aggregation_level, final_only=False
            )
        return latest

    async def get_daily_metrics(
        self,
        website_id: int,
        *,
        start_date: date,
        end_date: date,
        aggregation_level: str,
        query: str | None = None,
        page_url: str | None = None,
        device: str | None = None,
        country: str | None = None,
        final_only: bool = True,
    ) -> list[SearchMetricDaily]:
        conditions = [
            SearchMetricDaily.website_id == website_id,
            SearchMetricDaily.metric_date >= start_date,
            SearchMetricDaily.metric_date <= end_date,
            SearchMetricDaily.aggregation_level == aggregation_level,
        ]
        if final_only:
            conditions.append(SearchMetricDaily.freshness_status == FreshnessStatus.FINAL.value)
        if query is not None:
            conditions.append(SearchMetricDaily.query == query)
        if page_url is not None:
            conditions.append(SearchMetricDaily.page_url == page_url)
        if device is not None:
            conditions.append(SearchMetricDaily.device == device)
        if country is not None:
            conditions.append(SearchMetricDaily.country == country)
        stmt = (
            select(SearchMetricDaily)
            .where(and_(*conditions))
            .order_by(SearchMetricDaily.metric_date.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_dominant_url_for_keyword(
        self, website_id: int, query: str, *, days: int = 28
    ) -> str | None:
        """Return the page URL with the highest total impressions for a keyword in recent GSC data."""
        latest = await self.get_latest_metric_date(website_id, "keyword_url")
        if latest is None:
            return None
        start_d = latest - timedelta(days=max(1, days) - 1)
        stmt = (
            select(
                SearchMetricDaily.page_url,
                func.sum(SearchMetricDaily.impressions).label("total_imp"),
            )
            .where(
                and_(
                    SearchMetricDaily.website_id == website_id,
                    SearchMetricDaily.aggregation_level == "keyword_url",
                    SearchMetricDaily.query == query.strip(),
                    SearchMetricDaily.metric_date >= start_d,
                    SearchMetricDaily.metric_date <= latest,
                    SearchMetricDaily.page_url != "",
                )
            )
            .group_by(SearchMetricDaily.page_url)
            .order_by(desc("total_imp"))
            .limit(1)
        )
        row = (await self.session.execute(stmt)).first()
        return str(row[0]) if row and row[0] else None

    # --- Sync Runs ---

    async def create_sync_run(
        self,
        website_id: int,
        *,
        source: str = "gsc",
        sync_mode: str = "incremental",
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> DataSyncRun:
        run = DataSyncRun(
            website_id=website_id,
            source=source,
            sync_mode=sync_mode,
            date_from=date_from,
            date_to=date_to,
            status="running",
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def finish_sync_run(
        self,
        run: DataSyncRun,
        *,
        status: str,
        rows_fetched: int = 0,
        rows_upserted: int = 0,
        latest_data_date: date | None = None,
        error_message: str | None = None,
    ) -> DataSyncRun:
        run.status = status
        run.rows_fetched = rows_fetched
        run.rows_upserted = rows_upserted
        run.latest_data_date = latest_data_date
        run.error_message = error_message
        run.finished_at = utc_now()
        await self.session.flush()
        return run

    # --- Issues, AI, Recommendations, Opportunities ---

    async def upsert_seo_issue(
        self,
        website_id: int,
        *,
        issue_type: str,
        severity: str,
        fingerprint: str,
        state_hash: str,
        title: str,
        summary: str,
        evidence: dict[str, Any],
        keyword: str | None = None,
        affected_url: str | None = None,
        confidence: str = "medium",
        is_demo: bool = False,
    ) -> tuple[SEOIssue, bool]:
        """Insert or update issue by fingerprint. Returns (issue, is_new_or_changed)."""
        stmt = select(SEOIssue).where(SEOIssue.fingerprint == fingerprint)
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        evidence_json = json.dumps(evidence, ensure_ascii=False)
        if existing is None:
            issue = SEOIssue(
                website_id=website_id,
                issue_type=issue_type,
                severity=severity,
                fingerprint=fingerprint,
                state_hash=state_hash,
                title=title,
                summary=summary,
                evidence_json=evidence_json,
                keyword=keyword,
                affected_url=affected_url,
                confidence=confidence,
                is_demo=is_demo,
            )
            self.session.add(issue)
            await self.session.flush()
            return issue, True

        changed = existing.state_hash != state_hash or existing.severity != severity
        existing.severity = severity
        existing.title = title
        existing.summary = summary
        existing.evidence_json = evidence_json
        existing.state_hash = state_hash
        existing.confidence = confidence
        existing.last_detected_at = utc_now()
        await self.session.flush()
        return existing, changed

    async def list_open_issues(self, website_id: int, limit: int = 50) -> list[SEOIssue]:
        stmt = (
            select(SEOIssue)
            .where(and_(SEOIssue.website_id == website_id, SEOIssue.status == "open"))
            .order_by(desc(SEOIssue.last_detected_at))
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_cached_ai_analysis(self, input_hash: str) -> AIAnalysis | None:
        stmt = (
            select(AIAnalysis)
            .where(and_(AIAnalysis.input_hash == input_hash, AIAnalysis.is_fallback.is_(False)))
            .order_by(desc(AIAnalysis.created_at))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def save_ai_analysis(
        self,
        website_id: int,
        *,
        model_name: str,
        input_hash: str,
        analysis_type: str,
        response_dict: dict[str, Any],
        issue_id: int | None = None,
        is_fallback: bool = False,
    ) -> AIAnalysis:
        record = AIAnalysis(
            website_id=website_id,
            issue_id=issue_id,
            model_name=model_name,
            input_hash=input_hash,
            analysis_type=analysis_type,
            response_json=json.dumps(response_dict, ensure_ascii=False),
            is_fallback=is_fallback,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def save_recommendation(
        self,
        website_id: int,
        *,
        recommendations_dict: dict[str, Any],
        source: str,
        keyword: str | None = None,
        affected_url: str | None = None,
        current_title: str | None = None,
        suggested_title: str | None = None,
        current_description: str | None = None,
        suggested_description: str | None = None,
        issue_id: int | None = None,
        ai_analysis_id: int | None = None,
        confidence: str = "medium",
        is_demo: bool = False,
    ) -> SEORecommendation:
        rec = SEORecommendation(
            website_id=website_id,
            issue_id=issue_id,
            ai_analysis_id=ai_analysis_id,
            keyword=keyword,
            affected_url=affected_url,
            current_title=current_title,
            suggested_title=suggested_title,
            current_description=current_description,
            suggested_description=suggested_description,
            recommendations_json=json.dumps(recommendations_dict, ensure_ascii=False),
            source=source,
            confidence=confidence,
            is_demo=is_demo,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def save_keyword_opportunities(
        self, website_id: int, items: list[dict[str, Any]]
    ) -> int:
        count = 0
        for item in items:
            opp = KeywordOpportunity(
                website_id=website_id,
                query=item["query"],
                page_url=item.get("page_url"),
                opportunity_type=item["opportunity_type"],
                opportunity_score=item["opportunity_score"],
                impressions=item["impressions"],
                clicks=item["clicks"],
                ctr=item["ctr"],
                average_position=item["average_position"],
                score_breakdown_json=json.dumps(item["breakdown"], ensure_ascii=False),
                rationale=item["rationale"],
                is_demo=item.get("is_demo", False),
            )
            self.session.add(opp)
            count += 1
        await self.session.flush()
        return count

    # --- Pages, Technical Audits, Index & Performance ---

    async def get_or_create_page(
        self, website_id: int, url: str, *, page_type: str = "other", in_sitemap: bool = False
    ) -> Page:
        stmt = select(Page).where(and_(Page.website_id == website_id, Page.url == url))
        page = (await self.session.execute(stmt)).scalar_one_or_none()
        if page is None:
            page = Page(
                website_id=website_id,
                url=url,
                page_type=page_type,
                in_sitemap=in_sitemap,
            )
            self.session.add(page)
            await self.session.flush()
        else:
            if in_sitemap:
                page.in_sitemap = True
            if page_type != "other":
                page.page_type = page_type
        return page

    async def save_page_snapshot(self, page: Page, data: dict[str, Any]) -> PageSnapshot:
        snap = PageSnapshot(
            page_id=page.id,
            http_status=data.get("http_status", 0),
            final_url=data.get("final_url", page.url),
            redirect_chain_json=json.dumps(data.get("redirect_chain", []), ensure_ascii=False),
            title=data.get("title"),
            meta_description=data.get("meta_description"),
            h1_json=json.dumps(data.get("h1", []), ensure_ascii=False),
            headings_json=json.dumps(data.get("headings", {}), ensure_ascii=False),
            canonical_url=data.get("canonical_url"),
            meta_robots=data.get("meta_robots"),
            x_robots_tag=data.get("x_robots_tag"),
            og_json=json.dumps(data.get("open_graph", {}), ensure_ascii=False),
            images_total=data.get("images_total", 0),
            images_missing_alt=data.get("images_missing_alt", 0),
            internal_links_count=data.get("internal_links_count", 0),
            external_links_count=data.get("external_links_count", 0),
            broken_links_json=json.dumps(data.get("broken_links", []), ensure_ascii=False),
            word_count=data.get("word_count", 0),
            json_ld_json=json.dumps(data.get("json_ld", []), ensure_ascii=False),
            json_ld_errors_json=json.dumps(data.get("json_ld_errors", []), ensure_ascii=False),
            content_summary=data.get("content_summary"),
            js_rendering_warning=bool(data.get("js_rendering_warning", False)),
        )
        page.last_crawled_at = utc_now()
        self.session.add(snap)
        await self.session.flush()
        return snap

    async def get_latest_page_snapshot(self, website_id: int, url: str) -> PageSnapshot | None:
        stmt = (
            select(PageSnapshot)
            .join(Page, Page.id == PageSnapshot.page_id)
            .where(and_(Page.website_id == website_id, Page.url == url))
            .order_by(desc(PageSnapshot.crawled_at))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def save_technical_audit(
        self,
        website_id: int,
        *,
        audit_scope: str,
        pages_crawled: int,
        issues: list[dict[str, Any]],
        summary: dict[str, Any],
    ) -> TechnicalAudit:
        audit = TechnicalAudit(
            website_id=website_id,
            audit_scope=audit_scope,
            pages_crawled=pages_crawled,
            issues_found=len(issues),
            status="completed",
            summary_json=json.dumps(summary, ensure_ascii=False),
            finished_at=utc_now(),
        )
        self.session.add(audit)
        await self.session.flush()
        for item in issues:
            self.session.add(
                TechnicalIssue(
                    audit_id=audit.id,
                    page_url=item["page_url"],
                    issue_type=item["issue_type"],
                    severity=item["severity"],
                    details=item["details"],
                    fingerprint=item["fingerprint"],
                )
            )
        await self.session.flush()
        return audit

    async def save_index_inspection(
        self, website_id: int, data: dict[str, Any]
    ) -> IndexInspection:
        rec = IndexInspection(
            website_id=website_id,
            url=data["url"],
            verdict=data.get("verdict"),
            coverage_state=data.get("coverage_state"),
            last_crawl_time=data.get("last_crawl_time"),
            google_canonical=data.get("google_canonical"),
            user_canonical=data.get("user_canonical"),
            robots_txt_state=data.get("robots_txt_state"),
            indexing_state=data.get("indexing_state"),
            page_fetch_state=data.get("page_fetch_state"),
            rich_results_issues_json=json.dumps(
                data.get("rich_results_issues", []), ensure_ascii=False
            ),
            raw_response_json=json.dumps(data.get("raw", {}), ensure_ascii=False),
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_recent_index_inspection(
        self, website_id: int, url: str, *, max_age_hours: int = 24
    ) -> IndexInspection | None:
        cutoff = utc_now() - timedelta(hours=max_age_hours)
        stmt = (
            select(IndexInspection)
            .where(
                and_(
                    IndexInspection.website_id == website_id,
                    IndexInspection.url == url,
                    IndexInspection.inspected_at >= cutoff,
                )
            )
            .order_by(desc(IndexInspection.inspected_at))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def save_performance_audit(
        self, website_id: int, data: dict[str, Any]
    ) -> PerformanceAudit:
        rec = PerformanceAudit(
            website_id=website_id,
            url=data["url"],
            strategy=data["strategy"],
            performance_score=data.get("performance_score"),
            accessibility_score=data.get("accessibility_score"),
            best_practices_score=data.get("best_practices_score"),
            seo_score=data.get("seo_score"),
            lab_lcp_ms=data.get("lab_lcp_ms"),
            lab_cls=data.get("lab_cls"),
            lab_fcp_ms=data.get("lab_fcp_ms"),
            lab_tbt_ms=data.get("lab_tbt_ms"),
            lab_speed_index_ms=data.get("lab_speed_index_ms"),
            field_lcp_ms=data.get("field_lcp_ms"),
            field_cls=data.get("field_cls"),
            field_inp_ms=data.get("field_inp_ms"),
            field_fcp_ms=data.get("field_fcp_ms"),
            recommendations_json=json.dumps(
                data.get("recommendations", []), ensure_ascii=False
            ),
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_recent_performance_audit(
        self,
        website_id: int,
        url: str,
        strategy: str,
        *,
        max_age_minutes: int = 60,
    ) -> PerformanceAudit | None:
        cutoff = utc_now() - timedelta(minutes=max_age_minutes)
        stmt = (
            select(PerformanceAudit)
            .where(
                and_(
                    PerformanceAudit.website_id == website_id,
                    PerformanceAudit.url == url,
                    PerformanceAudit.strategy == strategy,
                    PerformanceAudit.audited_at >= cutoff,
                )
            )
            .order_by(desc(PerformanceAudit.audited_at))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # --- Competitors ---

    async def add_competitor(
        self, website_id: int, *, name: str, domain: str, base_url: str, notes: str | None = None
    ) -> Competitor:
        stmt = select(Competitor).where(
            and_(Competitor.website_id == website_id, Competitor.domain == domain)
        )
        comp = (await self.session.execute(stmt)).scalar_one_or_none()
        if comp is None:
            comp = Competitor(
                website_id=website_id,
                name=name,
                domain=domain,
                base_url=base_url,
                notes=notes,
            )
            self.session.add(comp)
            await self.session.flush()
        else:
            comp.is_active = True
            comp.name = name
        return comp

    async def remove_competitor(self, website_id: int, domain: str) -> bool:
        stmt = select(Competitor).where(
            and_(Competitor.website_id == website_id, Competitor.domain == domain)
        )
        comp = (await self.session.execute(stmt)).scalar_one_or_none()
        if comp is None:
            return False
        await self.session.delete(comp)
        await self.session.flush()
        return True

    async def list_competitors(self, website_id: int) -> list[Competitor]:
        stmt = (
            select(Competitor)
            .where(and_(Competitor.website_id == website_id, Competitor.is_active.is_(True)))
            .order_by(Competitor.domain.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def save_competitor_snapshot(
        self, competitor_id: int, url: str, data: dict[str, Any]
    ) -> CompetitorSnapshot:
        stmt = select(CompetitorPage).where(
            and_(CompetitorPage.competitor_id == competitor_id, CompetitorPage.url == url)
        )
        page = (await self.session.execute(stmt)).scalar_one_or_none()
        if page is None:
            page = CompetitorPage(
                competitor_id=competitor_id,
                url=url,
                page_type=data.get("page_type", "other"),
                target_keyword=data.get("target_keyword"),
            )
            self.session.add(page)
            await self.session.flush()
        snap = CompetitorSnapshot(
            competitor_page_id=page.id,
            source_url=url,
            http_status=data.get("http_status", 0),
            title=data.get("title"),
            meta_description=data.get("meta_description"),
            headings_json=json.dumps(data.get("headings", {}), ensure_ascii=False),
            word_count=data.get("word_count", 0),
            internal_links_count=data.get("internal_links_count", 0),
            structured_data_types_json=json.dumps(
                data.get("structured_data_types", []), ensure_ascii=False
            ),
            content_summary=data.get("content_summary"),
        )
        self.session.add(snap)
        await self.session.flush()
        return snap

    async def save_competitor_analysis(
        self,
        website_id: int,
        competitor_id: int,
        *,
        masaru_url: str | None,
        competitor_url: str,
        keyword: str | None,
        observations: dict[str, Any],
        ai_inference: dict[str, Any] | None,
        source: str,
    ) -> CompetitorAnalysis:
        rec = CompetitorAnalysis(
            website_id=website_id,
            competitor_id=competitor_id,
            masaru_url=masaru_url,
            competitor_url=competitor_url,
            keyword=keyword,
            observations_json=json.dumps(observations, ensure_ascii=False),
            ai_inference_json=(
                json.dumps(ai_inference, ensure_ascii=False) if ai_inference else None
            ),
            analysis_source=source,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    # --- Tasks ---

    async def next_task_code(self) -> str:
        stmt = select(func.max(SEOTask.id))
        max_id = (await self.session.execute(stmt)).scalar_one_or_none() or 0
        return f"SEO-{max_id + 1:03d}"

    async def create_task(
        self,
        website_id: int,
        *,
        issue_type: str,
        severity: str,
        keyword: str | None = None,
        affected_url: str | None = None,
        evidence: dict[str, Any] | None = None,
        ai_recommendation: str | None = None,
        suggested_title: str | None = None,
        suggested_description: str | None = None,
        issue_id: int | None = None,
        recommendation_id: int | None = None,
        is_demo: bool = False,
    ) -> SEOTask:
        code = await self.next_task_code()
        task = SEOTask(
            task_code=code,
            website_id=website_id,
            issue_id=issue_id,
            recommendation_id=recommendation_id,
            issue_type=issue_type,
            severity=severity,
            status=TaskStatus.PENDING.value,
            keyword=keyword,
            affected_url=affected_url,
            evidence_json=json.dumps(evidence or {}, ensure_ascii=False),
            ai_recommendation=ai_recommendation,
            suggested_title=suggested_title,
            suggested_description=suggested_description,
            is_demo=is_demo,
        )
        self.session.add(task)
        await self.session.flush()
        self.session.add(
            TaskEvent(
                task_id=task.id,
                event_type="created",
                to_status=TaskStatus.PENDING.value,
                detail="Task created from SEO recommendation",
            )
        )
        await self.session.flush()
        return task

    async def get_task_by_code(self, task_code: str) -> SEOTask | None:
        stmt = select(SEOTask).where(SEOTask.task_code == task_code.strip().upper())
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_tasks(
        self, website_id: int, *, status: str | None = None, limit: int = 50
    ) -> list[SEOTask]:
        stmt = select(SEOTask).where(SEOTask.website_id == website_id)
        if status:
            stmt = stmt.where(SEOTask.status == status)
        stmt = stmt.order_by(desc(SEOTask.created_at)).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def transition_task_status(
        self,
        task: SEOTask,
        new_status: TaskStatus,
        *,
        actor_user_id: int | None = None,
        detail: str | None = None,
    ) -> SEOTask:
        current = TaskStatus(task.status)
        allowed = VALID_TASK_TRANSITIONS.get(current, frozenset())
        if new_status != current and new_status not in allowed:
            raise ValueError(
                f"Invalid task status transition: {current.value} -> {new_status.value}"
            )
        old_status = task.status
        task.status = new_status.value
        if new_status == TaskStatus.IN_PROGRESS and actor_user_id:
            task.assigned_user_id = actor_user_id
        if new_status in (TaskStatus.FIXED, TaskStatus.MONITORING):
            if task.fixed_at is None:
                task.fixed_at = utc_now()
            if actor_user_id and task.fixed_by_user_id is None:
                task.fixed_by_user_id = actor_user_id
        if new_status == TaskStatus.MONITORING:
            task.monitoring_status = "monitoring_active"
        elif new_status == TaskStatus.COMPLETED:
            task.monitoring_status = "completed"

        self.session.add(
            TaskEvent(
                task_id=task.id,
                event_type="status_changed",
                from_status=old_status,
                to_status=new_status.value,
                actor_user_id=actor_user_id,
                detail=detail,
            )
        )
        await self.session.flush()
        return task

    async def add_task_note(self, task_id: int, author_user_id: int, note_text: str) -> TaskNote:
        note = TaskNote(task_id=task_id, author_user_id=author_user_id, note_text=note_text.strip())
        self.session.add(note)
        self.session.add(
            TaskEvent(
                task_id=task_id,
                event_type="note_added",
                actor_user_id=author_user_id,
                detail=note_text.strip()[:200],
            )
        )
        await self.session.flush()
        return note

    async def save_task_baseline(
        self, task_id: int, data: dict[str, Any]
    ) -> TaskBaseline:
        stmt = select(TaskBaseline).where(TaskBaseline.task_id == task_id)
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            existing = TaskBaseline(task_id=task_id)
            self.session.add(existing)
        existing.baseline_start_date = data.get("baseline_start_date")
        existing.baseline_end_date = data.get("baseline_end_date")
        existing.clicks = data.get("clicks", 0)
        existing.impressions = data.get("impressions", 0)
        existing.ctr = data.get("ctr", 0.0)
        existing.average_position = data.get("average_position", 0.0)
        existing.observed_urls_json = json.dumps(data.get("observed_urls", []), ensure_ascii=False)
        existing.title_before = data.get("title_before")
        existing.description_before = data.get("description_before")
        existing.title_after = data.get("title_after")
        existing.description_after = data.get("description_after")
        existing.captured_at = utc_now()
        await self.session.flush()
        return existing

    async def save_task_review(
        self, task_id: int, window_days: int, data: dict[str, Any]
    ) -> TaskPerformanceReview:
        stmt = select(TaskPerformanceReview).where(
            and_(
                TaskPerformanceReview.task_id == task_id,
                TaskPerformanceReview.window_days == window_days,
            )
        )
        review = (await self.session.execute(stmt)).scalar_one_or_none()
        if review is None:
            review = TaskPerformanceReview(task_id=task_id, window_days=window_days)
            self.session.add(review)
        for field in (
            "post_start_date",
            "post_end_date",
            "before_clicks",
            "after_clicks",
            "before_impressions",
            "after_impressions",
            "before_ctr",
            "after_ctr",
            "before_position",
            "after_position",
            "outcome",
            "notes",
        ):
            if field in data:
                setattr(review, field, data[field])
        review.reviewed_at = utc_now()
        await self.session.flush()
        return review

    # --- Notification Deduplication, Jobs, API Usage, Events ---

    async def should_send_notification(
        self,
        fingerprint: str,
        state_hash: str,
        *,
        cooldown_hours: int = 24,
    ) -> bool:
        """Return True if no identical state was notified within cooldown_hours."""
        stmt = (
            select(NotificationLog)
            .where(NotificationLog.fingerprint == fingerprint)
            .order_by(desc(NotificationLog.sent_at))
            .limit(1)
        )
        last = (await self.session.execute(stmt)).scalar_one_or_none()
        if last is None:
            return True
        if last.state_hash != state_hash:
            return True
        last_sent = last.sent_at
        if last_sent.tzinfo is None:
            from datetime import UTC

            last_sent = last_sent.replace(tzinfo=UTC)
        return (utc_now() - last_sent) >= timedelta(hours=cooldown_hours)

    async def log_notification(
        self,
        *,
        fingerprint: str,
        state_hash: str,
        notification_type: str,
        severity: str,
        channel_id: int | None,
        message_summary: str,
    ) -> NotificationLog:
        row = NotificationLog(
            fingerprint=fingerprint,
            state_hash=state_hash,
            notification_type=notification_type,
            severity=severity,
            channel_id=channel_id,
            message_summary=message_summary[:500],
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def start_job_log(self, job_name: str, trigger_source: str = "schedule") -> JobLog:
        row = JobLog(job_name=job_name, status="running", trigger_source=trigger_source)
        self.session.add(row)
        await self.session.flush()
        return row

    async def finish_job_log(
        self,
        job_log: JobLog,
        *,
        status: str,
        summary: str | None = None,
        error_message: str | None = None,
    ) -> JobLog:
        job_log.status = status
        job_log.summary = summary
        job_log.error_message = error_message
        job_log.finished_at = utc_now()
        await self.session.flush()
        return job_log

    async def get_recent_jobs(self, limit: int = 15) -> list[JobLog]:
        stmt = select(JobLog).order_by(desc(JobLog.started_at)).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def record_api_usage(
        self,
        service_name: str,
        endpoint: str,
        *,
        status_code: int | None = None,
        tokens_used: int | None = None,
        error_message: str | None = None,
        usage_date: date | None = None,
    ) -> APIUsageLog:
        row = APIUsageLog(
            service_name=service_name,
            endpoint=endpoint,
            usage_date=usage_date or local_today(),
            request_count=1,
            status_code=status_code,
            tokens_used=tokens_used,
            error_message=error_message[:500] if error_message else None,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_daily_api_usage_count(
        self, service_name: str, usage_date: date | None = None
    ) -> int:
        target_date = usage_date or local_today()
        stmt = select(func.coalesce(func.sum(APIUsageLog.request_count), 0)).where(
            and_(
                APIUsageLog.service_name == service_name,
                APIUsageLog.usage_date == target_date,
            )
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def get_daily_api_usage_summary(
        self, service_name: str, usage_date: date | None = None
    ) -> dict[str, int]:
        """Return today's request count, total tokens used, and error count for an API service."""
        target_date = usage_date or local_today()
        stmt = select(
            func.coalesce(func.sum(APIUsageLog.request_count), 0),
            func.coalesce(func.sum(APIUsageLog.tokens_used), 0),
            func.count(APIUsageLog.error_message),
        ).where(
            and_(
                APIUsageLog.service_name == service_name,
                APIUsageLog.usage_date == target_date,
            )
        )
        row = (await self.session.execute(stmt)).one()
        return {
            "requests": int(row[0] or 0),
            "tokens_used": int(row[1] or 0),
            "errors": int(row[2] or 0),
        }

    async def log_application_event(
        self,
        event_type: str,
        message: str,
        *,
        severity: str = "info",
        actor_user_id: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ApplicationEvent:
        row = ApplicationEvent(
            event_type=event_type,
            severity=severity,
            actor_user_id=actor_user_id,
            message=message,
            metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata else None,
        )
        self.session.add(row)
        await self.session.flush()
        return row

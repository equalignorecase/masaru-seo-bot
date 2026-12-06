"""Keyword monitoring, rule engine evaluation, and deduplicated Discord alert dispatch."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from app.constants import COLOR_WARNING
from database.repositories.seo_repo import SEORepository
from engine.rule_engine import RuleThresholds, SEORuleEngine
from ui.embeds import build_status_embed, severity_color
from ui.labels import action_hint_for_issue, label_issue_type, label_severity
from ui.views import SEOAlertView
from utils.datetime import comparison_windows

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.jobs.monitor_keywords")


async def run_monitor_keywords_job(bot: MasaruSEOBot) -> dict[str, Any]:
    """Evaluate deterministic SEO rules and send deduplicated alerts for new/changed issues."""
    async with bot.db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_primary_website()
        if website is None:
            return {"status": "skipped", "issues": 0, "alerts_sent": 0}

        latest = await repo.get_latest_metric_date(website.id, "site")
        if latest is None:
            return {"status": "skipped", "reason": "No GSC data", "issues": 0, "alerts_sent": 0}

        (cur_s, cur_e), (prev_s, prev_e) = comparison_windows(latest, 7)
        cur_site = await repo.get_daily_metrics(
            website.id, start_date=cur_s, end_date=cur_e, aggregation_level="site"
        )
        prev_site = await repo.get_daily_metrics(
            website.id, start_date=prev_s, end_date=prev_e, aggregation_level="site"
        )
        cur_kw = await repo.get_daily_metrics(
            website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword"
        )
        prev_kw = await repo.get_daily_metrics(
            website.id, start_date=prev_s, end_date=prev_e, aggregation_level="keyword"
        )
        cur_kw_url = await repo.get_daily_metrics(
            website.id, start_date=cur_s, end_date=cur_e, aggregation_level="keyword_url"
        )

        # Load keyword targets
        kws = await repo.list_keywords(website.id, tracked_only=True)
        targets: dict[str, str] = {}
        for kw in kws:
            t = await repo.get_keyword_primary_target(kw.id)
            if t:
                targets[kw.query] = t.target_url

        # Load thresholds (DB overrides .env defaults)
        db_t = await repo.get_thresholds(website.id)
        thresholds = RuleThresholds(
            ranking_drop_positions=db_t["ranking_drop"].threshold_value
            if "ranking_drop" in db_t
            else bot.settings.ranking_drop_threshold,
            traffic_drop_percent=db_t["traffic_drop"].threshold_value
            if "traffic_drop" in db_t
            else bot.settings.traffic_drop_threshold,
            low_ctr_ratio=db_t["low_ctr"].threshold_value
            if "low_ctr" in db_t
            else bot.settings.low_ctr_threshold,
            min_impressions=int(db_t["min_impressions"].threshold_value)
            if "min_impressions" in db_t
            else bot.settings.min_impressions,
            wrong_url_share=bot.settings.wrong_url_impression_share_threshold,
        )

        detected = SEORuleEngine(thresholds).evaluate_search_metrics(
            current_site_rows=cur_site,
            previous_site_rows=prev_site,
            current_kw_rows=cur_kw,
            previous_kw_rows=prev_kw,
            current_kw_url_rows=cur_kw_url,
            keyword_targets=targets,
        )

        alerts_sent = 0
        alert_channel_id = bot.settings.resolve_channel_id("ranking_alerts")

        for item in detected:
            issue, _changed = await repo.upsert_seo_issue(
                website.id,
                issue_type=item.issue_type,
                severity=item.severity,
                fingerprint=item.fingerprint,
                state_hash=item.state_hash,
                title=item.title,
                summary=item.summary,
                evidence=item.evidence,
                keyword=item.keyword,
                affected_url=item.affected_url,
                confidence=item.confidence,
            )
            should_notify = await repo.should_send_notification(
                item.fingerprint,
                item.state_hash,
                cooldown_hours=bot.settings.alert_cooldown_hours,
            )
            if should_notify and alert_channel_id:
                embed = build_status_embed(
                    f"แจ้งเตือน SEO: {item.title}",
                    item.summary,
                    color=severity_color(item.severity) or COLOR_WARNING,
                    fields=[
                        ("ความเร่งด่วน", label_severity(item.severity), True),
                        ("ประเภทปัญหา", label_issue_type(item.issue_type), True),
                        ("ควรทำอะไรต่อ", action_hint_for_issue(item.issue_type), False),
                    ],
                )
                sent = await bot.send_to_channel(
                    alert_channel_id, embed=embed, view=SEOAlertView(issue.id)
                )
                if sent:
                    await repo.log_notification(
                        fingerprint=item.fingerprint,
                        state_hash=item.state_hash,
                        notification_type=item.issue_type,
                        severity=item.severity,
                        channel_id=alert_channel_id,
                        message_summary=f"{issue.title}: {issue.summary}",
                    )
                    alerts_sent += 1

        return {"status": "success", "issues": len(detected), "alerts_sent": alerts_sent}

"""Unit tests for CTR, weighted position, % change, rule engine, wrong URL, cannibalization, scoring."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.constants import CannibalizationLevel, IssueType, ReviewOutcome
from engine.cannibalization import detect_cannibalization
from engine.opportunity_engine import score_keyword_opportunity
from engine.performance_analyzer import (
    aggregate_metrics,
    calculate_change,
    calculate_ctr,
    calculate_weighted_position,
    compare_periods,
    evaluate_before_after,
)
from engine.rule_engine import RuleThresholds, SEORuleEngine
from engine.url_analyzer import analyze_wrong_landing_page


def _row(
    *,
    metric_date: date = date(2026, 11, 1),
    query: str = "",
    page_url: str = "",
    clicks: int = 0,
    impressions: int = 0,
    average_position: float = 10.0,
    freshness_status: str = "final",
) -> SimpleNamespace:
    return SimpleNamespace(
        metric_date=metric_date,
        query=query,
        page_url=page_url,
        clicks=clicks,
        impressions=impressions,
        ctr=calculate_ctr(clicks, impressions),
        average_position=average_position,
        freshness_status=freshness_status,
    )


def test_ctr_calculation_and_zero_impressions() -> None:
    assert calculate_ctr(50, 1000) == 0.05
    assert calculate_ctr(0, 0) == 0.0
    # Aggregate CTR must be Total Clicks / Total Impressions, not mean of row CTRs
    agg = aggregate_metrics([_row(clicks=1, impressions=10), _row(clicks=9, impressions=990)])
    assert agg.clicks == 10
    assert agg.impressions == 1000
    assert agg.ctr == 0.01  # NOT (0.10 + 0.009)/2 = 0.0545


def test_weighted_average_position() -> None:
    rows = [
        _row(impressions=100, average_position=2.0),
        _row(impressions=300, average_position=6.0),
    ]
    # (100*2 + 300*6) / 400 = 2000 / 400 = 5.0
    assert calculate_weighted_position(rows) == 5.0
    assert calculate_weighted_position([_row(impressions=0, average_position=5.0)]) == 0.0


def test_percentage_change_handles_zero_previous() -> None:
    zero_to_ten = calculate_change(10, 0)
    assert zero_to_ten.percentage_change is None
    assert zero_to_ten.trend == "new"

    zero_to_zero = calculate_change(0, 0)
    assert zero_to_zero.percentage_change is None
    assert zero_to_zero.trend == "flat"

    pos_improved = calculate_change(4.0, 8.0, lower_is_better=True)
    assert pos_improved.trend == "up"
    assert pos_improved.percentage_change == -50.0


def test_compare_periods_warns_on_unequal_days() -> None:
    cur = [_row(metric_date=date(2026, 11, 10), clicks=100, impressions=1000)]
    prev = [
        _row(metric_date=date(2026, 11, 1), clicks=50, impressions=500),
        _row(metric_date=date(2026, 11, 2), clicks=50, impressions=500),
        _row(metric_date=date(2026, 11, 3), clicks=50, impressions=500),
    ]
    comp = compare_periods(
        cur,
        prev,
        current_start=date(2026, 11, 8),
        current_end=date(2026, 11, 14),
        previous_start=date(2026, 11, 1),
        previous_end=date(2026, 11, 7),
    )
    assert comp.is_data_comparable is False
    assert comp.warning is not None


def test_wrong_landing_page_detection_and_unconfigured() -> None:
    unconf = analyze_wrong_landing_page(
        keyword="สว่านไร้สาย",
        target_url=None,
        keyword_url_rows=[],
    )
    assert unconf["status"] == "target_url_not_configured"
    assert unconf["is_wrong_url"] is False

    rows = [
        _row(
            query="สว่านไร้สาย",
            page_url="https://masaru.example.com/blogs/news/cordless-drill-guide",
            clicks=15,
            impressions=800,
            average_position=4.5,
        ),
        _row(
            query="สว่านไร้สาย",
            page_url="https://masaru.example.com/collections/cordless-drill",
            clicks=2,
            impressions=200,
            average_position=9.2,
        ),
    ]
    res = analyze_wrong_landing_page(
        keyword="สว่านไร้สาย",
        target_url="/collections/cordless-drill",
        keyword_url_rows=rows,
        min_impressions=200,
        non_target_share_threshold=0.5,
    )
    assert res["is_wrong_url"] is True
    assert res["dominant_impression_share"] == 0.8
    assert res["target_impression_share"] == 0.2


def test_cannibalization_detection_levels() -> None:
    cur_rows = [
        _row(query="เครื่องเจียร", page_url="https://masaru.example.com/p1", impressions=600, clicks=10, average_position=6.0),
        _row(query="เครื่องเจียร", page_url="https://masaru.example.com/p2", impressions=400, clicks=8, average_position=7.5),
    ]
    prev_rows = [
        _row(query="เครื่องเจียร", page_url="https://masaru.example.com/p2", impressions=700, clicks=12, average_position=5.5),
    ]
    findings = detect_cannibalization(cur_rows, previous_keyword_url_rows=prev_rows)
    assert len(findings) == 1
    assert findings[0]["level"] == CannibalizationLevel.HIGH_PRIORITY.value
    assert findings[0]["dominant_flipped"] is True


def test_rule_engine_detects_ranking_drop_traffic_drop_low_ctr_and_page2() -> None:
    engine = SEORuleEngine(RuleThresholds(min_impressions=200))
    cur_site = [_row(metric_date=date(2026, 11, 8), clicks=50, impressions=2000)]
    prev_site = [_row(metric_date=date(2026, 11, 1), clicks=100, impressions=2500)]
    cur_kw = [
        _row(query="สว่านไร้สาย", clicks=3, impressions=1000, average_position=5.0),  # low CTR
        _row(query="บล็อกไฟฟ้า", clicks=20, impressions=500, average_position=12.0),  # rank drop + page 2
    ]
    prev_kw = [
        _row(query="สว่านไร้สาย", clicks=5, impressions=900, average_position=4.5),
        _row(query="บล็อกไฟฟ้า", clicks=40, impressions=600, average_position=6.0),
    ]
    cur_kw_url = [
        _row(
            query="สว่านไร้สาย",
            page_url="https://masaru.example.com/collections/cordless-drill",
            clicks=3,
            impressions=900,
            average_position=5.0,
        ),
        _row(
            query="สว่านไร้สาย",
            page_url="https://masaru.example.com/blogs/news/guide",
            clicks=0,
            impressions=100,
            average_position=8.0,
        ),
    ]
    issues = engine.evaluate_search_metrics(
        current_site_rows=cur_site,
        previous_site_rows=prev_site,
        current_kw_rows=cur_kw,
        previous_kw_rows=prev_kw,
        current_kw_url_rows=cur_kw_url,
        keyword_targets={},
    )
    types = {i.issue_type for i in issues}
    assert IssueType.TRAFFIC_DROP.value in types
    assert IssueType.LOW_CTR.value in types
    assert IssueType.RANKING_DROP.value in types
    assert IssueType.KEYWORD_OPPORTUNITY.value in types
    low_ctr_issue = next(i for i in issues if i.issue_type == IssueType.LOW_CTR.value)
    assert low_ctr_issue.affected_url == "https://masaru.example.com/collections/cordless-drill"


def test_opportunity_scoring_and_before_after() -> None:
    opp = score_keyword_opportunity(
        query="เครื่องฉีดน้ำแรงดันสูง",
        impressions=4000,
        clicks=20,
        ctr=0.005,
        average_position=6.5,
        impression_growth_pct=30.0,
        priority="high",
    )
    assert opp.opportunity_score > 70.0
    assert opp.opportunity_type == "low_ctr_opportunity"

    assert (
        evaluate_before_after(
            before_clicks=10,
            after_clicks=25,
            before_impressions=500,
            after_impressions=700,
            before_ctr=0.02,
            after_ctr=0.035,
            before_position=8.0,
            after_position=5.0,
            post_days_available=7,
            required_days=7,
        )
        == ReviewOutcome.IMPROVED.value
    )
    assert (
        evaluate_before_after(
            before_clicks=10,
            after_clicks=10,
            before_impressions=500,
            after_impressions=500,
            before_ctr=0.02,
            after_ctr=0.02,
            before_position=8.0,
            after_position=8.0,
            post_days_available=3,
            required_days=7,
        )
        == ReviewOutcome.MONITORING_PENDING.value
    )

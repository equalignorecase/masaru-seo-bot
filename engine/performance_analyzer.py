"""SEO performance aggregation, period comparison, and before/after task evaluation."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any

from app.constants import FreshnessStatus, ReviewOutcome
from schemas.metrics import MetricAggregate, MetricChange, PeriodComparison


def calculate_ctr(total_clicks: int, total_impressions: int) -> float:
    """Compute true aggregate CTR = Total Clicks / Total Impressions (never average row CTRs)."""
    if total_impressions <= 0:
        return 0.0
    return total_clicks / total_impressions


def calculate_weighted_position(rows: Iterable[Any]) -> float:
    """Compute impression-weighted average position for rows at the same aggregation level."""
    total_impressions = 0
    weighted_sum = 0.0
    for row in rows:
        impressions = int(getattr(row, "impressions", 0))
        position = float(getattr(row, "average_position", 0.0))
        if impressions > 0 and position > 0:
            total_impressions += impressions
            weighted_sum += position * impressions
    if total_impressions <= 0:
        return 0.0
    return weighted_sum / total_impressions


def aggregate_metrics(rows: Iterable[Any]) -> MetricAggregate:
    """Aggregate metric rows safely without mixing aggregation levels."""
    row_list = list(rows)
    if not row_list:
        return MetricAggregate()

    total_clicks = sum(int(getattr(r, "clicks", 0)) for r in row_list)
    total_impressions = sum(int(getattr(r, "impressions", 0)) for r in row_list)
    ctr = calculate_ctr(total_clicks, total_impressions)
    avg_pos = calculate_weighted_position(row_list)
    unique_dates = {getattr(r, "metric_date", None) for r in row_list if getattr(r, "metric_date", None)}
    latest_date = max(unique_dates) if unique_dates else None
    has_prelim = any(
        getattr(r, "freshness_status", FreshnessStatus.FINAL.value) == FreshnessStatus.PRELIMINARY.value
        for r in row_list
    )

    return MetricAggregate(
        clicks=total_clicks,
        impressions=total_impressions,
        ctr=round(ctr, 6),
        average_position=round(avg_pos, 2),
        days_with_data=len(unique_dates),
        latest_date=latest_date,
        has_preliminary_data=has_prelim,
    )


def calculate_change(
    current: float,
    previous: float,
    *,
    lower_is_better: bool = False,
) -> MetricChange:
    """Compute absolute and percentage change safely (previous == 0 never yields Infinity)."""
    abs_change = current - previous
    if previous == 0:
        pct_change = None
        trend = "flat" if current == 0 else "new"
    else:
        pct_change = round((abs_change / previous) * 100.0, 2)
        if abs(abs_change) < 1e-9:
            trend = "flat"
        elif lower_is_better:
            trend = "up" if abs_change < 0 else "down"
        else:
            trend = "up" if abs_change > 0 else "down"

    return MetricChange(
        current=round(current, 6),
        previous=round(previous, 6),
        absolute_change=round(abs_change, 6),
        percentage_change=pct_change,
        trend=trend,
    )


def compare_periods(
    current_rows: Iterable[Any],
    previous_rows: Iterable[Any],
    *,
    current_start: date,
    current_end: date,
    previous_start: date,
    previous_end: date,
) -> PeriodComparison:
    """Compare two equal-length periods and warn if data completeness is unequal."""
    cur = aggregate_metrics(current_rows)
    prev = aggregate_metrics(previous_rows)

    comparable = True
    warning: str | None = None
    if cur.days_with_data == 0 or prev.days_with_data == 0:
        comparable = False
        warning = "ข้อมูลไม่ครบทั้งสองช่วงเวลา ไม่สามารถเปรียบเทียบได้เต็มรูปแบบ"
    elif abs(cur.days_with_data - prev.days_with_data) >= 2:
        comparable = False
        warning = (
            f"จำนวนวันที่มีข้อมูลไม่เท่ากัน (ปัจจุบัน {cur.days_with_data} วัน vs ก่อนหน้า {prev.days_with_data} วัน)"
        )
    elif cur.has_preliminary_data:
        warning = "ช่วงเวลาปัจจุบันมีข้อมูล Preliminary จาก GSC ซึ่งอาจยังเปลี่ยนแปลงได้"

    return PeriodComparison(
        current_start=current_start,
        current_end=current_end,
        previous_start=previous_start,
        previous_end=previous_end,
        clicks=calculate_change(cur.clicks, prev.clicks),
        impressions=calculate_change(cur.impressions, prev.impressions),
        ctr=calculate_change(cur.ctr, prev.ctr),
        average_position=calculate_change(
            cur.average_position, prev.average_position, lower_is_better=True
        ),
        is_data_comparable=comparable,
        warning=warning,
    )


def evaluate_before_after(
    *,
    before_clicks: int,
    after_clicks: int,
    before_impressions: int,
    after_impressions: int,
    before_ctr: float,
    after_ctr: float,
    before_position: float,
    after_position: float,
    post_days_available: int,
    required_days: int,
) -> str:
    """Classify before/after SEO task outcome conservatively without claiming causality."""
    if post_days_available < required_days:
        return ReviewOutcome.MONITORING_PENDING.value
    if before_impressions < 50 and after_impressions < 50:
        return ReviewOutcome.INSUFFICIENT_DATA.value

    clicks_delta = after_clicks - before_clicks
    ctr_delta = after_ctr - before_ctr
    pos_improvement = before_position - after_position  # positive = improved rank

    improved_signals = 0
    declined_signals = 0

    if before_clicks > 0:
        clicks_pct = (clicks_delta / before_clicks) * 100.0
        if clicks_pct >= 10.0:
            improved_signals += 1
        elif clicks_pct <= -10.0:
            declined_signals += 1
    elif after_clicks >= 5:
        improved_signals += 1

    if ctr_delta >= 0.003:
        improved_signals += 1
    elif ctr_delta <= -0.003:
        declined_signals += 1

    if before_position > 0 and after_position > 0:
        if pos_improvement >= 1.0:
            improved_signals += 1
        elif pos_improvement <= -1.0:
            declined_signals += 1

    if improved_signals > declined_signals and improved_signals >= 1:
        return ReviewOutcome.IMPROVED.value
    if declined_signals > improved_signals and declined_signals >= 1:
        return ReviewOutcome.DECLINED.value
    return ReviewOutcome.NO_SIGNIFICANT_CHANGE.value

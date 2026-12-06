"""Schemas for GSC metrics, period comparisons, and performance monitoring."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class MetricAggregate(BaseModel):
    clicks: int = 0
    impressions: int = 0
    ctr: float = 0.0
    average_position: float = 0.0
    days_with_data: int = 0
    latest_date: date | None = None
    has_preliminary_data: bool = False


class MetricChange(BaseModel):
    current: float
    previous: float
    absolute_change: float
    percentage_change: float | None = None  # None when previous == 0 (never Infinity)
    trend: str = "flat"  # up | down | flat | new


class PeriodComparison(BaseModel):
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    clicks: MetricChange
    impressions: MetricChange
    ctr: MetricChange
    average_position: MetricChange
    is_data_comparable: bool = True
    warning: str | None = None


class GSCMetricRow(BaseModel):
    metric_date: date
    query: str = ""
    page_url: str = ""
    country: str = "tha"
    device: str = "ALL"
    search_type: str = "web"
    aggregation_level: str = "keyword_url"
    clicks: int = Field(ge=0)
    impressions: int = Field(ge=0)
    ctr: float = Field(ge=0.0, le=1.0)
    average_position: float = Field(ge=0.0)
    freshness_status: str = "final"

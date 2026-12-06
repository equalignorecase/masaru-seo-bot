"""Schemas for SEO task management and before/after performance reviews."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class TaskSummarySchema(BaseModel):
    task_code: str
    issue_type: str
    severity: str
    status: str
    keyword: str | None = None
    affected_url: str | None = None
    suggested_title: str | None = None
    suggested_description: str | None = None
    monitoring_status: str = "not_started"
    metadata_verified: bool | None = None
    created_at: datetime | None = None


class BeforeAfterReviewSchema(BaseModel):
    task_code: str
    window_days: int
    before_clicks: int
    after_clicks: int
    before_impressions: int
    after_impressions: int
    before_ctr: float
    after_ctr: float
    before_position: float
    after_position: float
    outcome: str
    external_factors_note: str = (
        "หมายเหตุ: การเปลี่ยนแปลงอาจได้รับผลกระทบจากปัจจัยภายนอก เช่น Seasonality, "
        "Search Demand หรือการอัปเดตอัลกอริทึมของ Google ไม่สามารถสรุปได้ 100% ว่าเกิดจากการแก้ไขเพียงอย่างเดียว"
    )

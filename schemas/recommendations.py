"""Schemas for recommendations and keyword opportunities."""

from __future__ import annotations

from pydantic import BaseModel, Field


class OpportunityScoreBreakdown(BaseModel):
    impressions_score: float
    position_score: float
    ctr_gap_score: float
    growth_score: float
    priority_score: float
    total_score: float


class KeywordOpportunitySchema(BaseModel):
    query: str
    page_url: str | None = None
    opportunity_type: str
    opportunity_score: float
    impressions: int
    clicks: int
    ctr: float
    average_position: float
    breakdown: OpportunityScoreBreakdown
    rationale: str


class RecommendationBundle(BaseModel):
    source: str  # gemini | rule_based
    analysis: dict[str, object] = Field(default_factory=dict)
    is_fallback: bool = False
    fallback_reason: str | None = None

"""Schemas for deterministic SEO rule detections and AI structured output."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DetectedIssueSchema(BaseModel):
    issue_type: str
    severity: str
    fingerprint: str
    state_hash: str
    title: str
    summary: str
    keyword: str | None = None
    affected_url: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    confidence: str = "medium"


class AIAnalysisOutput(BaseModel):
    """Strict Structured JSON output schema validated on every Gemini response."""

    issue_type: str
    severity: str
    affected_url: str
    keyword: str
    summary: str
    evidence: list[str] = Field(default_factory=list)
    possible_causes: list[str] = Field(default_factory=list)
    search_intent: str
    recommendations: list[str] = Field(default_factory=list)
    current_title: str = ""
    suggested_title: str = ""
    current_description: str = ""
    suggested_description: str = ""
    content_suggestions: list[str] = Field(default_factory=list)
    internal_link_suggestions: list[str] = Field(default_factory=list)
    expected_impact: str
    confidence: str
    limitations: list[str] = Field(default_factory=list)


class MetadataVariant(BaseModel):
    title: str
    description: str
    rationale: str
    title_length: int = 0
    description_length: int = 0
    length_warning: str | None = None


class MetadataSuggestionOutput(BaseModel):
    affected_url: str
    keyword: str
    page_type: str
    search_intent: str
    current_title: str = ""
    current_description: str = ""
    variants: list[MetadataVariant] = Field(min_length=1, max_length=3)
    additional_recommendations: list[str] = Field(default_factory=list)
    confidence: str = "medium"
    limitations: list[str] = Field(default_factory=list)


class CompetitorAIOutput(BaseModel):
    competitor_domain: str
    masaru_url: str = ""
    competitor_url: str
    competitor_strengths: list[str] = Field(default_factory=list)
    masaru_weaknesses: list[str] = Field(default_factory=list)
    content_topics_to_consider: list[str] = Field(default_factory=list)
    search_intent_differences: str = ""
    onpage_seo_opportunities: list[str] = Field(default_factory=list)
    product_content_opportunities: list[str] = Field(default_factory=list)
    confidence: str = "medium"
    limitations: list[str] = Field(default_factory=list)


class ContentGapArticleIdea(BaseModel):
    title: str
    target_keywords: list[str] = Field(default_factory=list)
    search_intent: str = "informational"
    suggested_h2_topics: list[str] = Field(default_factory=list)
    why_important: str = ""


class PageImprovementIdea(BaseModel):
    page_url: str
    target_keyword: str
    recommended_additions: list[str] = Field(default_factory=list)
    expected_benefit: str = ""


class ContentGapAIOutput(BaseModel):
    executive_summary: str
    priority_actions: list[str] = Field(default_factory=list)
    page_improvements: list[PageImprovementIdea] = Field(default_factory=list)
    new_article_ideas: list[ContentGapArticleIdea] = Field(default_factory=list)
    confidence: str = "medium"
    limitations: list[str] = Field(default_factory=list)

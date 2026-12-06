"""Explainable Keyword Opportunity Scoring Engine (explicit weighted formula)."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from engine.keyword_analyzer import summarize_keywords
from schemas.recommendations import KeywordOpportunitySchema, OpportunityScoreBreakdown

DEFAULT_OPPORTUNITY_WEIGHTS: dict[str, float] = {
    "impressions": 0.30,
    "position": 0.25,
    "ctr_gap": 0.20,
    "growth": 0.15,
    "priority": 0.10,
}

PRIORITY_BONUS: dict[str, float] = {
    "high": 100.0,
    "medium": 60.0,
    "low": 30.0,
}


def score_keyword_opportunity(
    *,
    query: str,
    impressions: int,
    clicks: int,
    ctr: float,
    average_position: float,
    impression_growth_pct: float = 0.0,
    priority: str = "medium",
    page_url: str | None = None,
    weights: dict[str, float] | None = None,
    low_ctr_threshold: float = 0.01,
) -> KeywordOpportunitySchema:
    """Compute an explainable 0-100 Opportunity Score (never called Google Ranking Score)."""
    w = weights or DEFAULT_OPPORTUNITY_WEIGHTS

    # Log-scaled impression factor (0..100; ~10,000 impressions -> ~100)
    imp_score = min(100.0, (math.log10(max(1, impressions)) / 4.0) * 100.0)

    # Position factor: striking distance (4..20) scores highest
    if 4.0 <= average_position <= 10.0:
        pos_score = 95.0
    elif 10.0 < average_position <= 20.0:
        pos_score = 85.0
    elif 1.0 <= average_position < 4.0:
        pos_score = 55.0
    elif 20.0 < average_position <= 35.0:
        pos_score = 45.0
    else:
        pos_score = 15.0

    # CTR gap relative to conservative expected baseline by rank band
    expected_ctr = 0.05 if average_position <= 5 else (0.025 if average_position <= 10 else 0.01)
    ctr_gap = max(0.0, expected_ctr - ctr)
    ctr_gap_score = min(100.0, (ctr_gap / expected_ctr) * 100.0) if expected_ctr > 0 else 0.0

    # Growth factor
    growth_score = max(0.0, min(100.0, 50.0 + impression_growth_pct * 0.5))

    # User-configured keyword priority
    prio_score = PRIORITY_BONUS.get(priority.lower(), 50.0)

    total = (
        imp_score * w.get("impressions", 0.30)
        + pos_score * w.get("position", 0.25)
        + ctr_gap_score * w.get("ctr_gap", 0.20)
        + growth_score * w.get("growth", 0.15)
        + prio_score * w.get("priority", 0.10)
    )

    if 1.0 <= average_position <= 10.0 and ctr < low_ctr_threshold:
        opp_type = "low_ctr_opportunity"
        rationale = f"ติดหน้าแรก (Pos {average_position:.1f}) มี {impressions:,} impressions แต่ CTR ต่ำ ({ctr * 100:.2f}%)"
    elif 11.0 <= average_position <= 20.0:
        opp_type = "page_2_opportunity"
        rationale = f"อยู่หน้า 2 (Pos {average_position:.1f}) มี {impressions:,} impressions มีโอกาสผลักดันขึ้นหน้าแรก"
    elif impression_growth_pct >= 25.0:
        opp_type = "emerging_keyword"
        rationale = f"Impressions เติบโต +{impression_growth_pct:.1f}% ({impressions:,} impressions)"
    elif len(query.split()) >= 3:
        opp_type = "long_tail_opportunity"
        rationale = f"Long-tail keyword มี {impressions:,} impressions (Pos {average_position:.1f})"
    else:
        opp_type = "quick_win"
        rationale = f"มีศักยภาพเพิ่ม Traffic จาก {impressions:,} impressions ที่ Pos {average_position:.1f}"

    return KeywordOpportunitySchema(
        query=query,
        page_url=page_url,
        opportunity_type=opp_type,
        opportunity_score=round(total, 2),
        impressions=impressions,
        clicks=clicks,
        ctr=round(ctr, 6),
        average_position=round(average_position, 2),
        breakdown=OpportunityScoreBreakdown(
            impressions_score=round(imp_score, 1),
            position_score=round(pos_score, 1),
            ctr_gap_score=round(ctr_gap_score, 1),
            growth_score=round(growth_score, 1),
            priority_score=round(prio_score, 1),
            total_score=round(total, 2),
        ),
        rationale=rationale,
    )


def find_keyword_opportunities(
    current_rows: Iterable[Any],
    previous_rows: Iterable[Any],
    *,
    keyword_priorities: dict[str, str] | None = None,
    min_impressions: int = 200,
    low_ctr_threshold: float = 0.01,
    limit: int = 20,
) -> list[KeywordOpportunitySchema]:
    """Rank top keyword opportunities from real GSC data."""
    cur_list = summarize_keywords(current_rows)
    prev_map = {k["query"]: k for k in summarize_keywords(previous_rows)}
    prio_map = keyword_priorities or {}

    scored: list[KeywordOpportunitySchema] = []
    for item in cur_list:
        if item["impressions"] < min_impressions:
            continue
        prev = prev_map.get(item["query"])
        growth_pct = 0.0
        if prev and prev["impressions"] > 0:
            growth_pct = ((item["impressions"] - prev["impressions"]) / prev["impressions"]) * 100.0
        scored.append(
            score_keyword_opportunity(
                query=item["query"],
                impressions=item["impressions"],
                clicks=item["clicks"],
                ctr=item["ctr"],
                average_position=item["average_position"],
                impression_growth_pct=growth_pct,
                priority=prio_map.get(item["query"], "medium"),
                low_ctr_threshold=low_ctr_threshold,
            )
        )
    scored.sort(key=lambda x: x.opportunity_score, reverse=True)
    return scored[:limit]

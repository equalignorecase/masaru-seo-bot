"""Keyword performance aggregation, automatic discovery, and heuristic intent classification."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.constants import SearchIntent
from engine.performance_analyzer import calculate_ctr, calculate_weighted_position

TRANSACTIONAL_TERMS = ("ซื้อ", "ราคา", "โปรโมชั่น", "ส่วนลด", "สั่งซื้อ", "ร้าน", "ขาย", "พร้อมส่ง", "ถูก")
COMMERCIAL_TERMS = ("รีวิว", "ยี่ห้อไหนดี", "รุ่นไหนดี", "เปรียบเทียบ", "แนะนำ", "ดีไหม", "vs")
INFORMATIONAL_TERMS = ("วิธี", "คืออะไร", "ใช้งาน", "ซ่อม", "เลือกยังไง", "คู่มือ", "ต่างกันยังไง", "how to")


def classify_intent_heuristic(query: str, brand_terms: Iterable[str] = ("masaru", "มาซารุ")) -> str:
    """Fast deterministic intent classification (fallback when AI is not called)."""
    q = query.lower().strip()
    if any(b in q for b in brand_terms):
        return SearchIntent.NAVIGATIONAL.value
    if any(t in q for t in TRANSACTIONAL_TERMS):
        return SearchIntent.TRANSACTIONAL.value
    if any(t in q for t in COMMERCIAL_TERMS):
        return SearchIntent.COMMERCIAL.value
    if any(t in q for t in INFORMATIONAL_TERMS):
        return SearchIntent.INFORMATIONAL.value
    return SearchIntent.COMMERCIAL.value


def summarize_keywords(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """Group keyword-level daily rows into aggregated per-keyword metrics."""
    grouped: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        q = getattr(row, "query", "")
        if q:
            grouped[q].append(row)

    summary: list[dict[str, Any]] = []
    for query, items in grouped.items():
        clicks = sum(int(getattr(i, "clicks", 0)) for i in items)
        impressions = sum(int(getattr(i, "impressions", 0)) for i in items)
        ctr = calculate_ctr(clicks, impressions)
        avg_pos = calculate_weighted_position(items)
        summary.append(
            {
                "query": query,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": round(ctr, 6),
                "average_position": round(avg_pos, 2),
                "word_count": len(query.split()),
                "is_long_tail": len(query.split()) >= 3 or len(query) >= 18,
                "intent": classify_intent_heuristic(query),
            }
        )
    summary.sort(key=lambda x: (x["clicks"], x["impressions"]), reverse=True)
    return summary


def discover_interesting_keywords(
    current_rows: Iterable[Any],
    previous_rows: Iterable[Any],
    *,
    tracked_queries: set[str],
    min_impressions: int = 50,
    low_ctr_threshold: float = 0.01,
) -> dict[str, list[dict[str, Any]]]:
    """Automatically discover new, growing, page-2, low-CTR, and long-tail keywords from GSC."""
    cur_map = {k["query"]: k for k in summarize_keywords(current_rows)}
    prev_map = {k["query"]: k for k in summarize_keywords(previous_rows)}

    newly_discovered: list[dict[str, Any]] = []
    growing: list[dict[str, Any]] = []
    improving_rank: list[dict[str, Any]] = []
    high_imp_low_ctr: list[dict[str, Any]] = []
    page_two: list[dict[str, Any]] = []
    long_tail: list[dict[str, Any]] = []

    for query, cur in cur_map.items():
        prev = prev_map.get(query)
        impressions = cur["impressions"]
        pos = cur["average_position"]
        ctr = cur["ctr"]

        if prev is None and impressions >= min_impressions:
            newly_discovered.append(cur)
        elif prev is not None and prev["impressions"] > 0:
            growth_pct = ((impressions - prev["impressions"]) / prev["impressions"]) * 100.0
            if growth_pct >= 25.0 and impressions >= min_impressions:
                growing.append({**cur, "impression_growth_pct": round(growth_pct, 1)})
            pos_gain = prev["average_position"] - pos
            if pos_gain >= 2.0 and impressions >= min_impressions:
                improving_rank.append({**cur, "position_gain": round(pos_gain, 2)})

        if 1.0 <= pos <= 10.0 and ctr < low_ctr_threshold and impressions >= min_impressions:
            high_imp_low_ctr.append(cur)
        if 11.0 <= pos <= 20.0 and impressions >= min_impressions:
            page_two.append(cur)
        if cur["is_long_tail"] and query not in tracked_queries and impressions >= min_impressions:
            long_tail.append(cur)

    return {
        "newly_discovered": sorted(newly_discovered, key=lambda x: x["impressions"], reverse=True)[:15],
        "growing": sorted(growing, key=lambda x: x["impression_growth_pct"], reverse=True)[:15],
        "improving_rank": sorted(improving_rank, key=lambda x: x["position_gain"], reverse=True)[:15],
        "high_imp_low_ctr": sorted(high_imp_low_ctr, key=lambda x: x["impressions"], reverse=True)[:15],
        "page_two": sorted(page_two, key=lambda x: x["impressions"], reverse=True)[:15],
        "long_tail": sorted(long_tail, key=lambda x: x["impressions"], reverse=True)[:15],
    }

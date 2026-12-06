"""Evidence-based Keyword Cannibalization Detection."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.constants import CannibalizationLevel
from engine.performance_analyzer import calculate_ctr, calculate_weighted_position


def detect_cannibalization(
    keyword_url_rows: Iterable[Any],
    *,
    previous_keyword_url_rows: Iterable[Any] | None = None,
    min_total_impressions: int = 200,
    min_secondary_share: float = 0.20,
) -> list[dict[str, Any]]:
    """Detect keywords where multiple URLs compete significantly in GSC data.

    Multiple URLs for one keyword are NOT automatically cannibalization; evidence
    (impression split, dominance flip, and position proximity) determines severity.
    """
    by_kw_url: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for row in keyword_url_rows:
        q = getattr(row, "query", "")
        u = getattr(row, "page_url", "")
        if q and u:
            by_kw_url[q][u].append(row)

    prev_dominant: dict[str, str] = {}
    if previous_keyword_url_rows:
        prev_grouped: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for row in previous_keyword_url_rows:
            q = getattr(row, "query", "")
            u = getattr(row, "page_url", "")
            if q and u:
                prev_grouped[q][u] += int(getattr(row, "impressions", 0))
        for q, u_map in prev_grouped.items():
            if u_map:
                prev_dominant[q] = max(u_map.items(), key=lambda kv: kv[1])[0]

    findings: list[dict[str, Any]] = []
    for query, url_map in by_kw_url.items():
        if len(url_map) < 2:
            continue

        url_stats: list[dict[str, Any]] = []
        total_impressions = 0
        for url, items in url_map.items():
            clicks = sum(int(getattr(i, "clicks", 0)) for i in items)
            impressions = sum(int(getattr(i, "impressions", 0)) for i in items)
            total_impressions += impressions
            url_stats.append(
                {
                    "url": url,
                    "clicks": clicks,
                    "impressions": impressions,
                    "ctr": round(calculate_ctr(clicks, impressions), 6),
                    "average_position": round(calculate_weighted_position(items), 2),
                }
            )

        if total_impressions < min_total_impressions:
            continue

        for s in url_stats:
            s["impression_share"] = round(s["impressions"] / total_impressions, 4)
        url_stats.sort(key=lambda x: (x["impressions"], x["clicks"]), reverse=True)

        primary = url_stats[0]
        secondary = url_stats[1]
        if secondary["impression_share"] < min_secondary_share:
            continue

        dominant_flipped = (
            query in prev_dominant and prev_dominant[query] != primary["url"]
        )
        pos_gap = abs(primary["average_position"] - secondary["average_position"])

        if dominant_flipped or (secondary["impression_share"] >= 0.35 and pos_gap <= 5.0):
            level = CannibalizationLevel.HIGH_PRIORITY.value
            confidence = "high" if dominant_flipped else "medium"
        elif secondary["impression_share"] >= 0.25:
            level = CannibalizationLevel.POTENTIAL_ISSUE.value
            confidence = "medium"
        else:
            level = CannibalizationLevel.INFORMATIONAL.value
            confidence = "low"

        findings.append(
            {
                "keyword": query,
                "level": level,
                "confidence": confidence,
                "url_count": len(url_stats),
                "total_impressions": total_impressions,
                "dominant_flipped": dominant_flipped,
                "previous_dominant_url": prev_dominant.get(query),
                "urls": url_stats[:5],
                "note": (
                    "พบหลาย URL ได้รับ Impressions จาก Keyword เดียวกัน "
                    "ควรตรวจสอบ Search Intent, Canonical และ Internal Linking ก่อนตัดสินใจปรับปรุง"
                ),
            }
        )

    severity_rank = {
        CannibalizationLevel.HIGH_PRIORITY.value: 0,
        CannibalizationLevel.POTENTIAL_ISSUE.value: 1,
        CannibalizationLevel.INFORMATIONAL.value: 2,
    }
    findings.sort(key=lambda x: (severity_rank.get(x["level"], 9), -x["total_impressions"]))
    return findings

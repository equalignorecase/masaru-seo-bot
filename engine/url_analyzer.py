"""Wrong Landing Page Detection (core feature)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

from engine.performance_analyzer import calculate_ctr, calculate_weighted_position


def _normalize_path_or_url(url: str) -> str:
    raw = url.strip()
    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        path = (parsed.path or "/").rstrip("/") or "/"
        return path.lower()
    return (raw.rstrip("/") or "/").lower()


def analyze_wrong_landing_page(
    *,
    keyword: str,
    target_url: str | None,
    keyword_url_rows: Iterable[Any],
    min_impressions: int = 200,
    non_target_share_threshold: float = 0.50,
) -> dict[str, Any]:
    """Compare expected Target URL vs observed GSC URLs for a keyword.

    If target_url is not configured, returns status='target_url_not_configured'
    rather than declaring the page wrong.
    """
    if not target_url or not target_url.strip():
        return {
            "keyword": keyword,
            "status": "target_url_not_configured",
            "is_wrong_url": False,
            "expected_url": None,
            "dominant_url": None,
            "urls": [],
            "message": "Target URL Not Configured — กรุณาตั้งค่า Target URL ด้วยคำสั่ง /keyword target ก่อนตรวจสอบ",
        }

    grouped: dict[str, list[Any]] = defaultdict(list)
    for row in keyword_url_rows:
        page_url = getattr(row, "page_url", "")
        if page_url:
            grouped[page_url].append(row)

    if not grouped:
        return {
            "keyword": keyword,
            "status": "insufficient_data",
            "is_wrong_url": False,
            "expected_url": target_url,
            "dominant_url": None,
            "urls": [],
            "message": "ยังไม่มีข้อมูลระดับ Keyword+URL จาก Google Search Console",
        }

    url_stats: list[dict[str, Any]] = []
    total_impressions = 0
    for url, items in grouped.items():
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

    for stat in url_stats:
        stat["impression_share"] = (
            round(stat["impressions"] / total_impressions, 4) if total_impressions > 0 else 0.0
        )

    url_stats.sort(key=lambda x: (x["impressions"], x["clicks"]), reverse=True)
    dominant = url_stats[0]
    expected_norm = _normalize_path_or_url(target_url)

    target_stat = next(
        (s for s in url_stats if _normalize_path_or_url(s["url"]) == expected_norm),
        None,
    )
    dominant_is_target = _normalize_path_or_url(dominant["url"]) == expected_norm

    is_wrong = (
        not dominant_is_target
        and total_impressions >= min_impressions
        and dominant["impression_share"] >= non_target_share_threshold
    )

    return {
        "keyword": keyword,
        "status": "wrong_landing_page" if is_wrong else "aligned",
        "is_wrong_url": is_wrong,
        "expected_url": target_url,
        "dominant_url": dominant["url"],
        "dominant_impression_share": dominant["impression_share"],
        "target_impression_share": target_stat["impression_share"] if target_stat else 0.0,
        "total_impressions": total_impressions,
        "urls": url_stats[:10],
        "recommended_safe_actions": [
            "ปรับ SEO Title และ Meta Description ของ Target URL ให้ตรงกับ Search Intent",
            "เพิ่มเนื้อหาและรายละเอียดสินค้าในหน้า Collection/Product เป้าหมาย",
            "เพิ่ม Internal Link จากหน้าอื่น (รวมถึงหน้าที่ติดอันดับแทน) มายัง Target URL ด้วย Anchor Text ที่เหมาะสม",
            "ตรวจสอบ Canonical URL ของทั้งสองหน้า (ห้ามลบหน้า Redirect หรือ Noindex โดยอัตโนมัติโดยไม่ตรวจสอบ Traffic อื่นก่อน)",
        ]
        if is_wrong
        else [],
    }

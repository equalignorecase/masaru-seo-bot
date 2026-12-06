"""Public-page Competitor On-page Analyzer separating Observations from AI Inference."""

from __future__ import annotations

import logging
from typing import Any

from database.repositories.seo_repo import SEORepository
from services.crawler import CrawlerService
from services.gemini import GeminiService, GeminiUnavailableError
from utils.datetime import utc_now
from utils.validators import extract_domain

logger = logging.getLogger("masaru.engine.competitor")


def build_onpage_comparison_observations(
    *,
    masaru_snap: dict[str, Any] | None,
    competitor_snap: dict[str, Any],
    keyword: str | None = None,
) -> dict[str, Any]:
    """Build strictly factual on-page observations (no fabricated rank/traffic/backlinks)."""
    comp_headings = competitor_snap.get("headings") or {}
    comp_h2 = comp_headings.get("h2") or []
    masaru_headings = (masaru_snap or {}).get("headings") or {}
    masaru_h2 = masaru_headings.get("h2") or []

    comp_h2_lower = {h.lower() for h in comp_h2}
    masaru_h2_lower = {h.lower() for h in masaru_h2}
    missing_topics = [h for h in comp_h2 if h.lower() not in masaru_h2_lower][:10]

    observations: dict[str, Any] = {
        "observed_at": utc_now().isoformat(),
        "keyword": keyword,
        "competitor": {
            "source_url": competitor_snap.get("final_url") or competitor_snap.get("url"),
            "http_status": competitor_snap.get("http_status"),
            "title": competitor_snap.get("title", ""),
            "title_length": len(competitor_snap.get("title", "") or ""),
            "meta_description": competitor_snap.get("meta_description", ""),
            "h1": competitor_snap.get("h1", []),
            "h2_count": len(comp_h2),
            "h2_sample": comp_h2[:8],
            "word_count": competitor_snap.get("word_count", 0),
            "internal_links_count": competitor_snap.get("internal_links_count", 0),
            "structured_data_types": competitor_snap.get("structured_data_types", []),
        },
        "masaru": None,
        "factual_gaps": {
            "competitor_h2_topics_not_in_masaru": missing_topics,
            "word_count_diff": None,
            "structured_data_missing_on_masaru": [],
        },
        "limitations": [
            "วิเคราะห์จาก Public HTML ที่ดึงมาได้เท่านั้น ไม่มีการประเมินอันดับ Google, Organic Traffic หรือ Backlinks ของคู่แข่ง"
        ],
    }

    if masaru_snap:
        m_types = set(masaru_snap.get("structured_data_types") or [])
        c_types = set(competitor_snap.get("structured_data_types") or [])
        observations["masaru"] = {
            "source_url": masaru_snap.get("final_url") or masaru_snap.get("url"),
            "http_status": masaru_snap.get("http_status"),
            "title": masaru_snap.get("title", ""),
            "title_length": len(masaru_snap.get("title", "") or ""),
            "meta_description": masaru_snap.get("meta_description", ""),
            "h1": masaru_snap.get("h1", []),
            "h2_count": len(masaru_h2),
            "word_count": masaru_snap.get("word_count", 0),
            "internal_links_count": masaru_snap.get("internal_links_count", 0),
            "structured_data_types": list(m_types),
        }
        observations["factual_gaps"]["word_count_diff"] = (
            competitor_snap.get("word_count", 0) - masaru_snap.get("word_count", 0)
        )
        observations["factual_gaps"]["structured_data_missing_on_masaru"] = sorted(
            c_types - m_types
        )
        observations["factual_gaps"]["common_h2_count"] = len(comp_h2_lower & masaru_h2_lower)

    return observations


class CompetitorAnalyzer:
    """Crawls public competitor pages safely and produces separated Observations + AI Inference."""

    def __init__(self, crawler: CrawlerService, gemini: GeminiService) -> None:
        self.crawler = crawler
        self.gemini = gemini

    async def compare_pages(
        self,
        repo: SEORepository,
        website_id: int,
        competitor_id: int,
        *,
        competitor_url: str,
        masaru_url: str | None = None,
        keyword: str | None = None,
    ) -> dict[str, Any]:
        comp_domain = extract_domain(competitor_url)
        comp_snap = await self.crawler.crawl_page(
            competitor_url, allowed_domains=[comp_domain], check_robots=True
        )
        await repo.save_competitor_snapshot(competitor_id, competitor_url, comp_snap)

        masaru_snap: dict[str, Any] | None = None
        if masaru_url:
            m_domain = extract_domain(masaru_url)
            masaru_snap = await self.crawler.crawl_page(
                masaru_url, allowed_domains=[m_domain], check_robots=True
            )

        observations = build_onpage_comparison_observations(
            masaru_snap=masaru_snap,
            competitor_snap=comp_snap,
            keyword=keyword,
        )

        ai_inference: dict[str, Any] | None = None
        source = "rule_based"
        try:
            ai_out = await self.gemini.analyze_competitor(
                repo,
                {
                    "competitor_domain": comp_domain,
                    "keyword": keyword or "",
                    "observations": observations,
                    "competitor_content_summary": comp_snap.get("content_summary", ""),
                    "masaru_content_summary": (masaru_snap or {}).get("content_summary", ""),
                },
            )
            ai_inference = ai_out.model_dump()
            source = "gemini"
        except GeminiUnavailableError as exc:
            logger.info("Competitor AI fallback used: %s", exc)
            ai_inference = {
                "competitor_domain": comp_domain,
                "masaru_url": masaru_url or "",
                "competitor_url": competitor_url,
                "competitor_strengths": [
                    f"จำนวนคำบนหน้า {comp_snap.get('word_count', 0)} คำ และมีหัวข้อ H2 จำนวน {observations['competitor']['h2_count']} หัวข้อ"
                ],
                "masaru_weaknesses": (
                    ["โครงสร้างหัวข้อ H2 บางส่วนยังไม่มีบนหน้าของ MASARU"]
                    if observations["factual_gaps"]["competitor_h2_topics_not_in_masaru"]
                    else []
                ),
                "content_topics_to_consider": observations["factual_gaps"][
                    "competitor_h2_topics_not_in_masaru"
                ][:5],
                "onpage_seo_opportunities": [
                    "เปรียบเทียบ Title, Meta Description และ Structured Data ให้ครบถ้วนกว่า"
                ],
                "confidence": "low",
                "limitations": [
                    "สร้างจาก Rule-based Fallback เนื่องจาก Gemini AI ไม่พร้อมใช้งาน",
                    *observations["limitations"],
                ],
            }

        await repo.save_competitor_analysis(
            website_id,
            competitor_id,
            masaru_url=masaru_url,
            competitor_url=competitor_url,
            keyword=keyword,
            observations=observations,
            ai_inference=ai_inference,
            source=source,
        )
        return {
            "observations": observations,
            "ai_inference": ai_inference,
            "source": source,
        }

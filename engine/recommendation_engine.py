"""Recommendation Engine combining Gemini AI, DB caching, and deterministic Rule-based fallback."""

from __future__ import annotations

import json
import logging
from typing import Any

from app.constants import IssueType
from database.repositories.seo_repo import SEORepository
from engine.keyword_analyzer import classify_intent_heuristic
from schemas.analysis import (
    AIAnalysisOutput,
    ContentGapAIOutput,
    ContentGapArticleIdea,
    MetadataSuggestionOutput,
    MetadataVariant,
    PageImprovementIdea,
)
from schemas.recommendations import RecommendationBundle
from services.gemini import GeminiService, GeminiUnavailableError, compute_input_hash
from utils.validators import classify_shopify_page_type

logger = logging.getLogger("masaru.engine.recommendation")


def build_rule_based_analysis(payload: dict[str, Any]) -> AIAnalysisOutput:
    """Deterministic fallback recommendation when Gemini is unavailable or over budget."""
    issue_type = str(payload.get("issue_type", "general"))
    severity = str(payload.get("severity", "warning"))
    keyword = str(payload.get("keyword", ""))
    url = str(payload.get("affected_url", ""))
    current_title = str(payload.get("current_title", ""))
    current_desc = str(payload.get("current_description", ""))
    intent = classify_intent_heuristic(keyword) if keyword else "unknown"

    recs: list[str] = []
    causes: list[str] = []
    content_sugg: list[str] = []
    link_sugg: list[str] = []

    if issue_type == IssueType.LOW_CTR.value:
        causes = [
            "Title หรือ Meta Description อาจยังไม่ตรงกับ Search Intent ของผู้ค้นหา",
            "Snippet บนหน้าผลค้นหาอาจขาดจุดเด่นสำคัญของสินค้าหรือหมวดหมู่",
        ]
        recs = [
            "ปรับ SEO Title ให้มีคีย์เวิร์ดหลักอย่างเป็นธรรมชาติและระบุประเภทสินค้าชัดเจน",
            "ปรับ Meta Description ให้อธิบายจุดเด่นและการใช้งานจริงของสินค้าโดยไม่ Clickbait",
        ]
    elif issue_type == IssueType.WRONG_LANDING_PAGE.value:
        causes = [
            "หน้าอื่นมีเนื้อหาหรือสัญญาณ On-page ที่สอดคล้องกับคีย์เวิร์ดมากกว่า Target URL",
            "Internal Linking อาจยังไม่เน้นส่งไปยัง Target URL อย่างชัดเจน",
        ]
        recs = [
            "ปรับ SEO Title, H1 และเนื้อหาของ Target URL ให้สอดคล้องกับ Search Intent",
            "เพิ่ม Internal Link จากหน้าที่ติดอันดับแทนมายัง Target URL ด้วย Anchor Text ที่เหมาะสม",
            "ตรวจสอบ Canonical URL (ห้ามลบหน้า Redirect หรือ Noindex โดยไม่ตรวจสอบ Traffic อื่น)",
        ]
        link_sugg = ["เพิ่มลิงก์ภายในจากหน้าบทความ/หน้าอื่นไปยังหน้า Collection หรือ Product เป้าหมาย"]
    elif issue_type == IssueType.RANKING_DROP.value:
        causes = [
            "การแข่งขันบน SERP เปลี่ยนแปลง หรือความสดใหม่/ความครบถ้วนของเนื้อหาลดลง",
            "อาจมีปัญหา Technical SEO หรือ Canonical เปลี่ยนแปลง",
        ]
        recs = [
            "ตรวจสอบ Index Status และ Technical SEO ของหน้านี้",
            "อัปเดตเนื้อหาและโครงสร้างหัวข้อ (H1-H2) ให้ตอบโจทย์ผู้ซื้อได้ครบถ้วนขึ้น",
        ]
    elif issue_type == IssueType.KEYWORD_OPPORTUNITY.value:
        causes = ["หน้าเว็บไซต์ติดอันดับหน้า 2 แล้วแต่ยังขาดสัญญาณความเกี่ยวข้องหรือ Internal Link"]
        recs = [
            "เพิ่มรายละเอียดการใช้งาน สเปกสินค้า และ FAQ ในหน้าสินค้า/หมวดหมู่",
            "เพิ่ม Internal Links จากหน้าหมวดหมู่หลักหรือบทความที่เกี่ยวข้อง",
        ]
        content_sugg = ["เพิ่มหัวข้อย่อย H2 ตอบคำถามที่ผู้ซื้อเครื่องมือช่างพบบ่อย"]
    else:
        causes = ["พบสัญญาณความผิดปกติจากข้อมูล Google Search Console หรือ Technical Audit"]
        recs = ["ตรวจสอบข้อมูลหน้าเว็บจริงและปรับปรุง On-page SEO บน Shopify Admin ด้วยตนเอง"]

    suggested_title = (
        f"{keyword} | MASARU Powertools" if keyword and not current_title else current_title
    )

    return AIAnalysisOutput(
        issue_type=issue_type,
        severity=severity,
        affected_url=url,
        keyword=keyword,
        summary=f"[Rule-based Fallback] ตรวจพบปัญหา {issue_type} สำหรับ '{keyword or url}'",
        evidence=[f"{k}: {v}" for k, v in (payload.get("evidence") or {}).items()][:6],
        possible_causes=causes,
        search_intent=intent,
        recommendations=recs,
        current_title=current_title,
        suggested_title=suggested_title,
        current_description=current_desc,
        suggested_description=current_desc,
        content_suggestions=content_sugg,
        internal_link_suggestions=link_sugg,
        expected_impact="อาจช่วยเพิ่มความเกี่ยวข้องกับ Search Intent และ CTR (ไม่รับประกันอันดับ)",
        confidence="medium",
        limitations=[
            "สร้างจาก Rule-based Fallback เนื่องจาก Gemini AI ไม่พร้อมใช้งานหรือเกิน Daily Budget",
            "ข้อมูลอ้างอิงเฉพาะข้อมูลที่มีในฐานข้อมูลและหน้าเว็บสาธารณะเท่านั้น",
        ],
    )


def build_rule_based_metadata(
    *,
    url: str,
    keyword: str,
    current_title: str = "",
    current_description: str = "",
) -> MetadataSuggestionOutput:
    """Deterministic metadata suggestion fallback when Gemini is unavailable."""
    page_type = classify_shopify_page_type(url)
    intent = classify_intent_heuristic(keyword) if keyword else "commercial"
    kw = keyword.strip() or "เครื่องมือช่าง"

    v1_title = f"{kw} MASARU | เครื่องมือช่างคุณภาพสำหรับงานช่าง"
    v1_desc = (
        f"เลือกดู {kw} จาก MASARU Powertools พร้อมรายละเอียดสินค้าและข้อมูลการใช้งานจริง "
        "เหมาะสำหรับงานช่างและผู้ใช้งานทั่วไป"
    )
    return MetadataSuggestionOutput(
        affected_url=url,
        keyword=kw,
        page_type=page_type,
        search_intent=intent,
        current_title=current_title,
        current_description=current_description,
        variants=[
            MetadataVariant(
                title=v1_title,
                description=v1_desc,
                rationale="โครงสร้างมาตรฐานที่วางคีย์เวิร์ดหลักไว้ด้านหน้าและระบุแบรนด์ชัดเจน (Rule-based Fallback)",
                title_length=len(v1_title),
                description_length=len(v1_desc),
            )
        ],
        additional_recommendations=[
            "ตรวจสอบ H1 บนหน้าเว็บให้สอดคล้องกับ SEO Title",
            "เพิ่มรายละเอียดการใช้งานจริงของสินค้าโดยไม่แต่งโปรโมชั่นหรือสเปกที่ไม่มีจริง",
        ],
        confidence="low",
        limitations=["สร้างจาก Rule-based Fallback เนื่องจาก Gemini AI ไม่พร้อมใช้งาน"],
    )


class RecommendationEngine:
    """Orchestrates cached AI analysis with automatic fallback to deterministic rules."""

    def __init__(self, gemini_service: GeminiService) -> None:
        self.gemini = gemini_service

    async def analyze_issue(
        self,
        repo: SEORepository,
        website_id: int,
        payload: dict[str, Any],
        *,
        issue_id: int | None = None,
        use_cache: bool = True,
    ) -> RecommendationBundle:
        input_hash = compute_input_hash("seo_analysis", payload)
        if use_cache:
            cached = await repo.get_cached_ai_analysis(input_hash)
            if cached is not None:
                return RecommendationBundle(
                    source="rule_based" if cached.is_fallback else "gemini",
                    analysis=json.loads(cached.response_json),
                    is_fallback=cached.is_fallback,
                )

        try:
            ai_out = await self.gemini.analyze_seo_issue(repo, payload)
            data = ai_out.model_dump()
            ai_rec = await repo.save_ai_analysis(
                website_id,
                model_name=self.gemini.settings.gemini_model,
                input_hash=input_hash,
                analysis_type="seo_analysis",
                response_dict=data,
                issue_id=issue_id,
                is_fallback=False,
            )
            await repo.save_recommendation(
                website_id,
                recommendations_dict=data,
                source="gemini",
                keyword=ai_out.keyword,
                affected_url=ai_out.affected_url,
                current_title=ai_out.current_title,
                suggested_title=ai_out.suggested_title,
                current_description=ai_out.current_description,
                suggested_description=ai_out.suggested_description,
                issue_id=issue_id,
                ai_analysis_id=ai_rec.id,
                confidence=ai_out.confidence,
            )
            return RecommendationBundle(source="gemini", analysis=data, is_fallback=False)
        except GeminiUnavailableError as exc:
            logger.info("Gemini unavailable, using rule-based fallback: %s", exc)
            fallback = build_rule_based_analysis(payload)
            data = fallback.model_dump()
            ai_rec = await repo.save_ai_analysis(
                website_id,
                model_name="rule_based_fallback",
                input_hash=input_hash,
                analysis_type="seo_analysis",
                response_dict=data,
                issue_id=issue_id,
                is_fallback=True,
            )
            await repo.save_recommendation(
                website_id,
                recommendations_dict=data,
                source="rule_based",
                keyword=fallback.keyword,
                affected_url=fallback.affected_url,
                current_title=fallback.current_title,
                suggested_title=fallback.suggested_title,
                current_description=fallback.current_description,
                suggested_description=fallback.suggested_description,
                issue_id=issue_id,
                ai_analysis_id=ai_rec.id,
                confidence=fallback.confidence,
            )
            return RecommendationBundle(
                source="rule_based",
                analysis=data,
                is_fallback=True,
                fallback_reason=str(exc),
            )

    async def suggest_metadata(
        self,
        repo: SEORepository,
        website_id: int,
        payload: dict[str, Any],
    ) -> tuple[MetadataSuggestionOutput, str]:
        try:
            out = await self.gemini.suggest_metadata(repo, payload)
            first = out.variants[0]
            await repo.save_recommendation(
                website_id,
                recommendations_dict=out.model_dump(),
                source="gemini",
                keyword=out.keyword,
                affected_url=out.affected_url,
                current_title=out.current_title,
                suggested_title=first.title,
                current_description=out.current_description,
                suggested_description=first.description,
                confidence=out.confidence,
            )
            return out, "gemini"
        except GeminiUnavailableError:
            fb = build_rule_based_metadata(
                url=str(payload.get("affected_url", "")),
                keyword=str(payload.get("keyword", "")),
                current_title=str(payload.get("current_title", "")),
                current_description=str(payload.get("current_description", "")),
            )
            return fb, "rule_based"

    async def analyze_content_gap(
        self,
        repo: SEORepository,
        website_id: int,
        payload: dict[str, Any],
        *,
        use_cache: bool = True,
    ) -> tuple[ContentGapAIOutput, str]:
        input_hash = compute_input_hash("content_gap", payload)
        if use_cache:
            cached = await repo.get_cached_ai_analysis(input_hash)
            if cached is not None:
                return (
                    ContentGapAIOutput.model_validate_json(cached.response_json),
                    "rule_based" if cached.is_fallback else "gemini",
                )

        try:
            out = await self.gemini.analyze_content_gap(repo, payload)
            await repo.save_ai_analysis(
                website_id,
                model_name=self.gemini.settings.gemini_model,
                input_hash=input_hash,
                analysis_type="content_gap",
                response_dict=out.model_dump(),
                is_fallback=False,
            )
            return out, "gemini"
        except GeminiUnavailableError:
            opps = list(payload.get("opportunities") or [])
            top_kws = [str(o.get("query", "")) for o in opps[:5]]
            page_ideas = [
                PageImprovementIdea(
                    page_url=str(o.get("page_url") or "-"),
                    target_keyword=str(o.get("query", "")),
                    recommended_additions=[
                        "ปรับ SEO Title และ Meta Description ให้ชัดเจนตรงกับความต้องการผู้ซื้อ",
                        "เพิ่มตารางเปรียบเทียบสเปก/จุดเด่น และคำถามที่พบบ่อย (FAQ) ในหน้าสินค้าหรือหมวดหมู่",
                    ],
                    expected_benefit="ช่วยให้หน้าเว็บน่าคลิกมากขึ้นและตรง Search Intent ยิ่งขึ้น",
                )
                for o in opps[:3]
            ]
            article_ideas = [
                ContentGapArticleIdea(
                    title=f"คู่มือเลือกซื้อ {top_kws[0]} ให้เหมาะกับงานช่าง" if top_kws else "คู่มือเลือกเครื่องมือช่างไร้สาย",
                    target_keywords=top_kws[:3],
                    search_intent="commercial",
                    suggested_h2_topics=[
                        "วิธีเลือกกำลังไฟและแรงบิดให้เหมาะกับงาน",
                        "เปรียบเทียบรุ่นยอดนิยมและการดูแลรักษา",
                    ],
                    why_important="กลุ่มคำค้นหานี้มีคนค้นหาสูงแต่ยังได้อัตราคลิกต่ำ",
                )
            ]
            fb = ContentGapAIOutput(
                executive_summary=(
                    f"พบโอกาสสำคัญ {len(opps)} คำค้นหา โดยเฉพาะกลุ่มที่ติดหน้าแรกแต่ CTR ต่ำ "
                    "ควรเร่งปรับ Title/คำอธิบาย และเพิ่มเนื้อหาช่วยตัดสินใจซื้อบนหน้าสินค้าและหมวดหมู่"
                ),
                priority_actions=[
                    f"เร่งปรับหน้าสำหรับคำค้นหา `{kw}` ที่มีจำนวนคนเห็นสูงแต่ยังคลิกน้อย"
                    for kw in top_kws[:3]
                ],
                page_improvements=page_ideas,
                new_article_ideas=article_ideas,
                confidence="low",
                limitations=["สร้างจาก Rule-based Fallback เนื่องจาก Gemini AI ไม่พร้อมใช้งานหรือเกินโควตา"],
            )
            return fb, "rule_based"

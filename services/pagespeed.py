"""Google PageSpeed Insights API client separating Lab Data (Lighthouse) and Field Data (CrUX)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import Settings
from database.repositories.seo_repo import SEORepository
from utils.rate_limiter import AsyncRateLimiter, retry_with_backoff
from utils.security import validate_url_safe

logger = logging.getLogger("masaru.services.pagespeed")

PSI_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

AUDIT_RECOMMENDATION_MAP: dict[str, str] = {
    "uses-optimized-images": "ปรับปรุงขนาดและบีบอัดรูปภาพ (WebP/AVIF)",
    "modern-image-formats": "ใช้ฟอร์แมตรูปภาพสมัยใหม่ (WebP/AVIF)",
    "render-blocking-resources": "ลด Render-blocking CSS/JS Resources",
    "unused-javascript": "ลด Unused JavaScript จากแอปหรือธีม Shopify ที่ไม่จำเป็น",
    "unused-css-rules": "ลด Unused CSS",
    "uses-long-cache-ttl": "ปรับ Cache Policy สำหรับ Static Assets",
    "largest-contentful-paint-element": "ปรับปรุง Largest Contentful Paint (LCP) เช่น Preload Hero Image",
    "layout-shift-elements": "ลด Layout Shift (CLS) โดยกำหนด width/height ให้รูปภาพและแบนเนอร์",
}


class PageSpeedService:
    """Async client for Google PageSpeed Insights v5 API."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self.settings = settings
        self._http_client = http_client
        self._resolve_dns = resolve_dns
        self._rate_limiter = AsyncRateLimiter(min_interval_seconds=1.5)

    @staticmethod
    def parse_response(url: str, strategy: str, data: dict[str, Any]) -> dict[str, Any]:
        """Parse Lighthouse Lab Data and CrUX Field Data separately (never alias TBT as INP)."""
        lr = data.get("lighthouseResult", {})
        cats = lr.get("categories", {})
        audits = lr.get("audits", {})

        def _score(cat_key: str) -> float | None:
            raw = cats.get(cat_key, {}).get("score")
            return round(float(raw) * 100.0, 1) if raw is not None else None

        def _audit_num(audit_key: str) -> float | None:
            raw = audits.get(audit_key, {}).get("numericValue")
            return round(float(raw), 2) if raw is not None else None

        # Field Data (CrUX) — strictly separate from Lab Data
        loading_exp = data.get("loadingExperience", {}) or {}
        metrics = loading_exp.get("metrics", {}) or {}

        def _field_p75(metric_key: str, *, scale: float = 1.0) -> float | None:
            val = metrics.get(metric_key, {}).get("percentile")
            return round(float(val) * scale, 3) if val is not None else None

        recommendations: list[str] = []
        for audit_id, thai_advice in AUDIT_RECOMMENDATION_MAP.items():
            audit = audits.get(audit_id)
            if audit and audit.get("score") is not None and float(audit["score"]) < 0.9:
                recommendations.append(thai_advice)

        return {
            "url": url,
            "strategy": strategy,
            "performance_score": _score("performance"),
            "accessibility_score": _score("accessibility"),
            "best_practices_score": _score("best-practices"),
            "seo_score": _score("seo"),
            # Lab Data
            "lab_lcp_ms": _audit_num("largest-contentful-paint"),
            "lab_cls": _audit_num("cumulative-layout-shift"),
            "lab_fcp_ms": _audit_num("first-contentful-paint"),
            "lab_tbt_ms": _audit_num("total-blocking-time"),
            "lab_speed_index_ms": _audit_num("speed-index"),
            # Field Data (None => display N/A; never substituted with Lab TBT)
            "field_lcp_ms": _field_p75("LARGEST_CONTENTFUL_PAINT_MS"),
            "field_cls": _field_p75("CUMULATIVE_LAYOUT_SHIFT_SCORE", scale=0.01),
            "field_inp_ms": _field_p75("INTERACTION_TO_NEXT_PAINT"),
            "field_fcp_ms": _field_p75("FIRST_CONTENTFUL_PAINT_MS"),
            "recommendations": recommendations,
        }

    async def test_url(
        self,
        repo: SEORepository,
        website_id: int,
        url: str,
        *,
        strategy: str = "mobile",
    ) -> dict[str, Any]:
        """Run PageSpeed Insights test for mobile or desktop and persist results."""
        if not self.settings.pagespeed_enabled:
            raise RuntimeError("PAGESPEED_ENABLED is false.")
        if strategy not in ("mobile", "desktop"):
            raise ValueError("strategy must be 'mobile' or 'desktop'")

        await validate_url_safe(
            url, block_shopify_sensitive_paths=True, resolve_dns=self._resolve_dns
        )

        params: list[tuple[str, str]] = [
            ("url", url),
            ("strategy", strategy),
            ("category", "performance"),
            ("category", "accessibility"),
            ("category", "best-practices"),
            ("category", "seo"),
        ]
        if self.settings.pagespeed_api_key:
            params.append(("key", self.settings.pagespeed_api_key))

        close_client = False
        client = self._http_client
        if client is None:
            client = httpx.AsyncClient(timeout=60.0)
            close_client = True

        try:
            await self._rate_limiter.acquire()

            async def _do_get() -> httpx.Response:
                r = await client.get(PSI_ENDPOINT, params=params)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError("Retryable PSI error", request=r.request, response=r)
                return r

            resp = await retry_with_backoff(
                _do_get, max_attempts=3, base_delay=2.0, retryable_exceptions=(httpx.HTTPError,)
            )
            resp.raise_for_status()
            await repo.record_api_usage("pagespeed", f"runPagespeed:{strategy}", status_code=resp.status_code)
            parsed = self.parse_response(url, strategy, resp.json())
            await repo.save_performance_audit(website_id, parsed)
            return parsed
        except Exception as exc:
            await repo.record_api_usage("pagespeed", f"runPagespeed:{strategy}", error_message=str(exc))
            raise
        finally:
            if close_client:
                await client.aclose()

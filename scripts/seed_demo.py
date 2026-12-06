"""Seed clearly-labeled [DEMO DATA] for UI preview when DEMO_MODE=true in development ONLY."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from app.config import Settings
from database.repositories.seo_repo import SEORepository
from database.session import DatabaseManager
from utils.datetime import local_today, utc_now


async def seed_demo_data(settings: Settings) -> None:
    if settings.app_env == "production" or not settings.demo_mode:
        raise RuntimeError(
            "seed_demo.py can ONLY run when APP_ENV!=production and DEMO_MODE=true."
        )

    db = DatabaseManager(settings.database_url)
    await db.create_all()
    today = local_today(settings.app_timezone)
    now = utc_now()

    async with db.session() as session:
        repo = SEORepository(session)
        website = await repo.get_or_create_website(
            name="[DEMO] MASARU Powertools",
            base_url=settings.website_url or "https://demo-masaru.example.invalid",
            gsc_property=settings.gsc_property or "https://demo-masaru.example.invalid/",
        )

        # 14 days of clearly flagged demo site & keyword metrics
        site_rows = []
        kw_rows = []
        kw_url_rows = []
        for offset in range(14):
            d = today - timedelta(days=offset + 2)
            clicks = 320 + (14 - offset) * 6
            impressions = 11500 + (14 - offset) * 120
            site_rows.append(
                {
                    "website_id": website.id,
                    "metric_date": d,
                    "query": "",
                    "page_url": "",
                    "country": "tha",
                    "device": "ALL",
                    "search_type": "web",
                    "aggregation_level": "site",
                    "clicks": clicks,
                    "impressions": impressions,
                    "ctr": round(clicks / impressions, 6),
                    "average_position": 8.2,
                    "freshness_status": "final",
                    "collected_at": now,
                    "is_demo": True,
                }
            )
            kw_rows.append(
                {
                    "website_id": website.id,
                    "metric_date": d,
                    "query": "สว่านไร้สาย",
                    "page_url": "",
                    "country": "tha",
                    "device": "ALL",
                    "search_type": "web",
                    "aggregation_level": "keyword",
                    "clicks": 25,
                    "impressions": 3200,
                    "ctr": round(25 / 3200, 6),
                    "average_position": 4.9,
                    "freshness_status": "final",
                    "collected_at": now,
                    "is_demo": True,
                }
            )
            kw_url_rows.append(
                {
                    "website_id": website.id,
                    "metric_date": d,
                    "query": "สว่านไร้สาย",
                    "page_url": f"{website.base_url}/blogs/news/cordless-drill-guide",
                    "country": "tha",
                    "device": "ALL",
                    "search_type": "web",
                    "aggregation_level": "keyword_url",
                    "clicks": 20,
                    "impressions": 2600,
                    "ctr": round(20 / 2600, 6),
                    "average_position": 4.8,
                    "freshness_status": "final",
                    "collected_at": now,
                    "is_demo": True,
                }
            )

        await repo.upsert_daily_metrics(site_rows + kw_rows + kw_url_rows)
        await repo.add_or_update_keyword(
            website.id,
            "สว่านไร้สาย",
            priority="high",
            target_url=f"{website.base_url}/collections/cordless-drill",
            is_demo=True,
        )
        await repo.create_task(
            website.id,
            issue_type="low_ctr",
            severity="high",
            keyword="สว่านไร้สาย",
            affected_url=f"{website.base_url}/collections/cordless-drill",
            ai_recommendation="[DEMO DATA] อันดับเฉลี่ยอยู่ในช่วงหน้าแรก แต่ CTR ต่ำกว่า Threshold",
            suggested_title="สว่านไร้สาย MASARU สำหรับงานช่าง | เลือกซื้อออนไลน์",
            suggested_description="[DEMO DATA] ตัวอย่าง Meta Description สำหรับทดสอบ Discord UI เท่านั้น",
            is_demo=True,
        )

    await db.close()
    print("[DEMO DATA] Demo records seeded successfully.")


if __name__ == "__main__":
    asyncio.run(seed_demo_data(Settings()))

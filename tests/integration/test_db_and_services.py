"""Integration & failure-scenario tests for DB, Alembic, GSC, Gemini, PageSpeed, Crawler, Scheduler."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import respx

from app.config import Settings
from app.constants import TaskStatus
from database.repositories.seo_repo import SEORepository
from database.session import DatabaseManager
from engine.recommendation_engine import RecommendationEngine
from jobs.scheduler import BotSchedulerManager
from services.crawler import CrawlerService
from services.gemini import GeminiService
from services.pagespeed import PageSpeedService
from services.search_console import SearchConsoleService
from services.sitemap import SitemapService
from utils.datetime import utc_now
from utils.security import SSRFError


def test_alembic_migration_upgrade_head(tmp_path: Path) -> None:
    db_file = tmp_path / "migrated.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert db_file.is_file()


async def test_db_upsert_dedup_notifications_and_task_transitions(db_manager: DatabaseManager) -> None:
    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_or_create_website(
            name="MASARU", base_url="https://masaru.example.com"
        )

        # Duplicate record upsert must update, not duplicate
        row = {
            "website_id": site.id,
            "metric_date": date(2026, 11, 10),
            "query": "สว่านไร้สาย",
            "page_url": "",
            "country": "tha",
            "device": "ALL",
            "search_type": "web",
            "aggregation_level": "keyword",
            "clicks": 10,
            "impressions": 500,
            "ctr": 0.02,
            "average_position": 5.0,
            "freshness_status": "final",
            "collected_at": utc_now(),
            "is_demo": False,
        }
        await repo.upsert_daily_metrics([row])
        await repo.upsert_daily_metrics([{**row, "clicks": 15}])
        fetched = await repo.get_daily_metrics(
            site.id,
            start_date=date(2026, 11, 10),
            end_date=date(2026, 11, 10),
            aggregation_level="keyword",
        )
        assert len(fetched) == 1
        assert fetched[0].clicks == 15

        # Dominant URL lookup for keyword
        await repo.upsert_daily_metrics(
            [
                {
                    **row,
                    "aggregation_level": "keyword_url",
                    "page_url": "https://masaru.example.com/collections/drill",
                    "impressions": 800,
                },
                {
                    **row,
                    "aggregation_level": "keyword_url",
                    "page_url": "https://masaru.example.com/blogs/news/a",
                    "impressions": 150,
                },
            ]
        )
        dom = await repo.get_dominant_url_for_keyword(site.id, "สว่านไร้สาย")
        assert dom == "https://masaru.example.com/collections/drill"

        # Notification deduplication
        assert await repo.should_send_notification("fp1", "hashA", cooldown_hours=24) is True
        await repo.log_notification(
            fingerprint="fp1",
            state_hash="hashA",
            notification_type="low_ctr",
            severity="high",
            channel_id=1,
            message_summary="Alert 1",
        )
        assert await repo.should_send_notification("fp1", "hashA", cooldown_hours=24) is False
        # State change bypasses cooldown
        assert await repo.should_send_notification("fp1", "hashB", cooldown_hours=24) is True

        # Task state transitions
        task = await repo.create_task(site.id, issue_type="low_ctr", severity="high", keyword="สว่าน")
        assert task.task_code == "SEO-001"
        await repo.transition_task_status(task, TaskStatus.IN_PROGRESS, actor_user_id=42)
        assert task.status == TaskStatus.IN_PROGRESS.value
        with pytest.raises(ValueError):
            await repo.transition_task_status(task, TaskStatus.COMPLETED)


async def test_mocked_gsc_sync(db_manager: DatabaseManager, test_settings: Settings) -> None:
    class FakeExecute:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def execute(self) -> dict[str, Any]:
            return self._payload

    class FakeSearchAnalytics:
        def query(self, siteUrl: str, body: dict[str, Any]) -> FakeExecute:
            dims = body["dimensions"]
            keys = ["2026-11-10"]
            if "device" in dims:
                keys.append("MOBILE")
            if "query" in dims:
                keys.append("สว่านไร้สาย")
            if "page" in dims:
                keys.append("https://masaru.example.com/collections/drill")
            return FakeExecute(
                {
                    "rows": [
                        {
                            "keys": keys,
                            "clicks": 25,
                            "impressions": 1000,
                            "ctr": 0.025,
                            "position": 4.2,
                        }
                    ]
                }
            )

    fake_client = SimpleNamespace(searchanalytics=lambda: FakeSearchAnalytics())
    gsc = SearchConsoleService(test_settings, client=fake_client)

    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_or_create_website(name="MASARU", base_url=test_settings.website_url)
        res = await gsc.sync_range(
            repo,
            site.id,
            start_date=date(2026, 11, 1),
            end_date=date(2026, 11, 10),
            include_preliminary=False,
        )
        assert res["status"] == "success"
        assert res["rows_upserted"] == 5

    # Test hourly_all 24h query + upsert + final_only date filtering
    class FakeHourlySA:
        def query(self, siteUrl: str, body: dict[str, Any]) -> FakeExecute:
            assert body["dimensions"] == ["hour"]
            assert body["dataState"] == "hourly_all"
            return FakeExecute(
                {
                    "rows": [
                        {
                            "keys": ["2026-12-06T06:00:00-08:00"],
                            "clicks": 12,
                            "impressions": 400,
                            "ctr": 0.03,
                            "position": 4.5,
                        },
                        {
                            "keys": ["2026-12-06T07:00:00-08:00"],
                            "clicks": 18,
                            "impressions": 600,
                            "ctr": 0.03,
                            "position": 4.2,
                        },
                    ]
                }
            )

    gsc_hourly = SearchConsoleService(
        test_settings, client=SimpleNamespace(searchanalytics=lambda: FakeHourlySA())
    )
    hourly = await gsc_hourly.query_hourly_24h(hours=24)
    assert len(hourly) == 2
    assert sum(r["clicks"] for r in hourly) == 30

    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_primary_website()
        assert site is not None
        now_ts = utc_now()
        await repo.upsert_hourly_metrics(
            [{**r, "website_id": site.id, "collected_at": now_ts} for r in hourly]
        )
        stored_h = await repo.get_latest_hourly_metrics(site.id, limit=24)
        assert len(stored_h) == 2

        # Insert a newer preliminary daily row; final_only=True must still return 2026-11-10
        await repo.upsert_daily_metrics(
            [
                {
                    "website_id": site.id,
                    "metric_date": date(2026, 11, 12),
                    "query": "",
                    "page_url": "",
                    "country": "tha",
                    "device": "ALL",
                    "search_type": "web",
                    "aggregation_level": "site",
                    "clicks": 5,
                    "impressions": 100,
                    "ctr": 0.05,
                    "average_position": 5.0,
                    "freshness_status": "preliminary",
                    "collected_at": now_ts,
                    "is_demo": False,
                }
            ]
        )
        assert await repo.get_latest_metric_date(site.id, "site", final_only=True) == date(2026, 11, 10)
        assert await repo.get_latest_metric_date(site.id, "site", final_only=False) == date(2026, 11, 12)


async def test_gemini_valid_invalid_and_budget_fallback(
    db_manager: DatabaseManager, test_settings: Settings
) -> None:
    valid_json = json.dumps(
        {
            "issue_type": "low_ctr",
            "severity": "high",
            "affected_url": "https://masaru.example.com/collections/drill",
            "keyword": "สว่านไร้สาย",
            "summary": "สรุปจาก Gemini",
            "evidence": ["CTR 0.5%"],
            "possible_causes": ["Title สั้นเกินไป"],
            "search_intent": "commercial",
            "recommendations": ["ปรับ Title"],
            "current_title": "สว่าน",
            "suggested_title": "สว่านไร้สาย MASARU สำหรับงานช่าง",
            "current_description": "",
            "suggested_description": "รายละเอียดสว่านไร้สาย",
            "content_suggestions": [],
            "internal_link_suggestions": [],
            "expected_impact": "อาจช่วยเพิ่ม CTR",
            "confidence": "high",
            "limitations": [],
        }
    )

    class FakeModels:
        def __init__(self, text_to_return: str) -> None:
            self.text_to_return = text_to_return

        def generate_content(self, **_kwargs: Any) -> SimpleNamespace:
            return SimpleNamespace(
                text=self.text_to_return,
                usage_metadata=SimpleNamespace(total_token_count=420),
            )

    # 1. Valid structured response
    gemini_ok = GeminiService(test_settings, client=SimpleNamespace(models=FakeModels(valid_json)))
    rec_engine = RecommendationEngine(gemini_ok)
    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_or_create_website(name="MASARU", base_url=test_settings.website_url)
        bundle = await rec_engine.analyze_issue(
            repo, site.id, {"issue_type": "low_ctr", "keyword": "สว่านไร้สาย", "affected_url": "https://masaru.example.com/collections/drill"}
        )
        assert bundle.source == "gemini"
        assert bundle.is_fallback is False
        usage = await repo.get_daily_api_usage_summary("gemini")
        assert usage["requests"] == 1
        assert usage["tokens_used"] == 420
        assert usage["errors"] == 0

    # 2. Invalid JSON triggers rule-based fallback cleanly
    gemini_bad = GeminiService(test_settings, client=SimpleNamespace(models=FakeModels("not-json")))
    rec_bad = RecommendationEngine(gemini_bad)
    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_primary_website()
        assert site is not None
        bundle_fb = await rec_bad.analyze_issue(
            repo,
            site.id,
            {"issue_type": "low_ctr", "keyword": "เครื่องเจียร", "affected_url": "https://masaru.example.com/c"},
            use_cache=False,
        )
        assert bundle_fb.source == "rule_based"
        assert bundle_fb.is_fallback is True


async def test_gemini_503_auto_fallback_to_lite(
    db_manager: DatabaseManager, test_settings: Settings
) -> None:
    valid_json = json.dumps(
        {
            "issue_type": "low_ctr",
            "severity": "high",
            "affected_url": "https://masaru.example.com/b",
            "keyword": "บล็อกไฟฟ้า",
            "summary": "สรุปจาก Gemini Lite",
            "evidence": ["CTR 0.4%"],
            "possible_causes": ["Title สั้น"],
            "search_intent": "commercial",
            "recommendations": ["ปรับ Title"],
            "current_title": "บล็อก",
            "suggested_title": "บล็อกไฟฟ้าไร้สาย MASARU",
            "current_description": "",
            "suggested_description": "รายละเอียดบล็อกไฟฟ้า",
            "content_suggestions": [],
            "internal_link_suggestions": [],
            "expected_impact": "อาจช่วยเพิ่ม CTR",
            "confidence": "high",
            "limitations": [],
        }
    )

    class Fake503ThenLite:
        def __init__(self) -> None:
            self.called_models: list[str] = []

        def generate_content(self, **kwargs: Any) -> SimpleNamespace:
            model = str(kwargs.get("model", ""))
            self.called_models.append(model)
            if model == "gemini-2.5-flash":
                raise RuntimeError("503 UNAVAILABLE: high demand")
            return SimpleNamespace(
                text=valid_json,
                usage_metadata=SimpleNamespace(total_token_count=310),
            )

    fake_503 = Fake503ThenLite()
    gemini_503 = GeminiService(
        test_settings,
        client=SimpleNamespace(models=fake_503),
        retry_delay_base=0.0,
    )
    rec_503 = RecommendationEngine(gemini_503)
    async with db_manager.session() as session:
        repo = SEORepository(session)
        site = await repo.get_or_create_website(name="MASARU", base_url=test_settings.website_url)
        bundle_lite = await rec_503.analyze_issue(
            repo,
            site.id,
            {"issue_type": "low_ctr", "keyword": "บล็อกไฟฟ้า", "affected_url": "https://masaru.example.com/b"},
            use_cache=False,
        )
        assert bundle_lite.source == "gemini"
        assert bundle_lite.is_fallback is False
        assert "gemini-2.5-flash" in fake_503.called_models
        assert "gemini-2.5-flash-lite" in fake_503.called_models


@respx.mock
async def test_pagespeed_lab_vs_field_and_429_recovery(
    db_manager: DatabaseManager, test_settings: Settings
) -> None:
    psi_payload = {
        "lighthouseResult": {
            "categories": {
                "performance": {"score": 0.72},
                "seo": {"score": 0.95},
                "accessibility": {"score": 0.88},
                "best-practices": {"score": 0.90},
            },
            "audits": {
                "largest-contentful-paint": {"numericValue": 3100},
                "cumulative-layout-shift": {"numericValue": 0.04},
                "first-contentful-paint": {"numericValue": 1400},
                "total-blocking-time": {"numericValue": 250},
                "speed-index": {"numericValue": 3500},
                "unused-javascript": {"score": 0.4},
            },
        },
        "loadingExperience": {},  # No CrUX Field Data -> INP must be None, never TBT!
    }
    route = respx.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed").mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(200, json=psi_payload),
        ]
    )

    async with httpx.AsyncClient() as client:
        psi = PageSpeedService(test_settings, http_client=client, resolve_dns=False)
        async with db_manager.session() as session:
            repo = SEORepository(session)
            site = await repo.get_or_create_website(name="MASARU", base_url=test_settings.website_url)
            res = await psi.test_url(repo, site.id, "https://masaru.example.com/", strategy="mobile")

    assert route.call_count == 2
    assert res["performance_score"] == 72.0
    assert res["lab_tbt_ms"] == 250.0
    assert res["field_inp_ms"] is None  # Strictly separated from TBT
    assert any("Unused JavaScript" in r for r in res["recommendations"])


@respx.mock
async def test_crawler_and_sitemap_parser_and_malicious_url(test_settings: Settings) -> None:
    respx.get("https://masaru.example.com/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nAllow: /\nSitemap: https://masaru.example.com/sitemap.xml\n")
    )
    respx.get("https://masaru.example.com/sitemap.xml").mock(
        return_value=httpx.Response(
            200,
            text="""<?xml version="1.0" encoding="UTF-8"?>
            <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <sitemap><loc>https://masaru.example.com/sitemap_products_1.xml</loc></sitemap>
            </sitemapindex>""",
        )
    )
    respx.get("https://masaru.example.com/sitemap_products_1.xml").mock(
        return_value=httpx.Response(
            200,
            text="""<?xml version="1.0" encoding="UTF-8"?>
            <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <url><loc>https://masaru.example.com/products/cordless-drill</loc></url>
            </urlset>""",
        )
    )
    respx.get("https://masaru.example.com/products/cordless-drill").mock(
        return_value=httpx.Response(
            200,
            text="""<html><head>
            <title>สว่านไร้สาย 20V | MASARU</title>
            <meta name="description" content="สว่านไร้สายกำลังสูงสำหรับงานช่าง">
            <link rel="canonical" href="https://masaru.example.com/products/cordless-drill">
            <script type="application/ld+json">{"@type": "Product", "name": "Drill"}</script>
            <script type="application/ld+json">{bad json</script>
            </head><body><h1>สว่านไร้สาย 20V</h1><p>รายละเอียดสินค้าครบถ้วนสำหรับงานช่างมืออาชีพและงานบ้านทั่วไป</p>
            <img src="/a.jpg" alt=""><a href="/collections/tools">Tools</a></body></html>""",
        )
    )

    async with httpx.AsyncClient() as client:
        sm = SitemapService(user_agent="TestBot", http_client=client, resolve_dns=False)
        discovered = await sm.discover_urls(
            ["https://masaru.example.com/sitemap.xml"], allowed_domain="masaru.example.com"
        )
        assert "https://masaru.example.com/products/cordless-drill" in discovered["urls"]

        crawler = CrawlerService(test_settings, http_client=client, resolve_dns=False)
        snap = await crawler.crawl_page(
            "https://masaru.example.com/products/cordless-drill",
            allowed_domains=["masaru.example.com"],
        )
        assert snap["title"] == "สว่านไร้สาย 20V | MASARU"
        assert snap["images_missing_alt"] == 1
        assert "Product" in snap["structured_data_types"]
        assert len(snap["json_ld_errors"]) == 1

        with pytest.raises(SSRFError):
            await crawler.crawl_page("http://169.254.169.254/latest/meta-data/", check_robots=False)


async def test_scheduler_prevents_overlapping_job(
    db_manager: DatabaseManager, test_settings: Settings
) -> None:
    fake_bot = SimpleNamespace(
        settings=test_settings,
        db=db_manager,
        is_ready=lambda: False,
        is_closed=lambda: False,
        notify_system_error=lambda _msg: None,
    )
    sched = BotSchedulerManager(fake_bot)  # type: ignore[arg-type]
    sched.start()
    try:
        import inspect

        jobs = sched.scheduler.get_jobs()
        assert len(jobs) == 4
        for job in jobs:
            assert inspect.iscoroutinefunction(job.func), (
                f"Scheduled job {job.id} must be an async coroutine function, not a sync lambda"
            )
    finally:
        sched.shutdown()

    lock = sched._get_lock("test_job")
    await lock.acquire()
    try:
        res = await sched._run_guarded("test_job", lambda: None)  # type: ignore[arg-type]
        assert res["status"] == "skipped"
        assert res["reason"] == "overlapping_job"
    finally:
        lock.release()

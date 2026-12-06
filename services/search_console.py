"""Google Search Console API integration (Service Account + OAuth, Read-only, Async-safe)."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.config import Settings
from app.constants import FreshnessStatus
from database.repositories.seo_repo import SEORepository
from schemas.metrics import GSCMetricRow
from utils.datetime import utc_now
from utils.rate_limiter import (
    AsyncRateLimiter,
    CircuitBreaker,
    CircuitBreakerOpenError,
    retry_with_backoff,
)

logger = logging.getLogger("masaru.services.gsc")

GSC_READONLY_SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
MAX_ROWS_PER_PAGE = 25_000


class GSCConfigurationError(RuntimeError):
    """Raised when Google Search Console credentials or property are not configured."""


class SearchConsoleService:
    """Async wrapper over official Google Search Console API (read-only)."""

    def __init__(self, settings: Settings, *, client: Any | None = None) -> None:
        self.settings = settings
        self._injected_client = client
        self._service: Any | None = None
        self._rate_limiter = AsyncRateLimiter(min_interval_seconds=0.5)
        self._circuit_breaker = CircuitBreaker(failure_threshold=5, recovery_seconds=300.0)

    def _build_credentials(self) -> Any:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials

        if self.settings.gsc_auth_type == "service_account":
            cred_path = Path(self.settings.google_application_credentials)
            if not cred_path.is_file():
                raise GSCConfigurationError(
                    "GOOGLE_APPLICATION_CREDENTIALS file not found."
                )
            return service_account.Credentials.from_service_account_file(
                str(cred_path), scopes=GSC_READONLY_SCOPES
            )

        token_path = Path(self.settings.gsc_oauth_token_path)
        if not token_path.is_file():
            raise GSCConfigurationError(
                "GSC_OAUTH_TOKEN_PATH file not found. Run scripts/oauth_setup.py first."
            )
        creds = Credentials.from_authorized_user_file(str(token_path), GSC_READONLY_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    def _get_service(self) -> Any:
        if self._injected_client is not None:
            return self._injected_client
        if self._service is None:
            from googleapiclient.discovery import build

            creds = self._build_credentials()
            self._service = build(
                "searchconsole", "v1", credentials=creds, cache_discovery=False
            )
        return self._service

    def _execute_query_sync(self, property_uri: str, body: dict[str, Any]) -> dict[str, Any]:
        service = self._get_service()
        return service.searchanalytics().query(siteUrl=property_uri, body=body).execute()

    def _list_sites_sync(self) -> dict[str, Any]:
        service = self._get_service()
        return service.sites().list().execute()

    async def verify_connection(self) -> dict[str, Any]:
        """Verify live GSC credentials and list accessible Search Console properties."""
        response = await asyncio.to_thread(self._list_sites_sync)
        entries = response.get("siteEntry") or []
        properties = [str(e.get("siteUrl", "")) for e in entries if e.get("siteUrl")]
        configured = (self.settings.gsc_property or "").strip()
        matched = bool(configured and configured in properties)
        return {
            "ok": True,
            "configured_property": configured,
            "property_matched": matched,
            "accessible_properties": properties,
        }

    async def query_search_analytics(
        self,
        *,
        start_date: date,
        end_date: date,
        dimensions: list[str],
        aggregation_level: str,
        country: str | None = None,
        device: str | None = None,
        search_type: str = "web",
        data_state: str = "final",
        max_pages: int = 5,
    ) -> list[GSCMetricRow]:
        """Fetch paginated Search Analytics rows off the asyncio event loop."""
        if not self.settings.gsc_property:
            raise GSCConfigurationError("GSC_PROPERTY is not configured.")
        if self._circuit_breaker.is_open:
            raise CircuitBreakerOpenError("GSC API circuit breaker is open.")

        filters: list[dict[str, Any]] = []
        if country:
            filters.append(
                {"dimension": "country", "operator": "equals", "expression": country.lower()}
            )
        if device and device.upper() != "ALL":
            filters.append(
                {"dimension": "device", "operator": "equals", "expression": device.upper()}
            )

        results: list[GSCMetricRow] = []
        start_row = 0
        freshness = (
            FreshnessStatus.FINAL.value
            if data_state == "final"
            else FreshnessStatus.PRELIMINARY.value
        )

        for _ in range(max_pages):
            body: dict[str, Any] = {
                "startDate": start_date.isoformat(),
                "endDate": end_date.isoformat(),
                "dimensions": dimensions,
                "type": search_type,
                "dataState": data_state,
                "rowLimit": MAX_ROWS_PER_PAGE,
                "startRow": start_row,
            }
            if filters:
                body["dimensionFilterGroups"] = [{"groupType": "and", "filters": filters}]

            await self._rate_limiter.acquire()

            async def _call(payload: dict[str, Any] = body) -> dict[str, Any]:
                return await asyncio.to_thread(
                    self._execute_query_sync, self.settings.gsc_property, payload
                )

            try:
                response = await retry_with_backoff(_call, max_attempts=3, base_delay=1.0)
                self._circuit_breaker.record_success()
            except Exception:
                self._circuit_breaker.record_failure()
                raise

            rows = response.get("rows") or []
            if not rows:
                break

            for row in rows:
                keys = row.get("keys") or []
                dim_map = dict(zip(dimensions, keys, strict=False))
                row_date_str = dim_map.get("date")
                row_date = date.fromisoformat(row_date_str) if row_date_str else end_date
                clicks = int(round(float(row.get("clicks", 0))))
                impressions = int(round(float(row.get("impressions", 0))))
                ctr = float(row.get("ctr", 0.0))
                pos = float(row.get("position", 0.0))
                results.append(
                    GSCMetricRow(
                        metric_date=row_date,
                        query=dim_map.get("query", ""),
                        page_url=dim_map.get("page", ""),
                        country=(dim_map.get("country") or country or self.settings.gsc_default_country).lower(),
                        device=(dim_map.get("device") or device or "ALL").upper(),
                        search_type=search_type,
                        aggregation_level=aggregation_level,
                        clicks=max(0, clicks),
                        impressions=max(0, impressions),
                        ctr=max(0.0, min(1.0, ctr)),
                        average_position=max(0.0, pos),
                        freshness_status=freshness,
                    )
                )

            if len(rows) < MAX_ROWS_PER_PAGE:
                break
            start_row += MAX_ROWS_PER_PAGE

        return results

    async def query_hourly_24h(
        self,
        *,
        hours: int = 48,
        search_type: str = "web",
        country: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch recent hourly GSC rows (dimensions=['hour'], dataState='hourly_all').

        Defaults to all countries (country=None) to match the GSC Web UI '24 hours' tab.
        """
        if not self.settings.gsc_property:
            raise GSCConfigurationError("GSC_PROPERTY is not configured.")
        if self._circuit_breaker.is_open:
            raise CircuitBreakerOpenError("GSC API circuit breaker is open.")

        today_utc = utc_now().date()
        start_d = today_utc - timedelta(days=3)
        end_d = today_utc + timedelta(days=1)

        body: dict[str, Any] = {
            "startDate": start_d.isoformat(),
            "endDate": end_d.isoformat(),
            "dimensions": ["hour"],
            "type": search_type,
            "dataState": "hourly_all",
            "rowLimit": 250,
        }
        if country:
            body["dimensionFilterGroups"] = [
                {
                    "groupType": "and",
                    "filters": [
                        {"dimension": "country", "operator": "equals", "expression": country.lower()}
                    ],
                }
            ]

        await self._rate_limiter.acquire()

        async def _call() -> dict[str, Any]:
            return await asyncio.to_thread(
                self._execute_query_sync, self.settings.gsc_property, body
            )

        try:
            response = await retry_with_backoff(_call, max_attempts=3, base_delay=1.0)
            self._circuit_breaker.record_success()
        except Exception:
            self._circuit_breaker.record_failure()
            raise

        parsed_rows: list[dict[str, Any]] = []
        for row in response.get("rows") or []:
            keys = row.get("keys") or []
            if not keys:
                continue
            raw_ts = str(keys[0])
            try:
                dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                dt_utc = dt.astimezone(UTC)
            except ValueError:
                continue
            parsed_rows.append(
                {
                    "metric_hour": dt_utc,
                    "country": (country or "ALL").upper(),
                    "device": "ALL",
                    "search_type": search_type,
                    "clicks": max(0, int(round(float(row.get("clicks", 0))))),
                    "impressions": max(0, int(round(float(row.get("impressions", 0))))),
                    "ctr": max(0.0, min(1.0, float(row.get("ctr", 0.0)))),
                    "average_position": max(0.0, float(row.get("position", 0.0))),
                    "freshness_status": "hourly_all",
                }
            )

        parsed_rows.sort(key=lambda r: r["metric_hour"])
        return parsed_rows[-hours:] if len(parsed_rows) > hours else parsed_rows

    async def sync_range(
        self,
        repo: SEORepository,
        website_id: int,
        *,
        start_date: date,
        end_date: date,
        sync_mode: str = "incremental",
        include_preliminary: bool = True,
    ) -> dict[str, Any]:
        """Synchronize site, keyword, url, and keyword_url metrics into SQLite without double counting."""
        sync_run = await repo.create_sync_run(
            website_id,
            source="gsc",
            sync_mode=sync_mode,
            date_from=start_date,
            date_to=end_date,
        )
        country = self.settings.gsc_default_country
        total_fetched = 0
        total_upserted = 0
        latest_date: date | None = None

        query_specs: list[tuple[list[str], str]] = [
            (["date"], "site"),
            (["date", "device"], "site_device"),
            (["date", "query"], "keyword"),
            (["date", "page"], "url"),
            (["date", "query", "page"], "keyword_url"),
        ]

        try:
            now_ts = utc_now()
            for dimensions, level in query_specs:
                rows = await self.query_search_analytics(
                    start_date=start_date,
                    end_date=end_date,
                    dimensions=dimensions,
                    aggregation_level=level,
                    country=country,
                    data_state="final",
                )
                await repo.record_api_usage("gsc", f"searchanalytics:{level}", status_code=200)
                total_fetched += len(rows)
                if rows:
                    max_row_date = max(r.metric_date for r in rows)
                    if latest_date is None or max_row_date > latest_date:
                        latest_date = max_row_date

                db_rows = [
                    {
                        "website_id": website_id,
                        "metric_date": r.metric_date,
                        "query": r.query,
                        "page_url": r.page_url,
                        "country": r.country,
                        "device": r.device,
                        "search_type": r.search_type,
                        "aggregation_level": r.aggregation_level,
                        "clicks": r.clicks,
                        "impressions": r.impressions,
                        "ctr": r.ctr,
                        "average_position": r.average_position,
                        "freshness_status": r.freshness_status,
                        "collected_at": now_ts,
                        "is_demo": False,
                    }
                    for r in rows
                ]
                total_upserted += await repo.upsert_daily_metrics(db_rows)

                if level == "url" and rows:
                    page_rows = [
                        {
                            "website_id": website_id,
                            "metric_date": r.metric_date,
                            "page_url": r.page_url,
                            "country": r.country,
                            "device": r.device,
                            "clicks": r.clicks,
                            "impressions": r.impressions,
                            "ctr": r.ctr,
                            "average_position": r.average_position,
                            "freshness_status": r.freshness_status,
                            "collected_at": now_ts,
                            "is_demo": False,
                        }
                        for r in rows
                    ]
                    await repo.upsert_page_metrics(page_rows)

            if include_preliminary:
                prelim_start = max(start_date, end_date - timedelta(days=3))
                prelim_rows = await self.query_search_analytics(
                    start_date=prelim_start,
                    end_date=end_date,
                    dimensions=["date"],
                    aggregation_level="site",
                    country=country,
                    data_state="all",
                )
                await repo.record_api_usage("gsc", "searchanalytics:site_prelim", status_code=200)
                # Keep only dates newer than latest final date
                filtered = [
                    r for r in prelim_rows if latest_date is None or r.metric_date > latest_date
                ]
                if filtered:
                    total_fetched += len(filtered)
                    total_upserted += await repo.upsert_daily_metrics(
                        [
                            {
                                "website_id": website_id,
                                "metric_date": r.metric_date,
                                "query": "",
                                "page_url": "",
                                "country": r.country,
                                "device": r.device,
                                "search_type": r.search_type,
                                "aggregation_level": "site",
                                "clicks": r.clicks,
                                "impressions": r.impressions,
                                "ctr": r.ctr,
                                "average_position": r.average_position,
                                "freshness_status": FreshnessStatus.PRELIMINARY.value,
                                "collected_at": now_ts,
                                "is_demo": False,
                            }
                            for r in filtered
                        ]
                    )

            await repo.finish_sync_run(
                sync_run,
                status="success",
                rows_fetched=total_fetched,
                rows_upserted=total_upserted,
                latest_data_date=latest_date,
            )
            return {
                "status": "success",
                "rows_fetched": total_fetched,
                "rows_upserted": total_upserted,
                "latest_data_date": latest_date,
            }
        except Exception as exc:
            logger.exception("GSC sync failed")
            await repo.record_api_usage("gsc", "searchanalytics:sync", error_message=str(exc))
            await repo.finish_sync_run(
                sync_run,
                status="failed",
                rows_fetched=total_fetched,
                rows_upserted=total_upserted,
                latest_data_date=latest_date,
                error_message=str(exc),
            )
            raise

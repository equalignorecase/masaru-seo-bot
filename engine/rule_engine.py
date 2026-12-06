"""Deterministic SEO Rule Engine with fingerprinting & state hashing (runs before AI)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.constants import IssueType, Severity
from engine.keyword_analyzer import summarize_keywords
from engine.performance_analyzer import aggregate_metrics, calculate_change
from engine.url_analyzer import analyze_wrong_landing_page
from schemas.analysis import DetectedIssueSchema


@dataclass
class RuleThresholds:
    ranking_drop_positions: float = 3.0
    traffic_drop_percent: float = 30.0
    low_ctr_ratio: float = 0.01
    min_impressions: int = 200
    wrong_url_share: float = 0.50
    page2_min_pos: float = 11.0
    page2_max_pos: float = 20.0


def make_fingerprint(issue_type: str, keyword: str | None = None, url: str | None = None) -> str:
    """Stable issue fingerprint for deduplication across runs."""
    raw = f"{issue_type}|{(keyword or '').strip().lower()}|{(url or '').strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def make_state_hash(evidence: dict[str, Any]) -> str:
    """Coarse state hash so minor noise does not re-trigger identical alerts every 6 hours."""
    serialized = json.dumps(evidence, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


class SEORuleEngine:
    """Evaluates deterministic SEO heuristics before deciding whether to invoke Gemini AI."""

    def __init__(self, thresholds: RuleThresholds | None = None) -> None:
        self.t = thresholds or RuleThresholds()

    def evaluate_search_metrics(
        self,
        *,
        current_site_rows: Iterable[Any],
        previous_site_rows: Iterable[Any],
        current_kw_rows: Iterable[Any],
        previous_kw_rows: Iterable[Any],
        current_kw_url_rows: Iterable[Any],
        keyword_targets: dict[str, str],
    ) -> list[DetectedIssueSchema]:
        issues: list[DetectedIssueSchema] = []

        # 1. Site-level Traffic Drop
        cur_site = aggregate_metrics(current_site_rows)
        prev_site = aggregate_metrics(previous_site_rows)
        if prev_site.clicks > 0 and cur_site.days_with_data >= prev_site.days_with_data - 1:
            click_change = calculate_change(cur_site.clicks, prev_site.clicks)
            if (
                click_change.percentage_change is not None
                and click_change.percentage_change <= -self.t.traffic_drop_percent
            ):
                evidence = {
                    "current_clicks": cur_site.clicks,
                    "previous_clicks": prev_site.clicks,
                    "pct_change": round(click_change.percentage_change, 1),
                    "current_impressions": cur_site.impressions,
                    "previous_impressions": prev_site.impressions,
                    "has_preliminary_data": cur_site.has_preliminary_data,
                }
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.TRAFFIC_DROP.value,
                        severity=Severity.CRITICAL.value,
                        fingerprint=make_fingerprint(IssueType.TRAFFIC_DROP.value, url="SITE"),
                        state_hash=make_state_hash({"bucket": int(click_change.percentage_change // 10)}),
                        title="ยอดคนคลิกเข้าเว็บลดลงมาก",
                        summary=(
                            f"ยอดคลิกเข้าเว็บรวมลดลง {abs(click_change.percentage_change):.1f}% "
                            f"(จาก {prev_site.clicks:,} เหลือ {cur_site.clicks:,} คลิก)"
                        ),
                        affected_url="SITE",
                        evidence=evidence,
                        confidence="medium" if cur_site.has_preliminary_data else "high",
                    )
                )

        # Build map of dominant ranking URL per keyword from keyword_url rows
        kw_url_impressions: dict[str, dict[str, int]] = {}
        rows_by_kw: dict[str, list[Any]] = {}
        for row in current_kw_url_rows:
            q = getattr(row, "query", "")
            u = getattr(row, "page_url", "")
            if q and u:
                kw_url_impressions.setdefault(q, {})
                kw_url_impressions[q][u] = kw_url_impressions[q].get(u, 0) + int(
                    getattr(row, "impressions", 0)
                )
            if q in keyword_targets:
                rows_by_kw.setdefault(q, []).append(row)

        dominant_url_by_kw = {
            q: max(u_map.items(), key=lambda kv: kv[1])[0]
            for q, u_map in kw_url_impressions.items()
            if u_map
        }

        # 2. Keyword-level Rules (Ranking Drop, Low CTR, Keyword Opportunity)
        cur_kws = {k["query"]: k for k in summarize_keywords(current_kw_rows)}
        prev_kws = {k["query"]: k for k in summarize_keywords(previous_kw_rows)}

        for query, cur in cur_kws.items():
            impressions = cur["impressions"]
            if impressions < self.t.min_impressions:
                continue

            dominant_url = dominant_url_by_kw.get(query)

            prev = prev_kws.get(query)
            if prev and prev["impressions"] >= self.t.min_impressions:
                pos_drop = cur["average_position"] - prev["average_position"]
                if pos_drop >= self.t.ranking_drop_positions:
                    evidence = {
                        "previous_position": prev["average_position"],
                        "current_position": cur["average_position"],
                        "drop": round(pos_drop, 2),
                        "impressions": impressions,
                        "clicks": cur["clicks"],
                        "ranking_url": dominant_url,
                    }
                    sev = Severity.CRITICAL.value if pos_drop >= 6.0 else Severity.HIGH.value
                    issues.append(
                        DetectedIssueSchema(
                            issue_type=IssueType.RANKING_DROP.value,
                            severity=sev,
                            fingerprint=make_fingerprint(IssueType.RANKING_DROP.value, keyword=query),
                            state_hash=make_state_hash({"pos_bucket": int(cur["average_position"])}),
                            title=f"อันดับบน Google ตกลง: {query}",
                            summary=(
                                f"คำค้นหา `{query}` อันดับเฉลี่ยตกลง {pos_drop:.1f} อันดับ "
                                f"(จากอันดับ {prev['average_position']:.1f} → {cur['average_position']:.1f} | คนเห็น {impressions:,} ครั้ง)"
                            ),
                            keyword=query,
                            affected_url=dominant_url,
                            evidence=evidence,
                            confidence="high",
                        )
                    )

            # Low CTR on Page 1
            if 1.0 <= cur["average_position"] <= 10.0 and cur["ctr"] < self.t.low_ctr_ratio:
                evidence = {
                    "average_position": cur["average_position"],
                    "ctr": cur["ctr"],
                    "impressions": impressions,
                    "clicks": cur["clicks"],
                    "ranking_url": dominant_url,
                }
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.LOW_CTR.value,
                        severity=Severity.HIGH.value,
                        fingerprint=make_fingerprint(IssueType.LOW_CTR.value, keyword=query),
                        state_hash=make_state_hash({"ctr_bucket": round(cur["ctr"], 3)}),
                        title=f"คนเห็นเยอะแต่ยังไม่คลิก: {query}",
                        summary=(
                            f"คำค้นหา `{query}` ติดหน้าแรก Google (อันดับเฉลี่ย {cur['average_position']:.1f}) "
                            f"มีคนเห็น {impressions:,} ครั้ง แต่คลิกแค่ {cur['clicks']:,} ครั้ง (CTR {cur['ctr'] * 100:.2f}%)"
                        ),
                        keyword=query,
                        affected_url=dominant_url,
                        evidence=evidence,
                        confidence="high",
                    )
                )

            # Page 2 Opportunity
            if self.t.page2_min_pos <= cur["average_position"] <= self.t.page2_max_pos:
                evidence = {
                    "average_position": cur["average_position"],
                    "impressions": impressions,
                    "clicks": cur["clicks"],
                    "ctr": cur["ctr"],
                    "ranking_url": dominant_url,
                }
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.KEYWORD_OPPORTUNITY.value,
                        severity=Severity.INFO.value,
                        fingerprint=make_fingerprint(IssueType.KEYWORD_OPPORTUNITY.value, keyword=query),
                        state_hash=make_state_hash({"pos_bucket": int(cur["average_position"])}),
                        title=f"ใกล้ขึ้นหน้าแรก Google (หน้า 2): {query}",
                        summary=(
                            f"คำค้นหา `{query}` อยู่อันดับเฉลี่ย {cur['average_position']:.1f} "
                            f"มีคนเห็น {impressions:,} ครั้ง เหมาะแก่การปรับเนื้อหา/ลิงก์ภายในเพื่อดันขึ้นหน้าแรก"
                        ),
                        keyword=query,
                        affected_url=dominant_url,
                        evidence=evidence,
                        confidence="medium",
                    )
                )

        # 3. Wrong Landing Page for configured keyword targets

        for query, target_url in keyword_targets.items():
            res = analyze_wrong_landing_page(
                keyword=query,
                target_url=target_url,
                keyword_url_rows=rows_by_kw.get(query, []),
                min_impressions=self.t.min_impressions,
                non_target_share_threshold=self.t.wrong_url_share,
            )
            if res["is_wrong_url"]:
                evidence = {
                    "expected_url": res["expected_url"],
                    "dominant_url": res["dominant_url"],
                    "dominant_impression_share": res["dominant_impression_share"],
                    "target_impression_share": res["target_impression_share"],
                    "total_impressions": res["total_impressions"],
                }
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.WRONG_LANDING_PAGE.value,
                        severity=Severity.HIGH.value,
                        fingerprint=make_fingerprint(
                            IssueType.WRONG_LANDING_PAGE.value,
                            keyword=query,
                            url=res["dominant_url"],
                        ),
                        state_hash=make_state_hash({"dominant": res["dominant_url"]}),
                        title=f"คำค้นหาติดอันดับผิดหน้า: {query}",
                        summary=(
                            f"Google ดันหน้า {res['dominant_url']} ขึ้นมาแทน "
                            f"({res['dominant_impression_share'] * 100:.0f}% ของการมองเห็น) "
                            f"แทนที่จะเป็นหน้าเป้าหมาย {res['expected_url']}"
                        ),
                        keyword=query,
                        affected_url=res["dominant_url"],
                        evidence=evidence,
                        confidence="high",
                    )
                )

        return issues

    def evaluate_technical_snapshots(
        self, snapshots: Iterable[dict[str, Any]]
    ) -> list[DetectedIssueSchema]:
        """Evaluate deterministic Technical SEO rules on crawled page snapshots."""
        snap_list = list(snapshots)
        issues: list[DetectedIssueSchema] = []
        title_map: dict[str, list[str]] = {}
        desc_map: dict[str, list[str]] = {}

        for snap in snap_list:
            url = snap.get("final_url") or snap.get("url", "")
            title = (snap.get("title") or "").strip()
            desc = (snap.get("meta_description") or "").strip()
            canonical = (snap.get("canonical_url") or "").strip()
            meta_robots = (snap.get("meta_robots") or "").lower()
            x_robots = (snap.get("x_robots_tag") or "").lower()
            redirect_chain = snap.get("redirect_chain") or []
            broken_links = snap.get("broken_links") or []
            json_ld_errors = snap.get("json_ld_errors") or []

            if not title:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.MISSING_TITLE.value,
                        severity=Severity.HIGH.value,
                        fingerprint=make_fingerprint(IssueType.MISSING_TITLE.value, url=url),
                        state_hash=make_state_hash({"missing_title": True}),
                        title="Missing HTML Title",
                        summary=f"ไม่พบ <title> บนหน้า {url}",
                        affected_url=url,
                        evidence={"url": url},
                        confidence="high",
                    )
                )
            else:
                title_map.setdefault(title.lower(), []).append(url)

            if not desc:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.MISSING_META_DESCRIPTION.value,
                        severity=Severity.WARNING.value,
                        fingerprint=make_fingerprint(IssueType.MISSING_META_DESCRIPTION.value, url=url),
                        state_hash=make_state_hash({"missing_desc": True}),
                        title="Missing Meta Description",
                        summary=f"ไม่พบ Meta Description บนหน้า {url}",
                        affected_url=url,
                        evidence={"url": url},
                        confidence="high",
                    )
                )
            else:
                desc_map.setdefault(desc.lower(), []).append(url)

            if not canonical:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.MISSING_CANONICAL.value,
                        severity=Severity.WARNING.value,
                        fingerprint=make_fingerprint(IssueType.MISSING_CANONICAL.value, url=url),
                        state_hash=make_state_hash({"missing_canonical": True}),
                        title="Missing Canonical Tag",
                        summary=f"ไม่พบ rel=canonical บนหน้า {url}",
                        affected_url=url,
                        evidence={"url": url},
                        confidence="high",
                    )
                )

            if "noindex" in meta_robots or "noindex" in x_robots:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.UNEXPECTED_NOINDEX.value,
                        severity=Severity.CRITICAL.value,
                        fingerprint=make_fingerprint(IssueType.UNEXPECTED_NOINDEX.value, url=url),
                        state_hash=make_state_hash({"robots": meta_robots or x_robots}),
                        title="Unexpected Noindex Directive",
                        summary=f"พบคำสั่ง noindex บนหน้า {url}",
                        affected_url=url,
                        evidence={"meta_robots": meta_robots, "x_robots_tag": x_robots},
                        confidence="high",
                    )
                )

            if len(redirect_chain) >= 2:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.REDIRECT_CHAIN.value,
                        severity=Severity.WARNING.value,
                        fingerprint=make_fingerprint(IssueType.REDIRECT_CHAIN.value, url=url),
                        state_hash=make_state_hash({"hops": len(redirect_chain)}),
                        title="Redirect Chain Detected",
                        summary=f"พบ Redirect Chain {len(redirect_chain)} ขั้น ไปยัง {url}",
                        affected_url=url,
                        evidence={"redirect_chain": redirect_chain},
                        confidence="high",
                    )
                )

            if broken_links:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.BROKEN_INTERNAL_LINK.value,
                        severity=Severity.HIGH.value,
                        fingerprint=make_fingerprint(IssueType.BROKEN_INTERNAL_LINK.value, url=url),
                        state_hash=make_state_hash({"count": len(broken_links)}),
                        title="Broken Internal Links",
                        summary=f"พบลิงก์เสีย {len(broken_links)} รายการบนหน้า {url}",
                        affected_url=url,
                        evidence={"broken_links": broken_links[:10]},
                        confidence="high",
                    )
                )

            if json_ld_errors:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.STRUCTURED_DATA_ERROR.value,
                        severity=Severity.WARNING.value,
                        fingerprint=make_fingerprint(IssueType.STRUCTURED_DATA_ERROR.value, url=url),
                        state_hash=make_state_hash({"errors": len(json_ld_errors)}),
                        title="Structured Data Parsing Error",
                        summary=f"พบ JSON-LD ที่ parse ไม่ได้บนหน้า {url}",
                        affected_url=url,
                        evidence={"errors": json_ld_errors[:5]},
                        confidence="high",
                    )
                )

        # Duplicate Title & Duplicate Description across crawled pages
        for dup_title, urls in title_map.items():
            if len(urls) > 1:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.DUPLICATE_TITLE.value,
                        severity=Severity.WARNING.value,
                        fingerprint=make_fingerprint(IssueType.DUPLICATE_TITLE.value, keyword=dup_title[:100]),
                        state_hash=make_state_hash({"urls": sorted(urls)}),
                        title="Duplicate Title Detected",
                        summary=f"พบ Title ซ้ำกัน {len(urls)} หน้า",
                        affected_url=urls[0],
                        evidence={"urls": urls[:10]},
                        confidence="high",
                    )
                )

        for dup_desc, urls in desc_map.items():
            if len(urls) > 1:
                issues.append(
                    DetectedIssueSchema(
                        issue_type=IssueType.DUPLICATE_DESCRIPTION.value,
                        severity=Severity.INFO.value,
                        fingerprint=make_fingerprint(
                            IssueType.DUPLICATE_DESCRIPTION.value, keyword=dup_desc[:100]
                        ),
                        state_hash=make_state_hash({"urls": sorted(urls)}),
                        title="Duplicate Meta Description",
                        summary=f"พบ Meta Description ซ้ำกัน {len(urls)} หน้า",
                        affected_url=urls[0],
                        evidence={"urls": urls[:10]},
                        confidence="high",
                    )
                )

        return issues

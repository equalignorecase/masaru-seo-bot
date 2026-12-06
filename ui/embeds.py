"""Minimal, clean, professional Thai-first Discord Embed builders."""

from __future__ import annotations

from typing import Any

import discord

from app.constants import (
    COLOR_AI,
    COLOR_CRITICAL,
    COLOR_INFO,
    COLOR_SUCCESS,
    COLOR_SYSTEM,
    COLOR_WARNING,
    DISCORD_EMBED_DESC_MAX,
    DISCORD_EMBED_FIELD_VALUE_MAX,
    DISCORD_EMBED_TITLE_MAX,
    Severity,
)
from schemas.metrics import MetricChange, PeriodComparison


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def severity_color(severity: str) -> int:
    sev = severity.lower()
    if sev in (Severity.CRITICAL.value, Severity.HIGH.value):
        return COLOR_CRITICAL
    if sev == Severity.WARNING.value:
        return COLOR_WARNING
    if sev == Severity.INFO.value:
        return COLOR_INFO
    return COLOR_SYSTEM


def format_change(change: MetricChange, *, is_percent_metric: bool = False) -> str:
    if is_percent_metric:
        cur_str = f"{change.current * 100:.2f}%"
    else:
        cur_str = f"{change.current:,.0f}" if abs(change.current) >= 10 else f"{change.current:.2f}"

    if change.percentage_change is None:
        return f"{cur_str} (N/A)"
    sign = "+" if change.percentage_change > 0 else ""
    return f"{cur_str} ({sign}{change.percentage_change:.1f}%)"


def build_seo_report_embed(
    *,
    period_label: str,
    comparison: PeriodComparison,
    top_keywords: list[dict[str, Any]],
    issue_counts: dict[str, int],
    ai_summary: str | None = None,
    latest_data_date: str = "N/A",
    is_demo: bool = False,
) -> discord.Embed:
    """Build the clean minimal MASARU SEO Report embed."""
    title = "MASARU SEO REPORT"
    if is_demo:
        title = "[DEMO DATA] MASARU SEO REPORT"

    color = COLOR_SUCCESS if comparison.clicks.trend == "up" else COLOR_INFO
    if comparison.clicks.trend == "down" and (comparison.clicks.percentage_change or 0) <= -20:
        color = COLOR_WARNING

    embed = discord.Embed(
        title=_clip(title, DISCORD_EMBED_TITLE_MAX),
        description=_clip(f"Period: {period_label}", DISCORD_EMBED_DESC_MAX),
        color=color,
    )
    embed.add_field(name="Clicks", value=format_change(comparison.clicks), inline=True)
    embed.add_field(name="Impressions", value=format_change(comparison.impressions), inline=True)
    embed.add_field(
        name="Average CTR",
        value=f"{comparison.ctr.current * 100:.2f}%",
        inline=True,
    )
    embed.add_field(
        name="Average Position",
        value=f"{comparison.average_position.current:.2f}",
        inline=True,
    )

    if top_keywords:
        kw_lines = [
            f"- {k['query']}: Pos {k['average_position']:.1f} | {k['clicks']:,} clicks"
            for k in top_keywords[:5]
        ]
        embed.add_field(
            name="Top Keywords",
            value=_clip("\n".join(kw_lines), DISCORD_EMBED_FIELD_VALUE_MAX),
            inline=False,
        )

    if issue_counts:
        issue_lines = [f"- {name}: {count}" for name, count in issue_counts.items() if count > 0]
        if issue_lines:
            embed.add_field(
                name="Detected Issues",
                value=_clip("\n".join(issue_lines), DISCORD_EMBED_FIELD_VALUE_MAX),
                inline=False,
            )

    if ai_summary:
        embed.add_field(
            name="AI Summary",
            value=_clip(ai_summary, DISCORD_EMBED_FIELD_VALUE_MAX),
            inline=False,
        )

    if comparison.warning:
        embed.add_field(name="ข้อควรทราบ", value=_clip(comparison.warning, 500), inline=False)

    footer_prefix = "[DEMO DATA] | " if is_demo else ""
    embed.set_footer(
        text=f"{footer_prefix}Data Source: Google Search Console | Latest Available Data: {latest_data_date}"
    )
    return embed


def build_recommendation_embed(
    *,
    task_code: str,
    priority: str,
    keyword: str,
    affected_url: str,
    metrics_line: str,
    problem_summary: str,
    current_title: str,
    suggested_title: str,
    suggested_description: str,
    rationale: str,
    additional_recommendations: list[str],
    status: str = "Pending",
    source: str = "gemini",
    is_demo: bool = False,
) -> discord.Embed:
    """Build the minimal AI SEO Recommendation / Task Embed."""
    title = f"SEO OPPORTUNITY DETECTED — {task_code}"
    if is_demo:
        title = f"[DEMO DATA] {title}"

    embed = discord.Embed(
        title=_clip(title, DISCORD_EMBED_TITLE_MAX),
        description=_clip(
            f"**Priority:** {priority} | **Status:** {status}\n"
            f"**Keyword:** {keyword or '-'}\n"
            f"**URL:** {affected_url or '-'}\n"
            f"{metrics_line}",
            DISCORD_EMBED_DESC_MAX,
        ),
        color=COLOR_AI,
    )
    embed.add_field(name="ปัญหา", value=_clip(problem_summary or "-", 1024), inline=False)
    if current_title:
        embed.add_field(name="Title ปัจจุบัน", value=_clip(current_title, 1024), inline=False)
    if suggested_title:
        embed.add_field(
            name=f"Title ที่แนะนำ ({len(suggested_title)} ตัวอักษร)",
            value=_clip(suggested_title, 1024),
            inline=False,
        )
    if suggested_description:
        embed.add_field(
            name=f"Meta Description ที่แนะนำ ({len(suggested_description)} ตัวอักษร)",
            value=_clip(suggested_description, 1024),
            inline=False,
        )
    if rationale:
        embed.add_field(name="เหตุผล", value=_clip(rationale, 1024), inline=False)
    if additional_recommendations:
        bullets = "\n".join(f"- {item}" for item in additional_recommendations[:5])
        embed.add_field(name="Additional Recommendations", value=_clip(bullets, 1024), inline=False)

    src_label = "Gemini AI" if source == "gemini" else "Rule-based Fallback"
    demo_tag = "[DEMO DATA] | " if is_demo else ""
    embed.set_footer(
        text=f"{demo_tag}Source: {src_label} | ระบบให้คำแนะนำเท่านั้น ผู้ใช้แก้ไขบน Shopify ด้วยตนเอง"
    )
    return embed


def build_status_embed(
    title: str,
    description: str,
    *,
    color: int = COLOR_INFO,
    fields: list[tuple[str, str, bool]] | None = None,
    footer: str | None = None,
) -> discord.Embed:
    """Generic clean embed builder for status, errors, and summaries."""
    embed = discord.Embed(
        title=_clip(title, DISCORD_EMBED_TITLE_MAX),
        description=_clip(description, DISCORD_EMBED_DESC_MAX),
        color=color,
    )
    if fields:
        for name, value, inline in fields[:25]:
            embed.add_field(
                name=_clip(name, 256),
                value=_clip(value or "-", DISCORD_EMBED_FIELD_VALUE_MAX),
                inline=inline,
            )
    if footer:
        embed.set_footer(text=_clip(footer, 2048))
    return embed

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
from ui.labels import label_issue_type, label_severity, label_task_status

_WIDE_DIVIDER = "─" * 36


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def _with_wide_frame(description: str) -> str:
    """Stretch Discord embeds to their full 520px max-width with a clean subtle divider."""
    base = (description or "").strip()
    if not base:
        return _WIDE_DIVIDER
    if _WIDE_DIVIDER in base:
        return base
    return f"{base}\n{_WIDE_DIVIDER}"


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
        description=_clip(_with_wide_frame(f"ช่วงเวลา: {period_label}"), DISCORD_EMBED_DESC_MAX),
        color=color,
    )
    metrics_block = (
        f"• **จำนวนคลิกเข้าเว็บ (Clicks):** {format_change(comparison.clicks)}\n"
        f"• **จำนวนคนเห็นบน Google (Impressions):** {format_change(comparison.impressions)}\n"
        f"• **อัตราคนคลิก (CTR):** {comparison.ctr.current * 100:.2f}%\n"
        f"• **อันดับเฉลี่ยบน Google:** อันดับ {comparison.average_position.current:.2f}"
    )
    embed.add_field(name="ตัวเลขภาพรวม (Performance)", value=metrics_block, inline=False)

    if top_keywords:
        kw_lines = [
            f"- `{k['query']}`: อันดับเฉลี่ย {k['average_position']:.1f} | คลิก {k['clicks']:,} ครั้ง"
            for k in top_keywords[:5]
        ]
        embed.add_field(
            name="คำค้นหายอดนิยม (Top Keywords)",
            value=_clip("\n".join(kw_lines), DISCORD_EMBED_FIELD_VALUE_MAX),
            inline=False,
        )

    if issue_counts:
        issue_lines = [
            f"- {label_issue_type(name)}: {count} รายการ"
            for name, count in issue_counts.items()
            if count > 0
        ]
        if issue_lines:
            embed.add_field(
                name="ประเด็นที่ตรวจพบ (Detected Issues)",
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
    title = f"คำแนะนำปรับปรุง SEO — {task_code}"
    if is_demo:
        title = f"[DEMO DATA] {title}"

    embed = discord.Embed(
        title=_clip(title, DISCORD_EMBED_TITLE_MAX),
        description=_clip(
            _with_wide_frame(
                f"**ความเร่งด่วน:** {label_severity(priority)} | **สถานะ:** {label_task_status(status)}\n"
                f"**คำค้นหา (Keyword):** {keyword or '-'}\n"
                f"**หน้าเว็บที่ต้องแก้ (URL):** {affected_url or '-'}\n"
                f"{metrics_line}"
            ),
            DISCORD_EMBED_DESC_MAX,
        ),
        color=COLOR_AI,
    )
    embed.add_field(name="ปัญหาที่พบ", value=_clip(problem_summary or "-", 1024), inline=False)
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
        embed.add_field(name="คำแนะนำเพิ่มเติม", value=_clip(bullets, 1024), inline=False)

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
    """Generic clean full-width embed builder for status, errors, and summaries."""
    embed = discord.Embed(
        title=_clip(title, DISCORD_EMBED_TITLE_MAX),
        description=_clip(_with_wide_frame(description), DISCORD_EMBED_DESC_MAX),
        color=color,
    )
    if fields:
        for name, value, _inline in fields[:25]:
            # Force full-width fields so Thai labels never wrap awkwardly in narrow 3-col grids
            embed.add_field(
                name=_clip(name, 256),
                value=_clip(value or "-", DISCORD_EMBED_FIELD_VALUE_MAX),
                inline=False,
            )
    if footer:
        embed.set_footer(text=_clip(footer, 2048))
    return embed


def build_help_embed(tab: str = "daily") -> discord.Embed:
    """Build a clean, spacious, 3-tab Thai Help Embed ('daily' | 'all' | 'glossary')."""
    if tab == "all":
        embed = discord.Embed(
            title="คำสั่งทั้งหมด — MASARU SEO Bot",
            description="เลือกพิมพ์ `/` ใน Discord เพื่อดูตัวเลือกย่อยของแต่ละคำสั่งได้ทันที",
            color=COLOR_INFO,
        )
        embed.add_field(
            name="รายงาน & ภาพรวม",
            value="`/seo overview`  `/seo report`  `/seo compare`  `/seo status`",
            inline=False,
        )
        embed.add_field(
            name="คำค้นหา (Keywords)",
            value=(
                "`/keyword opportunities`  `/keyword rankings`  `/keyword wrong-url`\n"
                "`/keyword cannibalization`  `/keyword discover`  `/keyword add`  `/keyword target`\n"
                "`/keyword list`  `/keyword inspect`  `/keyword history`  `/keyword remove`"
            ),
            inline=False,
        )
        embed.add_field(
            name="AI ช่วยวิเคราะห์ & คิดข้อความ",
            value=(
                "`/ai recommend`  `/ai optimize`  `/ai analyze`\n"
                "`/ai content-gap`  `/ai summary`"
            ),
            inline=False,
        )
        embed.add_field(
            name="ตรวจเว็บ, Index, ความเร็ว & คู่แข่ง",
            value=(
                "`/audit page`  `/audit site`  `/audit issues`  `/audit links`  `/audit metadata`\n"
                "`/index inspect`  `/index report`  `/index issues`\n"
                "`/speed test`  `/speed report`  `/speed history`\n"
                "`/competitor add`  `/competitor list`  `/competitor analyze`  `/competitor compare`"
            ),
            inline=False,
        )
        embed.add_field(
            name="งานปรับปรุง & ตั้งค่าระบบ (Admin)",
            value=(
                "`/task list`  `/task inspect`  `/task start`  `/task fixed`  `/task results`\n"
                "`/settings`  `/setup gsc-file`  `/sync now`\n"
                "`/system health`  `/system quota`  `/system jobs`"
            ),
            inline=False,
        )
        embed.set_footer(text="กดปุ่มด้านล่างเพื่อสลับหน้า • แสดงเฉพาะคุณ")
        return embed

    if tab == "glossary":
        embed = discord.Embed(
            title="คำศัพท์ SEO ฉบับเข้าใจง่าย",
            description="แปลศัพท์ที่บอทใช้ในรายงานและแจ้งเตือนเป็นภาษาคนทำร้านออนไลน์",
            color=COLOR_INFO,
        )
        embed.add_field(
            name="Clicks (จำนวนคลิก)",
            value="จำนวนครั้งที่ลูกค้ากดเข้าเว็บของเราจากหน้าค้นหา Google",
            inline=False,
        )
        embed.add_field(
            name="Impressions (จำนวนคนเห็น)",
            value="จำนวนครั้งที่เว็บของเราโผล่ให้ลูกค้าเห็นบนหน้า Google (ถึงจะยังไม่กดเข้าก็ตาม)",
            inline=False,
        )
        embed.add_field(
            name="CTR (อัตราคนคลิก)",
            value="เปอร์เซ็นต์ของคนที่เห็นแล้วกดเข้าเว็บ (`คลิก ÷ คนเห็น`) — ถ้าติดหน้าแรกแต่ CTR ต่ำ แปลว่า Title/คำอธิบายยังไม่น่ากด",
            inline=False,
        )
        embed.add_field(
            name="อันดับเฉลี่ย (Average Position)",
            value="ตำแหน่งเฉลี่ยบน Google — `1–10` คือหน้าแรก, `11–20` คือหน้า 2 (เลขยิ่งน้อยยิ่งดี)",
            inline=False,
        )
        embed.add_field(
            name="Wrong Landing Page & Cannibalization",
            value=(
                "**ติดอันดับผิดหน้า**: Google ดันหน้าบทความขึ้นแทนหน้าขายสินค้า\n"
                "**หลายหน้าแย่งอันดับ**: หลายหน้าในเว็บเดียวกันแข่งกันเองบนคำค้นหาเดียว"
            ),
            inline=False,
        )
        embed.set_footer(text="กดปุ่มด้านล่างเพื่อสลับหน้า • แสดงเฉพาะคุณ")
        return embed

    # Default tab: 'daily' — clean, spacious, readable in 5 seconds
    embed = discord.Embed(
        title="คู่มือใช้งาน MASARU SEO Bot",
        description=_with_wide_frame(
            "**6 คำสั่งที่ใช้จริงทุกวัน**\n\n"
            "`/seo overview`\n"
            "ดูยอดคลิก คนเห็น และกราฟรวมของร้าน\n\n"
            "`/ai recommend`\n"
            "ให้ AI วิเคราะห์ปัญหาล่าสุด พร้อมคิด Title/คำอธิบายใหม่ให้คัดลอกไปใส่ Shopify\n\n"
            "`/keyword opportunities`\n"
            "ดูคำค้นหาที่ใกล้ขึ้นหน้าแรก หรือคนเห็นเยอะแต่ยังไม่คลิก\n\n"
            "`/audit site`\n"
            "สแกนหาปัญหาหน้าเว็บ (Title หาย, ลิงก์เสีย, หน้าโหลดช้า)\n\n"
            "`/task list`\n"
            "ดูรายการงานที่ต้องแก้ และผลเปรียบเทียบหลังแก้ 7 / 14 / 28 วัน\n\n"
            "`/sync now`\n"
            "ดึงข้อมูลใหม่จาก Google Search Console และตรวจปัญหาทันที *(Admin)*"
        ),
        color=COLOR_INFO,
    )
    embed.set_footer(text="บอทช่วยวิเคราะห์และแนะนำเท่านั้น ไม่แก้ไขหน้าเว็บ Shopify โดยอัตโนมัติ")
    return embed

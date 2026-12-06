"""Matplotlib in-memory PNG chart generator for Discord SEO reports."""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import date, datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from utils.datetime import to_local  # noqa: E402


def render_hourly_trend_chart(
    timestamps: Sequence[datetime],
    clicks: Sequence[int],
    impressions: Sequence[int],
    *,
    tz_name: str = "Asia/Bangkok",
    title: str = "SEO Performance (Last 24 Hours)",
) -> bytes | None:
    """Render a 24-hour rolling Clicks & Impressions PNG chart with local HH:00 labels."""
    if not timestamps or len(timestamps) < 2:
        return None

    fig, ax1 = plt.subplots(figsize=(8.5, 3.8), dpi=130)
    fig.patch.set_facecolor("#1E1F22")
    ax1.set_facecolor("#2B2D31")

    labels = [
        (to_local(ts, tz_name) or ts).strftime("%H:%M") for ts in timestamps
    ]
    x = list(range(len(labels)))

    line1 = ax1.plot(x, clicks, color="#2ECC71", linewidth=2.2, marker="o", markersize=3.5, label="Clicks")
    ax1.set_ylabel("Clicks", color="#2ECC71", fontsize=9)
    ax1.tick_params(axis="y", labelcolor="#2ECC71", labelsize=8)
    ax1.tick_params(axis="x", colors="#DBDEE1", labelsize=8)
    step = max(1, len(labels) // 8)
    ax1.set_xticks(x[::step])
    ax1.set_xticklabels(labels[::step])
    ax1.grid(True, linestyle="--", alpha=0.2, color="#949BA4")

    ax2 = ax1.twinx()
    line2 = ax2.plot(
        x, impressions, color="#3498DB", linewidth=1.8, linestyle="--", label="Impressions"
    )
    ax2.set_ylabel("Impressions", color="#3498DB", fontsize=9)
    ax2.tick_params(axis="y", labelcolor="#3498DB", labelsize=8)

    ax1.set_title(title, color="#F2F3F5", fontsize=11, pad=10)

    lines = line1 + line2
    legend_labels = [line.get_label() for line in lines]
    ax1.legend(lines, legend_labels, loc="upper left", frameon=False, labelcolor="#F2F3F5", fontsize=8)

    for spine in ("top",):
        ax1.spines[spine].set_visible(False)
        ax2.spines[spine].set_visible(False)

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


def render_seo_trend_chart(
    dates: Sequence[date],
    clicks: Sequence[int],
    impressions: Sequence[int],
    *,
    title: str = "SEO Performance Trend",
) -> bytes | None:
    """Render a clean dual-axis Clicks & Impressions PNG chart in memory."""
    if not dates or len(dates) < 2:
        return None

    fig, ax1 = plt.subplots(figsize=(8.5, 3.8), dpi=130)
    fig.patch.set_facecolor("#1E1F22")
    ax1.set_facecolor("#2B2D31")

    labels = [d.strftime("%m-%d") for d in dates]
    x = list(range(len(labels)))

    line1 = ax1.plot(x, clicks, color="#2ECC71", linewidth=2.2, marker="o", markersize=4, label="Clicks")
    ax1.set_ylabel("Clicks", color="#2ECC71", fontsize=9)
    ax1.tick_params(axis="y", labelcolor="#2ECC71", labelsize=8)
    ax1.tick_params(axis="x", colors="#DBDEE1", labelsize=8)
    step = max(1, len(labels) // 7)
    ax1.set_xticks(x[::step])
    ax1.set_xticklabels(labels[::step])
    ax1.grid(True, linestyle="--", alpha=0.2, color="#949BA4")

    ax2 = ax1.twinx()
    line2 = ax2.plot(
        x, impressions, color="#3498DB", linewidth=1.8, linestyle="--", label="Impressions"
    )
    ax2.set_ylabel("Impressions", color="#3498DB", fontsize=9)
    ax2.tick_params(axis="y", labelcolor="#3498DB", labelsize=8)

    ax1.set_title(title, color="#F2F3F5", fontsize=11, pad=10)

    lines = line1 + line2
    legend_labels = [line.get_label() for line in lines]
    ax1.legend(lines, legend_labels, loc="upper left", frameon=False, labelcolor="#F2F3F5", fontsize=8)

    for spine in ("top",):
        ax1.spines[spine].set_visible(False)
        ax2.spines[spine].set_visible(False)

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()

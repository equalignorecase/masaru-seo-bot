"""Unified /settings Control Center & /setup Discord Wizard with live Gemini API quota display."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands
from pydantic import ValidationError

from app.constants import COLOR_INFO, COLOR_SUCCESS, COLOR_WARNING
from cogs.permissions import admin_role_check
from database.repositories.seo_repo import SEORepository
from ui.embeds import build_status_embed
from utils.datetime import local_today
from utils.env_manager import resolve_active_env_path, save_gsc_credentials_json
from utils.validators import extract_domain

if TYPE_CHECKING:
    from app.bot import MasaruSEOBot

logger = logging.getLogger("masaru.cogs.setup")

AUTO_CHANNELS: tuple[tuple[str, str, str], ...] = (
    ("seo-reports", "DISCORD_REPORT_CHANNEL_ID", "รายงาน SEO อัตโนมัติทุก 6 ชม. และรายสัปดาห์"),
    ("ranking-alerts", "DISCORD_ALERT_CHANNEL_ID", "แจ้งเตือนอันดับตก, Traffic ลด, Wrong URL"),
    ("ai-recommendations", "DISCORD_AI_CHANNEL_ID", "คำแนะนำจาก Gemini AI และวิเคราะห์คู่แข่ง"),
    ("seo-tasks", "DISCORD_TASK_CHANNEL_ID", "รายการงาน SEO และติดตามผล Before/After"),
    ("system-logs", "DISCORD_LOG_CHANNEL_ID", "แจ้งเตือนข้อผิดพลาดสำคัญของระบบ"),
)


def format_quota_bar(used: int, limit: int, *, width: int = 10) -> str:
    """Render a clean unicode progress bar for daily quota display."""
    if limit <= 0:
        return "░" * width + " (ปิดงบรายวัน)"
    ratio = min(1.0, max(0.0, used / limit))
    filled = round(ratio * width)
    pct = round(ratio * 100)
    return f"{'█' * filled}{'░' * (width - filled)} {pct}%"


async def build_settings_dashboard_embed(bot: MasaruSEOBot) -> discord.Embed:
    """Build ephemeral unified Settings & Gemini Quota Control Center embed."""
    s = bot.settings
    ok = "✅"
    no = "❌"
    env_file = resolve_active_env_path().name
    today = local_today(s.app_timezone)

    async with bot.db.session() as session:
        repo = SEORepository(session)
        gem_usage = await repo.get_daily_api_usage_summary("gemini", today)
        idx_used = await repo.get_daily_api_usage_count("indexing", today)

    gem_req = gem_usage["requests"]
    gem_tok = gem_usage["tokens_used"]
    gem_err = gem_usage["errors"]
    gem_budget = s.gemini_daily_request_budget
    gem_remaining = max(0, gem_budget - gem_req)
    gem_bar = format_quota_bar(gem_req, gem_budget)

    if not s.gemini_configured:
        gem_state = "⚠️ ปิดใช้งาน / ไม่มี Key (ใช้ Rule-based Fallback)"
    elif bot.gemini._circuit_breaker.is_open:
        gem_state = "🟠 พักชั่วคราว (Circuit Breaker เปิดอยู่)"
    elif gem_remaining == 0:
        gem_state = "🔴 ครบงบวันนี้แล้ว (สลับเป็น Rule-based Fallback อัตโนมัติ)"
    else:
        gem_state = "🟢 พร้อมใช้งาน"

    quota_block = (
        f"สถานะ: {gem_state}\n"
        f"ใช้ไปแล้ววันนี้: **{gem_req} / {gem_budget} ครั้ง** (เหลือ {gem_remaining} ครั้ง)\n"
        f"`{gem_bar}`\n"
        f"Tokens วันนี้: **{gem_tok:,}** | Errors วันนี้: **{gem_err}**\n"
        f"Model: `{s.gemini_model}` | Free-Tier Only: `{s.free_tier_only}`\n"
        f"URL Inspection วันนี้: `{idx_used}/{s.index_inspection_daily_budget}` | "
        f"[ดูโควตาบัญชี Google AI Studio](https://aistudio.google.com/)"
    )

    channels_summary = (
        f"Report: {f'<#{s.discord_report_channel_id}>' if s.discord_report_channel_id else no} | "
        f"Alert: {f'<#{s.discord_alert_channel_id}>' if s.discord_alert_channel_id else no}\n"
        f"AI: {f'<#{s.discord_ai_channel_id}>' if s.discord_ai_channel_id else no} | "
        f"Task: {f'<#{s.discord_task_channel_id}>' if s.discord_task_channel_id else no} | "
        f"Log: {f'<#{s.discord_log_channel_id}>' if s.discord_log_channel_id else no}\n"
        f"Admin Role: {f'<@&{s.discord_admin_role_id}>' if s.discord_admin_role_id else 'ใช้สิทธิ์ Manage Server'}"
    )

    thresholds_summary = (
        f"อันดับตก: `{s.ranking_drop_threshold}` อันดับ | "
        f"คลิกลดลง: `{s.traffic_drop_threshold}%`\n"
        f"CTR ต่ำกว่า: `{s.low_ctr_threshold * 100:.2f}%` | "
        f"คนเห็นขั้นต่ำ: `{s.min_impressions}` ครั้ง"
    )

    schedule_summary = (
        f"Timezone: `{s.app_timezone}` | "
        f"Scheduler: `{'เปิด' if s.scheduler_enabled else 'ปิด'}` | "
        f"รายงานทุก `{s.report_interval_hours}` ชม."
    )

    return build_status_embed(
        "ศูนย์ตั้งค่าบอท & โควตา Gemini API (/settings)",
        f"แก้ไขการตั้งค่าทั้งหมดได้จากปุ่มด้านล่าง บันทึกลง `{env_file}` และมีผลทันทีไม่ต้องรีสตาร์ท",
        color=COLOR_INFO,
        fields=[
            ("โควตา Gemini API วันนี้", quota_block, False),
            (
                "Website & Google Search Console",
                f"Website: {ok if s.website_url else no} `{s.website_url or 'ยังไม่ตั้งค่า'}`\n"
                f"GSC Property: {ok if s.gsc_property else no} `{s.gsc_property or 'ยังไม่ตั้งค่า'}`\n"
                f"GSC Auth ({s.gsc_auth_type}): {ok if s.gsc_configured else no} | "
                f"PageSpeed Key: {ok if s.pagespeed_api_key else 'ไม่ใส่ (โควตาฟรีทั่วไป)'}",
                False,
            ),
            ("ห้อง Discord & Admin Role", channels_summary, False),
            ("เกณฑ์แจ้งเตือน SEO (Thresholds)", thresholds_summary, True),
            ("ตารางเวลา & Timezone", schedule_summary, True),
        ],
        footer="อัปโหลดไฟล์ GSC JSON ใช้ /setup gsc-file • โควตาด้านบนคือยอดที่บอทบันทึกจริงวันนี้",
    )


class WebsiteGSCModal(discord.ui.Modal, title="ตั้งค่า Website & Google Search Console"):
    website_url: discord.ui.TextInput[WebsiteGSCModal] = discord.ui.TextInput(
        label="Website URL",
        placeholder="https://your-shopify-store.com",
        required=True,
        max_length=300,
    )
    gsc_property: discord.ui.TextInput[WebsiteGSCModal] = discord.ui.TextInput(
        label="GSC Property (sc-domain:... หรือ URL)",
        placeholder="sc-domain:your-shopify-store.com",
        required=False,
        max_length=300,
    )
    gsc_auth_type: discord.ui.TextInput[WebsiteGSCModal] = discord.ui.TextInput(
        label="GSC Auth (service_account / oauth)",
        default="service_account",
        required=True,
        max_length=32,
    )
    country: discord.ui.TextInput[WebsiteGSCModal] = discord.ui.TextInput(
        label="ประเทศเริ่มต้น (เช่น tha)",
        default="tha",
        required=True,
        max_length=10,
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__()
        self.bot = bot
        if bot.settings.website_url:
            self.website_url.default = bot.settings.website_url
        if bot.settings.gsc_property:
            self.gsc_property.default = bot.settings.gsc_property
        self.gsc_auth_type.default = bot.settings.gsc_auth_type
        self.country.default = bot.settings.gsc_default_country

    async def on_submit(self, interaction: discord.Interaction) -> None:
        auth = str(self.gsc_auth_type.value).strip().lower()
        if auth not in ("service_account", "oauth"):
            await interaction.response.send_message(
                "GSC Auth Type ต้องเป็น `service_account` หรือ `oauth`", ephemeral=True
            )
            return

        updates: dict[str, str] = {
            "WEBSITE_URL": str(self.website_url.value).strip().rstrip("/"),
            "GSC_PROPERTY": str(self.gsc_property.value).strip(),
            "GSC_AUTH_TYPE": auth,
            "GSC_DEFAULT_COUNTRY": str(self.country.value).strip().lower(),
        }
        if interaction.guild_id and not self.bot.settings.discord_guild_id:
            updates["DISCORD_GUILD_ID"] = str(interaction.guild_id)

        try:
            await self.bot.apply_runtime_config_updates(updates)
        except ValidationError as exc:
            await interaction.response.send_message(f"ค่าที่กรอกไม่ถูกต้อง: {exc}", ephemeral=True)
            return

        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=SettingsControlCenterView(self.bot),
        )


class APIKeysModal(discord.ui.Modal, title="ตั้งค่า Gemini AI & PageSpeed Keys"):
    gemini_key: discord.ui.TextInput[APIKeysModal] = discord.ui.TextInput(
        label="GEMINI_API_KEY (เว้นว่างถ้าไม่เปลี่ยน)",
        placeholder="AIza...",
        required=False,
        max_length=200,
    )
    gemini_model: discord.ui.TextInput[APIKeysModal] = discord.ui.TextInput(
        label="GEMINI_MODEL (Free-tier)",
        default="gemini-2.5-flash",
        required=True,
        max_length=80,
    )
    gemini_budget: discord.ui.TextInput[APIKeysModal] = discord.ui.TextInput(
        label="Gemini Daily Budget (ครั้ง/วัน)",
        default="30",
        required=True,
        max_length=10,
    )
    pagespeed_key: discord.ui.TextInput[APIKeysModal] = discord.ui.TextInput(
        label="PAGESPEED_API_KEY (ไม่บังคับ)",
        placeholder="AIza...",
        required=False,
        max_length=200,
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__()
        self.bot = bot
        self.gemini_model.default = bot.settings.gemini_model
        self.gemini_budget.default = str(bot.settings.gemini_daily_request_budget)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        updates: dict[str, str] = {
            "GEMINI_MODEL": str(self.gemini_model.value).strip(),
            "GEMINI_DAILY_REQUEST_BUDGET": str(self.gemini_budget.value).strip(),
        }
        g_key = str(self.gemini_key.value).strip()
        if g_key:
            updates["GEMINI_API_KEY"] = g_key
        p_key = str(self.pagespeed_key.value).strip()
        if p_key:
            updates["PAGESPEED_API_KEY"] = p_key

        try:
            await self.bot.apply_runtime_config_updates(updates)
        except ValidationError as exc:
            await interaction.response.send_message(
                f"ตั้งค่าไม่สำเร็จ (ตรวจสอบ Free-tier Model หรือตัวเลข Budget): {exc}",
                ephemeral=True,
            )
            return

        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=SettingsControlCenterView(self.bot),
        )


class ThresholdsModal(discord.ui.Modal, title="ตั้งค่าเกณฑ์แจ้งเตือน SEO"):
    ranking_drop: discord.ui.TextInput[ThresholdsModal] = discord.ui.TextInput(
        label="อันดับตกกี่ตำแหน่งถึงแจ้งเตือน",
        default="3",
        required=True,
        max_length=10,
    )
    traffic_drop: discord.ui.TextInput[ThresholdsModal] = discord.ui.TextInput(
        label="ยอดคลิกลดลงกี่ % ถึงแจ้งเตือน",
        default="30",
        required=True,
        max_length=10,
    )
    low_ctr: discord.ui.TextInput[ThresholdsModal] = discord.ui.TextInput(
        label="CTR ต่ำกว่าเท่าไร (เช่น 0.01 = 1%)",
        default="0.01",
        required=True,
        max_length=10,
    )
    min_impressions: discord.ui.TextInput[ThresholdsModal] = discord.ui.TextInput(
        label="จำนวนคนเห็นขั้นต่ำ (Impressions)",
        default="200",
        required=True,
        max_length=12,
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__()
        self.bot = bot
        self.ranking_drop.default = str(bot.settings.ranking_drop_threshold)
        self.traffic_drop.default = str(bot.settings.traffic_drop_threshold)
        self.low_ctr.default = str(bot.settings.low_ctr_threshold)
        self.min_impressions.default = str(bot.settings.min_impressions)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        updates = {
            "RANKING_DROP_THRESHOLD": str(self.ranking_drop.value).strip(),
            "TRAFFIC_DROP_THRESHOLD": str(self.traffic_drop.value).strip(),
            "LOW_CTR_THRESHOLD": str(self.low_ctr.value).strip(),
            "MIN_IMPRESSIONS": str(self.min_impressions.value).strip(),
        }
        try:
            await self.bot.apply_runtime_config_updates(updates)
        except ValidationError as exc:
            await interaction.response.send_message(f"ค่าเกณฑ์ไม่ถูกต้อง: {exc}", ephemeral=True)
            return

        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=SettingsControlCenterView(self.bot),
        )


class ScheduleTimezoneModal(discord.ui.Modal, title="ตั้งค่าตารางเวลา & Timezone"):
    timezone: discord.ui.TextInput[ScheduleTimezoneModal] = discord.ui.TextInput(
        label="Timezone (เช่น Asia/Bangkok)",
        default="Asia/Bangkok",
        required=True,
        max_length=64,
    )
    interval_hours: discord.ui.TextInput[ScheduleTimezoneModal] = discord.ui.TextInput(
        label="รอบรายงานอัตโนมัติ (1-24 ชม.)",
        default="6",
        required=True,
        max_length=5,
    )
    scheduler_enabled: discord.ui.TextInput[ScheduleTimezoneModal] = discord.ui.TextInput(
        label="เปิด Scheduler (true / false)",
        default="true",
        required=True,
        max_length=10,
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__()
        self.bot = bot
        self.timezone.default = bot.settings.app_timezone
        self.interval_hours.default = str(bot.settings.report_interval_hours)
        self.scheduler_enabled.default = "true" if bot.settings.scheduler_enabled else "false"

    async def on_submit(self, interaction: discord.Interaction) -> None:
        tz_val = str(self.timezone.value).strip()
        try:
            ZoneInfo(tz_val)
        except ZoneInfoNotFoundError:
            await interaction.response.send_message(
                f"Timezone ไม่ถูกต้อง: `{tz_val}` (ตัวอย่าง: `Asia/Bangkok`)", ephemeral=True
            )
            return

        sched_str = str(self.scheduler_enabled.value).strip().lower()
        if sched_str not in ("true", "false"):
            await interaction.response.send_message(
                "เปิด Scheduler ต้องเป็น `true` หรือ `false`", ephemeral=True
            )
            return

        updates = {
            "APP_TIMEZONE": tz_val,
            "REPORT_INTERVAL_HOURS": str(self.interval_hours.value).strip(),
            "SCHEDULER_ENABLED": sched_str,
        }
        try:
            await self.bot.apply_runtime_config_updates(updates)
        except ValidationError as exc:
            await interaction.response.send_message(f"ตั้งค่าเวลาไม่ถูกต้อง: {exc}", ephemeral=True)
            return

        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=SettingsControlCenterView(self.bot),
        )


class ChannelPickerView(discord.ui.View):
    """Sub-view allowing admin to map existing channels or auto-create the 5 SEO channels."""

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__(timeout=900.0)
        self.bot = bot
        self.selected_env_key = "DISCORD_REPORT_CHANNEL_ID"

    @discord.ui.select(
        placeholder="เลือกประเภทห้องที่ต้องการกำหนด...",
        options=[
            discord.SelectOption(label="Report Channel (#seo-reports)", value="DISCORD_REPORT_CHANNEL_ID", default=True),
            discord.SelectOption(label="Alert Channel (#ranking-alerts)", value="DISCORD_ALERT_CHANNEL_ID"),
            discord.SelectOption(label="AI Channel (#ai-recommendations)", value="DISCORD_AI_CHANNEL_ID"),
            discord.SelectOption(label="Task Channel (#seo-tasks)", value="DISCORD_TASK_CHANNEL_ID"),
            discord.SelectOption(label="System Logs (#system-logs)", value="DISCORD_LOG_CHANNEL_ID"),
        ],
    )
    async def pick_type(
        self, interaction: discord.Interaction, select: discord.ui.Select[ChannelPickerView]
    ) -> None:
        self.selected_env_key = select.values[0]
        await interaction.response.defer()

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text],
        placeholder="เลือก Text Channel ที่มีอยู่แล้วใน Server...",
    )
    async def pick_channel(
        self,
        interaction: discord.Interaction,
        select: discord.ui.ChannelSelect[ChannelPickerView],
    ) -> None:
        ch = select.values[0]
        updates = {self.selected_env_key: str(ch.id)}
        if interaction.guild_id and not self.bot.settings.discord_guild_id:
            updates["DISCORD_GUILD_ID"] = str(interaction.guild_id)
        await self.bot.apply_runtime_config_updates(updates)
        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=self,
        )

    @discord.ui.button(
        label="สร้างหมวดหมู่ & 5 ห้อง SEO อัตโนมัติ",
        style=discord.ButtonStyle.success,
    )
    async def auto_create_channels(
        self, interaction: discord.Interaction, _button: discord.ui.Button[ChannelPickerView]
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("ต้องเรียกใช้ภายใน Discord Server", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        try:
            category = discord.utils.get(guild.categories, name="MASARU SEO")
            if category is None:
                category = await guild.create_category("MASARU SEO")

            updates: dict[str, str] = {"DISCORD_GUILD_ID": str(guild.id)}
            created_names: list[str] = []
            for ch_name, env_key, topic in AUTO_CHANNELS:
                existing = discord.utils.get(category.text_channels, name=ch_name)
                if existing is None:
                    existing = await guild.create_text_channel(
                        name=ch_name, category=category, topic=topic
                    )
                    created_names.append(f"#{ch_name}")
                updates[env_key] = str(existing.id)

            await self.bot.apply_runtime_config_updates(updates)
            await interaction.edit_original_response(
                embed=await build_settings_dashboard_embed(self.bot),
                view=SettingsControlCenterView(self.bot),
            )
            msg = (
                f"สร้างและผูกห้องเรียบร้อยแล้ว: {', '.join(created_names)}"
                if created_names
                else "ผูกห้อง SEO ทั้ง 5 ห้องที่มีอยู่แล้วเรียบร้อย"
            )
            await interaction.followup.send(msg, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(
                "บอทไม่มีสิทธิ์ `Manage Channels` กรุณาให้สิทธิ์บอทก่อน หรือเลือกห้องที่มีอยู่แล้วจากเมนูด้านบน",
                ephemeral=True,
            )

    @discord.ui.button(label="กลับหน้าหลัก /settings", style=discord.ButtonStyle.secondary)
    async def back_main(
        self, interaction: discord.Interaction, _button: discord.ui.Button[ChannelPickerView]
    ) -> None:
        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=SettingsControlCenterView(self.bot),
        )


class SettingsControlCenterView(discord.ui.View):
    """Unified ephemeral Control Center for all bot settings and live Gemini quota."""

    def __init__(self, bot: MasaruSEOBot) -> None:
        super().__init__(timeout=900.0)
        self.bot = bot

    @discord.ui.button(label="Website & GSC", style=discord.ButtonStyle.primary, row=0)
    async def btn_website(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.send_modal(WebsiteGSCModal(self.bot))

    @discord.ui.button(label="AI & API Keys", style=discord.ButtonStyle.primary, row=0)
    async def btn_keys(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.send_modal(APIKeysModal(self.bot))

    @discord.ui.button(label="Channels", style=discord.ButtonStyle.secondary, row=0)
    async def btn_channels(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=ChannelPickerView(self.bot),
        )

    @discord.ui.button(label="เกณฑ์แจ้งเตือน", style=discord.ButtonStyle.secondary, row=0)
    async def btn_thresholds(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.send_modal(ThresholdsModal(self.bot))

    @discord.ui.button(label="เวลา & Timezone", style=discord.ButtonStyle.secondary, row=0)
    async def btn_schedule(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.send_modal(ScheduleTimezoneModal(self.bot))

    @discord.ui.button(label="ทดสอบการเชื่อมต่อ", style=discord.ButtonStyle.success, row=1)
    async def btn_test(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        s = self.bot.settings
        checks: list[str] = []

        if s.website_url:
            try:
                domain = extract_domain(s.website_url)
                snap = await self.bot.crawler.crawl_page(
                    s.website_url, allowed_domains=[domain], check_robots=True
                )
                checks.append(
                    f"✅ Website: HTTP {snap.get('http_status')} | Title: `{(snap.get('title') or '-')[:60]}`"
                )
            except Exception as exc:
                checks.append(f"❌ Website: เข้าถึงไม่ได้ ({exc})")
        else:
            checks.append("❌ Website: ยังไม่ได้ตั้งค่า WEBSITE_URL")

        if s.gsc_configured or s.gsc_oauth_token_path or s.google_application_credentials:
            try:
                gsc_res = await self.bot.gsc.verify_connection()
                props = gsc_res["accessible_properties"]
                if gsc_res["property_matched"]:
                    checks.append(
                        f"✅ GSC: เชื่อมต่อสำเร็จ ({s.gsc_auth_type}) | Property: `{s.gsc_property}`"
                    )
                else:
                    sample = ", ".join(f"`{p}`" for p in props[:5]) or "(ไม่พบ Property)"
                    checks.append(
                        f"⚠️ GSC: Auth ผ่าน แต่ `GSC_PROPERTY` ไม่ตรงกับสิทธิ์ที่มี\n"
                        f"   Properties ที่เข้าถึงได้: {sample}"
                    )
            except Exception as exc:
                checks.append(f"❌ GSC: เชื่อมต่อไม่สำเร็จ ({exc})")
        else:
            checks.append(
                "❌ GSC: ยังไม่ตั้งค่า Credentials (รัน `python3 -m scripts.oauth_setup` หรือ `/setup gsc-file`)"
            )

        if s.gemini_configured:
            ok_gem, detail = await self.bot.gemini.verify_connection()
            checks.append(f"{'✅' if ok_gem else '❌'} Gemini AI: {detail}")
        else:
            checks.append("⚠️ Gemini AI: ยังไม่ได้ใส่ GEMINI_API_KEY (ระบบจะใช้ Rule-based Fallback)")

        embed = build_status_embed(
            "ผลการทดสอบการเชื่อมต่อ",
            "\n".join(checks),
            color=COLOR_SUCCESS if all(c.startswith("✅") for c in checks) else COLOR_WARNING,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @discord.ui.button(label="รีเฟรชโควตา", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(
        self, interaction: discord.Interaction, _button: discord.ui.Button[SettingsControlCenterView]
    ) -> None:
        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=self,
        )

    @discord.ui.select(
        cls=discord.ui.RoleSelect,
        placeholder="เลือก Admin Role สำหรับคำสั่ง /settings, /sync และ /setup...",
        row=2,
    )
    async def select_admin_role(
        self,
        interaction: discord.Interaction,
        select: discord.ui.RoleSelect[SettingsControlCenterView],
    ) -> None:
        role = select.values[0]
        updates = {"DISCORD_ADMIN_ROLE_ID": str(role.id)}
        if interaction.guild_id and not self.bot.settings.discord_guild_id:
            updates["DISCORD_GUILD_ID"] = str(interaction.guild_id)
        await self.bot.apply_runtime_config_updates(updates)
        await interaction.response.edit_message(
            embed=await build_settings_dashboard_embed(self.bot),
            view=self,
        )


# Backward-compatible alias
SetupWizardView = SettingsControlCenterView


class SetupCog(commands.Cog):
    setup_group = app_commands.Group(
        name="setup", description="ตั้งค่าบอทและอัปโหลดไฟล์ GSC Credentials (เฉพาะ Admin)"
    )

    def __init__(self, bot: MasaruSEOBot) -> None:
        self.bot = bot

    async def _open_control_center(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id and not self.bot.settings.discord_guild_id:
            await self.bot.apply_runtime_config_updates(
                {"DISCORD_GUILD_ID": str(interaction.guild_id)}
            )
            guild_obj = discord.Object(id=interaction.guild_id)
            self.bot.tree.copy_global_to(guild=guild_obj)
            await self.bot.tree.sync(guild=guild_obj)
            self.bot.tree.clear_commands(guild=None)
            await self.bot.tree.sync()

        embed = await build_settings_dashboard_embed(self.bot)
        view = SettingsControlCenterView(self.bot)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(
        name="settings",
        description="เปิดศูนย์ตั้งค่าบอททั้งหมดและดูโควตา Gemini API วันนี้ (เฉพาะ Admin)",
    )
    @admin_role_check()
    async def settings_panel(self, interaction: discord.Interaction) -> None:
        await self._open_control_center(interaction)

    @setup_group.command(name="wizard", description="เปิดศูนย์ตั้งค่าบอททั้งหมด (เหมือน /settings)")
    @admin_role_check()
    async def setup_wizard(self, interaction: discord.Interaction) -> None:
        await self._open_control_center(interaction)

    @setup_group.command(
        name="gsc-file",
        description="อัปโหลดไฟล์ Google Search Console JSON (Service Account หรือ OAuth Token)",
    )
    @admin_role_check()
    @app_commands.choices(
        auth_type=[
            app_commands.Choice(name="Service Account JSON (แนะนำ)", value="service_account"),
            app_commands.Choice(name="OAuth Token JSON", value="oauth"),
        ]
    )
    async def setup_gsc_file(
        self,
        interaction: discord.Interaction,
        file: discord.Attachment,
        auth_type: str = "service_account",
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        if not file.filename.lower().endswith(".json"):
            await interaction.followup.send("กรุณาอัปโหลดไฟล์นามสกุล `.json` เท่านั้น", ephemeral=True)
            return

        raw = await file.read()
        try:
            saved_path = save_gsc_credentials_json(raw, auth_type=auth_type)
            env_key = (
                "GOOGLE_APPLICATION_CREDENTIALS"
                if auth_type == "service_account"
                else "GSC_OAUTH_TOKEN_PATH"
            )
            await self.bot.apply_runtime_config_updates(
                {
                    "GSC_AUTH_TYPE": auth_type,
                    env_key: str(saved_path),
                }
            )
        except Exception as exc:
            await interaction.followup.send(f"บันทึกไฟล์ Credentials ไม่สำเร็จ: {exc}", ephemeral=True)
            return

        await interaction.followup.send(
            f"บันทึกไฟล์ `{auth_type}` ไว้ที่ `{saved_path.name}` (นอก Git) และโหลดเข้าบอทเรียบร้อยแล้ว",
            ephemeral=True,
        )


async def setup(bot: MasaruSEOBot) -> None:
    await bot.add_cog(SetupCog(bot))

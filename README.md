# MASARU SEO Intelligence Bot

Discord Bot สำหรับติดตาม วิเคราะห์ ตรวจสอบ และเสนอแนวทางปรับปรุง SEO ของเว็บไซต์ **MASARU Powertools** (Shopify) โดยใช้ข้อมูลจริงจาก Google Search Console, การตรวจสอบหน้าเว็บไซต์สาธารณะ (Public HTML Crawler), Google URL Inspection API, Google PageSpeed Insights และ Google Gemini AI

> **ข้อจำกัดสำคัญด้านความปลอดภัยและขอบเขตระบบ**
> - โปรเจกต์นี้ **ไม่ใช้ Shopify Admin API**, **ไม่ใช้ Shopify Access Token** และ **ไม่ได้สร้าง Shopify App**
> - ระบบมีหน้าที่ **อ่านข้อมูล วิเคราะห์ และเสนอคำแนะนำเท่านั้น** ไม่สามารถแก้ไข Title, Meta Description, เนื้อหา หรือ URL บนเว็บไซต์โดยอัตโนมัติได้
> - ผู้ใช้งานจะเป็นผู้นำคำแนะนำไปปรับปรุงบน Shopify Admin ด้วยตนเอง แล้วกดบันทึกสถานะเพื่อติดตามผล Before & After

---

## Features

- **Google Search Console Monitoring**: ซิงค์ข้อมูลรายวันแบบ Incremental และ Historical Backfill (แยก Aggregation Level: Site, Device, Keyword, URL, Keyword+URL ป้องกัน Double Counting)
- **Keyword Tracking & Automatic Discovery**: ติดตาม Keyword พร้อม Target URL, Priority, Category และค้นหา Keyword ใหม่/หน้า 2/CTR ต่ำ/Long-tail อัตโนมัติ
- **Wrong Landing Page Detection**: ตรวจจับ Keyword ที่หน้าอื่นติดอันดับแทน Target URL พร้อมคำนวณ Impression Share
- **Keyword Cannibalization Detection**: วิเคราะห์หลาย URL ที่แย่ง Impressions กันแบบมีหลักฐานประกอบและระดับความมั่นใจ
- **Deterministic SEO Rule Engine**: ตรวจจับ Ranking Drop, Traffic Drop, Low CTR, Keyword Opportunity, Wrong URL และ Technical Issues ก่อนส่งให้ AI
- **Google Gemini AI Analysis (Free-first)**: ใช้ Official `google-genai` SDK + Structured JSON Output + Pydantic Validation พร้อมระบบ Daily Request Budget และ Rule-based Fallback อัตโนมัติเมื่อเกินโควตาหรือ API ล่ม
- **Technical SEO Crawler**: Async HTML Crawler ที่เคารพ `robots.txt`, อ่าน Shopify Sitemap Index, ป้องกัน SSRF ทุก Hop และห้ามเข้าถึง `/checkout`, `/cart`, `/account`, `/admin`
- **Google Index & PageSpeed Monitoring**: ตรวจสอบ Index Status ผ่าน URL Inspection API (คุม Daily Budget + Cache 24 ชม.) และ PageSpeed Insights โดยแยก Lab Data ออกจาก Field Data อย่างชัดเจน
- **Competitor Intelligence**: วิเคราะห์หน้าเว็บไซต์สาธารณะของคู่แข่ง แยก Factual Observations ออกจาก AI Inference (ไม่สมมติอันดับ/Traffic/Backlink)
- **SEO Task Management & Before/After Tracking**: ปุ่ม Interactive บน Discord แบบ Persistent (ทำงานได้แม้หลัง Restart) พร้อมตรวจสอบการเปลี่ยน Metadata บนหน้าเว็บจริงแยกต่างหาก และประเมินผลหลังแก้ไข 7, 14 และ 28 วัน
- **Automated Scheduling**: APScheduler (Timezone `Asia/Bangkok`) รันทุก 6 ชม. (00:00, 06:00, 12:00, 18:00), ทุก 24 ชม. (03:00) และทุก 7 วัน (จันทร์ 09:00) พร้อม Notification Deduplication

---

## System Architecture

```text
Google Search Console + Public HTML Crawler + URL Inspection + PageSpeed Insights
        │
        ▼
services/ (External API clients, rate limiting, retries, SSRF protection)
        │
        ▼
database/ (SQLAlchemy 2.x Async + SQLite WAL + Alembic Migrations — 33 Tables)
        │
        ▼
engine/ (Rule Engine, Keyword/URL/Cannibalization/Opportunity/Competitor/Performance)
        │
        ▼
services/gemini.py + engine/recommendation_engine.py (Structured JSON + Fallback)
        │
        ▼
ui/ + cogs/ (Thai Discord Embeds, Persistent Buttons, Modals, Matplotlib Charts)
        │
        ▼
jobs/ (APScheduler 6h / 24h / 7d with Job Locking & Deduplicated Alerts)
```

---

## Technology Stack

- **Core**: Python 3.12+, `discord.py` 2.x, `asyncio`, `httpx`, `pydantic`, `pydantic-settings`
- **Database**: SQLite (WAL + Foreign Keys), `SQLAlchemy` 2.x, `aiosqlite`, `Alembic`
- **Google APIs**: `google-genai`, `google-auth`, `google-auth-oauthlib`, `google-api-python-client`
- **Crawler & Charts**: `beautifulsoup4`, `lxml`, `matplotlib`
- **Scheduling & QA**: `APScheduler` 3.x, `pytest`, `pytest-asyncio`, `respx`, `ruff`

---

## Installation Guide

### macOS / Linux (ตรวจทรัพยากรเครื่อง + ติดตั้ง Python/pip/.venv/DB อัตโนมัติ)
```bash
chmod +x setup.sh
./setup.sh
```

### Windows (ดับเบิลคลิกหรือรันใน PowerShell/CMD — ติดตั้ง Python 3.12 ผ่าน winget + .venv/DB อัตโนมัติ)
```powershell
.\setup.bat
```

*(ตรวจสอบทรัพยากรเครื่องอย่างเดียวโดยยังไม่ติดตั้ง: `./setup.sh --check-only` หรือ `.\setup.bat --check-only`)*

### Manual Installation & Quick Start
```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp .env.example .env        # ใส่ DISCORD_BOT_TOKEN แล้วรันได้เลย
python3 main.py             # Windows: python main.py (สลับ .venv และรัน migration ให้อัตโนมัติ)
```

---

## Configuration Guide

บอทรองรับทั้ง `.env` และ `.env.local` โดยสามารถใส่แค่ `DISCORD_BOT_TOKEN` แล้วเปิดบอทเพื่อไปตั้งค่าที่เหลือผ่านคำสั่ง **`/setup wizard`** และ **`/setup gsc-file`** ใน Discord ได้ทันที (ไม่ต้องนั่งกรอกไฟล์เองทุกบรรทัด)

> ห้าม Commit `.env`, `.env.local` หรือไฟล์ในโฟลเดอร์ `credentials/` ลง Git เด็ดขาด

1. **Discord Bot Setup**
   - สร้างแอปที่ [Discord Developer Portal](https://discord.com/developers/applications)
   - สร้าง Bot Token ใส่ใน `DISCORD_BOT_TOKEN` (ไม่ต้องขอสิทธิ์ Administrator ให้ใช้เฉพาะ `applications.commands` + `Send Messages` + `Embed Links` + `Attach Files`)
   - ใส่ `DISCORD_GUILD_ID`, `DISCORD_ADMIN_ROLE_ID` และ Channel ID อย่างน้อย `DISCORD_REPORT_CHANNEL_ID` (สามารถใช้ Channel เดียวสำหรับหลายหมวดหมู่ได้)
2. **Google Cloud & Search Console API Setup**
   - เปิดใช้งาน **Google Search Console API** ใน Google Cloud Console
   - **แบบ Service Account (แนะนำสำหรับรันบน Server/PC ตลอด 24 ชม.)**:
     - สร้าง Service Account และดาวน์โหลด JSON Key ไปเก็บใน `./credentials/gsc-service-account.json`
     - นำอีเมลของ Service Account ไปเพิ่มใน Google Search Console Property ด้วยสิทธิ์ **Restricted (Read-only)**
     - ตั้งค่า `GSC_AUTH_TYPE=service_account`, `GOOGLE_APPLICATION_CREDENTIALS=./credentials/gsc-service-account.json`, `GSC_PROPERTY=sc-domain:yourdomain.com` (หรือ URL-prefix property)
   - **แบบ OAuth 2.0 User Credentials**:
     - แบบใช้ค่าจาก `.env.local` โดยตรง: ใส่ `GOOGLE_GSC_CLIENT_ID`, `GOOGLE_GSC_CLIENT_SECRET`, `GOOGLE_GSC_REDIRECT_URI` แล้วรัน `python3 -m scripts.oauth_setup` (โหมด `--manual` จะเปิดลิงก์ให้ Login แล้ววาง URL ที่ redirect กลับใน Terminal จากนั้นระบบจะบันทึก `credentials/gsc_oauth_token.json` และอัปเดต `.env.local` ให้อัตโนมัติ)
     - หรือแบบไฟล์ JSON: รัน `python3 -m scripts.oauth_setup --client-secrets ./credentials/client_secret.json`
3. **Gemini API Setup**
   - สร้าง API Key จาก [Google AI Studio](https://aistudio.google.com/) ใส่ใน `GEMINI_API_KEY`
   - ตั้งค่า `GEMINI_MODEL=gemini-2.5-flash` (หรือ `gemini-2.5-flash-lite`) และ `FREE_TIER_ONLY=true`
4. **PageSpeed API Setup**
   - เปิดใช้งาน PageSpeed Insights API ใน Google Cloud Console และใส่ `PAGESPEED_API_KEY` (Optional แต่แนะนำเพื่อเลี่ยง Rate Limit)

---

## Database Migration

```bash
alembic upgrade head
```

สร้าง Backup ฐานข้อมูล SQLite:
```bash
python -m scripts.backup
```

---

## Slash Commands Reference

| Group | Commands | สิทธิ์ |
|---|---|---|
| `/seo` | `overview`, `report`, `compare`, `status`, `help` | สมาชิกใน Guild |
| `/keyword` | `add`, `remove`, `list`, `inspect`, `target`, `history`, `discover`, `opportunities`, `rankings`, `wrong-url`, `cannibalization` | สมาชิกใน Guild |
| `/audit` | `page`, `site`, `issues`, `links`, `metadata` | สมาชิกใน Guild |
| `/index` | `inspect`, `report`, `issues` | สมาชิกใน Guild |
| `/speed` | `test`, `report`, `history` | สมาชิกใน Guild |
| `/competitor` | `add`, `remove`, `list`, `analyze`, `compare` | สมาชิกใน Guild |
| `/ai` | `analyze`, `recommend`, `optimize` *(แนะนำเท่านั้น)*, `content-gap`, `summary` | สมาชิกใน Guild |
| `/task` | `list`, `inspect`, `start`, `fixed`, `dismiss`, `note`, `results` | สมาชิกใน Guild |
| `/setup` | `wizard`, `gsc-file` (ตั้งค่าผ่าน Discord + ปุ่มสร้าง 5 ห้อง SEO อัตโนมัติ) | Admin Role / Manage Server |
| `/settings` | `show`, `threshold`, `schedule`, `channel`, `timezone` | Admin Role เท่านั้น |
| `/sync` | `now` | Admin Role เท่านั้น |
| `/system` | `health`, `quota`, `jobs` | สมาชิกใน Guild |

---

## Scheduling & SEO Rules Configuration

- **Every 6 Hours** (`00:00, 06:00, 12:00, 18:00 Asia/Bangkok`): Sync GSC → Evaluate Rules → Deduplicated Alerts → Send Report
- **Every 24 Hours** (`03:00 Asia/Bangkok`): Batch Technical SEO Audit → Priority Index Inspection → Homepage PageSpeed → Task 7/14/28d Before & After Review
- **Every 7 Days** (`Mon 09:00 Asia/Bangkok`): Competitor Analysis → 28-day Weekly Summary → SQLite Backup
- **SEO Rule Defaults** (ปรับได้ผ่าน `.env` หรือ `/settings threshold` — เป็น Heuristics ของระบบ ไม่ใช่กฎการจัดอันดับของ Google):
  - `RANKING_DROP_THRESHOLD=3` (ตำแหน่ง)
  - `TRAFFIC_DROP_THRESHOLD=30` (%)
  - `LOW_CTR_THRESHOLD=0.01` (1%)
  - `MIN_IMPRESSIONS=200`

---

## Deployment

### Windows PC (Task Scheduler Auto-start)
1. รัน `.\scripts\setup.ps1` และตั้งค่า `.env`
2. ทดสอบรันด้วย `.\.venv\Scripts\python.exe -m app.main`
3. เปิด **Task Scheduler** → Create Task → Trigger: *At startup* → Action: `.\.venv\Scripts\python.exe` Arguments: `-m app.main` Start in: `<project_folder>` → Settings: เปิด *If the task fails, restart every 1 minute*.

### Linux Server (systemd)
1. รัน `./scripts/setup.sh` และตั้งค่า `.env`
2. สร้าง systemd service รัน `/path/to/.venv/bin/python -m app.main` พร้อม `Restart=always` และตรวจสอบสุขภาพระบบด้วย `python -m scripts.healthcheck`

---

## Testing

```bash
ruff check .
pytest
```
Unit และ Integration Tests ทั้งหมดใช้ Mock Responses (ไม่เรียก External API จริงโดยค่าเริ่มต้น)

---

## Security, API Limitations & Cost Limitations

- **Security**: ป้องกัน SSRF (ปฏิเสธ Localhost, Private IP, Link-local, Cloud Metadata `169.254.169.254`, ตรวจ DNS และตรวจทุก Redirect Hop), Redact API Key/Token ออกจาก Log และ Discord, ป้องกัน Prompt Injection จากเนื้อหาเว็บ, ไม่ใช้ `eval`/`exec`
- **API Limitations**:
  - ข้อมูล GSC Average Position ไม่ใช่ Live Ranking และอาจมีความล่าช้า 1–3 วัน (Preliminary vs Final)
  - HTML Crawler ไม่รัน JavaScript หากหน้าเว็บพึ่งพา JS Rendering ระบบจะแสดงคำเตือนแทนการสรุปว่าไม่มีข้อมูล
  - ไม่ใช้ Google Indexing API ส่งคำขอ Index สำหรับหน้าสินค้า/บทความทั่วไป
- **Cost Limitations**:
  - `FREE_TIER_ONLY=true` และ `GEMINI_DAILY_REQUEST_BUDGET` ช่วยจำกัดการเรียกใช้งานภายในซอฟต์แวร์ แต่ **ซอฟต์แวร์ไม่สามารถรับประกันการป้องกันค่าใช้จ่ายฝั่งผู้ให้บริการได้ 100%**
  - ผู้ใช้งานควรตั้ง **Google Cloud Billing Alerts / Budget Cap** และปิด Pay-as-you-go ใน Google AI Studio / Google Cloud Console หากต้องการใช้งานฟรีเท่านั้น

---

## Troubleshooting

- **บอทเริ่มไม่ได้เพราะ Configuration Error**: ตรวจสอบข้อความแจ้งเตือนใน Console เช่น `DEMO_MODE=true` ใน `APP_ENV=production` หรือ `GEMINI_MODEL` ไม่อยู่ใน Free-tier allowlist
- **Slash Commands ไม่ขึ้นใน Discord**: ตรวจสอบ `DISCORD_GUILD_ID` และสิทธิ์ `applications.commands` ตอนเชิญบอทเข้า Server
- **Gemini AI แสดง Rule-based Fallback**: ตรวจสอบ `/system quota` ว่าครบ `GEMINI_DAILY_REQUEST_BUDGET` หรือยัง หรือเช็ก `GEMINI_API_KEY`

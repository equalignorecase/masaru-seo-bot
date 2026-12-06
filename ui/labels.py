"""Plain-Thai human-friendly labels and action hints for all Discord embeds and alerts."""

from __future__ import annotations

SEVERITY_TH: dict[str, str] = {
    "critical": "วิกฤต (รีบแก้ไข)",
    "high": "สูง (ควรรีบตรวจสอบ)",
    "warning": "ปานกลาง (ควรปรับปรุง)",
    "info": "แนะนำเพิ่มเติม",
}

ISSUE_TYPE_TH: dict[str, str] = {
    "ranking_drop": "อันดับบน Google ตกลง",
    "traffic_drop": "คนเข้าเว็บลดลงมาก",
    "low_ctr": "คนเห็นเยอะแต่ไม่คลิก (CTR ต่ำ)",
    "keyword_opportunity": "คำค้นหาอยู่หน้า 2 (ใกล้ขึ้นหน้าแรก)",
    "wrong_landing_page": "คำค้นหาติดอันดับผิดหน้า",
    "cannibalization": "หลายหน้าแย่งอันดับคำค้นหาเดียวกัน",
    "missing_title": "หน้าเว็บไม่มีหัวข้อ (Title)",
    "missing_meta_description": "หน้าเว็บไม่มีคำอธิบาย (Meta Description)",
    "duplicate_title": "หลายหน้าใช้ Title ซ้ำกัน",
    "duplicate_description": "หลายหน้าใช้คำอธิบายซ้ำกัน",
    "broken_internal_link": "พบลิงก์เสียภายในเว็บ",
    "redirect_chain": "ลิงก์ส่งต่อหลายทอด (Redirect Chain)",
    "missing_canonical": "ไม่มีแท็ก Canonical",
    "canonical_conflict": "แท็ก Canonical ขัดแย้งกัน",
    "unexpected_noindex": "หน้าเว็บถูกสั่งห้ามติด Google (Noindex)",
    "sitemap_issue": "พบปัญหาใน Sitemap",
    "structured_data_error": "โค้ดข้อมูลสินค้า (JSON-LD) ผิดพลาด",
    "slow_page_performance": "หน้าเว็บโหลดช้า",
    "indexing_issue": "หน้าเว็บมีปัญหาการติด Google (Index)",
    "metadata_optimization": "ปรับปรุง Title และคำอธิบาย",
    "manual_ai_analysis": "วิเคราะห์ SEO ด้วย AI",
}

ISSUE_ACTION_HINT_TH: dict[str, str] = {
    "low_ctr": (
        "เว็บติดหน้าแรกแล้วแต่คนยังไม่กดเข้า — กดปุ่ม **ให้ AI ช่วยคิดวิธีแก้** ด้านล่าง "
        "เพื่อรับ Title และคำอธิบายใหม่ที่ดึงดูดคนคลิกมากขึ้น แล้วนำไปแก้บน Shopify"
    ),
    "ranking_drop": (
        "อันดับคำค้นหานี้ตกลงจากเดิม — กดปุ่ม **ให้ AI ช่วยคิดวิธีแก้** ด้านล่าง "
        "และตรวจสอบเนื้อหา/ลิงก์ภายในของหน้าสินค้าหรือหมวดหมู่ที่เกี่ยวข้อง"
    ),
    "traffic_drop": (
        "ยอดคนคลิกเข้าเว็บรวมลดลงอย่างเห็นได้ชัด — ใช้ `/keyword rankings` "
        "และ `/audit site` เพื่อตรวจว่าหน้าหลักหลุดอันดับหรือมีปัญหาเทคนิคหรือไม่"
    ),
    "keyword_opportunity": (
        "คำค้นหานี้อยู่หน้า 2 ของ Google มีโอกาสผลักขึ้นหน้าแรก — กดปุ่ม **ให้ AI ช่วยคิดวิธีแก้** "
        "เพื่อเพิ่มเนื้อหาและลิงก์ภายในไปยังหน้าสินค้าเป้าหมาย"
    ),
    "wrong_landing_page": (
        "Google ดันหน้าอื่นขึ้นแทนหน้าที่ต้องการ — ปรับ Title/เนื้อหาของหน้าเป้าหมาย "
        "และเพิ่มลิงก์ภายในจากหน้าที่ติดอันดับแทนมายังหน้าเป้าหมาย (อย่าเพิ่งลบหน้า)"
    ),
    "cannibalization": (
        "มีหลายหน้าแข่งกันเองบนคำค้นหาเดียวกัน — ตรวจ Search Intent และวางลิงก์ภายในให้ชัดเจนว่าหน้าไหนเป็นหน้าหลัก"
    ),
}

TASK_STATUS_TH: dict[str, str] = {
    "pending": "รอดำเนินการ",
    "in_progress": "กำลังแก้ไข",
    "fixed": "แก้ไขแล้ว",
    "monitoring": "กำลังติดตามผล (7/14/28 วัน)",
    "completed": "เสร็จสมบูรณ์",
    "dismissed": "ข้ามรายการ",
}

OPPORTUNITY_TYPE_TH: dict[str, str] = {
    "low_ctr_opportunity": "ติดหน้าแรกแต่คนยังไม่คลิก",
    "page_2_opportunity": "อยู่หน้า 2 ใกล้ขึ้นหน้าแรก",
    "emerging_keyword": "คำค้นหากำลังมาแรง",
    "long_tail_opportunity": "คำค้นหาเฉพาะเจาะจง",
    "quick_win": "โอกาสเพิ่มคนเข้าเว็บเร็ว",
}


def label_severity(severity: str) -> str:
    return SEVERITY_TH.get(severity.lower(), severity)


def label_issue_type(issue_type: str) -> str:
    return ISSUE_TYPE_TH.get(issue_type.lower(), issue_type)


def label_task_status(status: str) -> str:
    return TASK_STATUS_TH.get(status.lower(), status)


def label_opportunity_type(opp_type: str) -> str:
    return OPPORTUNITY_TYPE_TH.get(opp_type.lower(), opp_type)


def action_hint_for_issue(issue_type: str) -> str:
    return ISSUE_ACTION_HINT_TH.get(
        issue_type.lower(),
        "กดปุ่ม **ให้ AI ช่วยคิดวิธีแก้** ด้านล่างเพื่อรับคำแนะนำเป็นขั้นตอนสำหรับนำไปปรับบน Shopify",
    )

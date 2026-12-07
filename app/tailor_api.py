import hashlib
import html as html_lib
import ipaddress
import json
import socket
from urllib.parse import urlparse
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx
import psycopg2
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

DB_PATH = Path(os.environ.get("DB_PATH", "/app/data/jobs.db"))
MASTER_CV_PATH = Path(os.environ.get("MASTER_CV_PATH", "/app/data/master_cv.json"))
DEFAULT_MASTER_CV_PATH = Path("/app/default_master_cv.json")
N8N_BASE_URL = os.environ.get("N8N_BASE_URL", "http://n8n:5678").rstrip("/")
N8N_TAILOR_WEBHOOK = os.environ.get("N8N_TAILOR_WEBHOOK_URL", f"{N8N_BASE_URL}/webhook/sciscout-tailor-audit")
RR_DB_URL = os.environ.get("REACTIVE_RESUME_DB_URL", "")
RR_PUBLIC_URL = os.environ.get("REACTIVE_RESUME_PUBLIC_URL", "").rstrip("/")
RR_USERNAME = os.environ.get("REACTIVE_RESUME_USERNAME", "").strip().lower()

router = APIRouter()


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    return con


def init_tailor_tables():
    with _db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS tailored_applications (
                job_id TEXT PRIMARY KEY,
                tier TEXT NOT NULL DEFAULT 'balanced',
                passed INTEGER NOT NULL DEFAULT 0,
                confidence_score INTEGER NOT NULL DEFAULT 0,
                total_usd REAL NOT NULL DEFAULT 0,
                packet_json TEXT NOT NULL,
                rr_resume_id TEXT DEFAULT '',
                rr_editor_url TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS application_funnel (
                job_id TEXT PRIMARY KEY,
                stage TEXT NOT NULL DEFAULT 'new',
                applied_at TEXT DEFAULT '',
                interview_date TEXT DEFAULT '',
                interview_notes TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interview_preps (
                job_id TEXT PRIMARY KEY,
                model TEXT NOT NULL DEFAULT '',
                est_usd REAL NOT NULL DEFAULT 0,
                prep_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rejection_analyses (
                job_id TEXT PRIMARY KEY,
                primary_cause TEXT NOT NULL DEFAULT 'unknown',
                summary TEXT NOT NULL DEFAULT '',
                underemphasized_json TEXT NOT NULL DEFAULT '[]',
                genuine_gaps_json TEXT NOT NULL DEFAULT '[]',
                tailoring_lessons_json TEXT NOT NULL DEFAULT '[]',
                model TEXT NOT NULL DEFAULT '',
                est_usd REAL NOT NULL DEFAULT 0,
                analyzed_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rejection_feedback_emails (
                job_id TEXT PRIMARY KEY,
                to_email TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT 'en',
                model TEXT NOT NULL DEFAULT '',
                est_usd REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS learned_search_signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT UNIQUE NOT NULL,
                source_url TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                institution TEXT NOT NULL DEFAULT '',
                track TEXT NOT NULL DEFAULT '',
                ba_queries_json TEXT NOT NULL DEFAULT '[]',
                js_queries_json TEXT NOT NULL DEFAULT '[]',
                role_keywords_json TEXT NOT NULL DEFAULT '[]',
                learning_summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS score_calibrations (
                job_id TEXT PRIMARY KEY,
                ai_score_pct INTEGER NOT NULL,
                suggested_pct INTEGER NOT NULL,
                delta_pct INTEGER NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                institution TEXT NOT NULL DEFAULT '',
                track TEXT NOT NULL DEFAULT '',
                work_mode TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            """
        )
        cols = [r["name"] for r in con.execute("PRAGMA table_info(tailored_applications)").fetchall()]
        if "rr_cover_letter_id" not in cols:
            con.execute("ALTER TABLE tailored_applications ADD COLUMN rr_cover_letter_id TEXT DEFAULT ''")
        if "rr_cover_letter_url" not in cols:
            con.execute("ALTER TABLE tailored_applications ADD COLUMN rr_cover_letter_url TEXT DEFAULT ''")
        con.commit()


init_tailor_tables()


def load_master_cv() -> dict:
    if not MASTER_CV_PATH.exists() and DEFAULT_MASTER_CV_PATH.exists():
        MASTER_CV_PATH.parent.mkdir(parents=True, exist_ok=True)
        MASTER_CV_PATH.write_text(DEFAULT_MASTER_CV_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    if not MASTER_CV_PATH.exists():
        raise HTTPException(404, "Canonical Master CV not found")
    return json.loads(MASTER_CV_PATH.read_text(encoding="utf-8"))


def _uid() -> str:
    return str(uuid.uuid4())


def _sec_defaults(icon: str, title: str = "") -> dict:
    return {
        "title": title,
        "icon": icon,
        "columns": 1,
        "hidden": False,
        "showHeading": True,
        "keepTogether": False,
        "startOnNewPage": False,
    }



# --- Curated ATS-Safe Template Catalog (Strictly Sorted: Industry vs Academic) ---
ATS_TEMPLATE_CATALOG = {
    # 🏢 INDUSTRY & BUSINESS (7 ATS-Safe 1-Column Templates — zero academic bloat)
    "industry-rhyhorn": {
        "id": "industry-rhyhorn",
        "category": "industry",
        "label": "Rhyhorn Executive — Modern Biotech / CRO (Default)",
        "best_for": "Biotech, Pharma, CRO & Corporate roles",
        "base_template": "rhyhorn",
        "primary": "rgba(15, 118, 110, 1)",
        "accent_hex": "#0f766e",
        "body_font": "Inter",
        "head_font": "Inter",
        "ats_safe": True,
    },
    "industry-onyx": {
        "id": "industry-onyx",
        "category": "industry",
        "label": "Onyx Corporate — Swiss / Pharma Standard",
        "best_for": "Big Pharma, Medtech & Enterprise ATS",
        "base_template": "onyx",
        "primary": "rgba(30, 41, 59, 1)",
        "accent_hex": "#1e293b",
        "body_font": "IBM Plex Sans",
        "head_font": "IBM Plex Sans",
        "ats_safe": True,
    },
    "industry-kakuna": {
        "id": "industry-kakuna",
        "category": "industry",
        "label": "Kakuna Minimal — Ultra-Compact 1-2p ATS",
        "best_for": "High-density recruiter scan & fast ATS parsing",
        "base_template": "kakuna",
        "primary": "rgba(29, 78, 216, 1)",
        "accent_hex": "#1d4ed8",
        "body_font": "Source Sans 3",
        "head_font": "Source Sans 3",
        "ats_safe": True,
    },
    "industry-meowth": {
        "id": "industry-meowth",
        "category": "industry",
        "label": "Meowth Modern — Data / AI / Tech Biotech",
        "best_for": "Computational Biology, AI & Bioinformatics Industry",
        "base_template": "meowth",
        "primary": "rgba(67, 56, 202, 1)",
        "accent_hex": "#4338ca",
        "body_font": "Inter",
        "head_font": "Inter",
        "ats_safe": True,
    },
    "industry-porygon": {
        "id": "industry-porygon",
        "category": "industry",
        "label": "Porygon Structured — Clinical Ops & PM",
        "best_for": "Clinical Trial Management, CRO & Scientific PM",
        "base_template": "porygon",
        "primary": "rgba(4, 120, 87, 1)",
        "accent_hex": "#047857",
        "body_font": "Plus Jakarta Sans",
        "head_font": "Plus Jakarta Sans",
        "ats_safe": True,
    },
    "industry-scizor": {
        "id": "industry-scizor",
        "category": "industry",
        "label": "Scizor Sharp — Senior / Lead & Consulting",
        "best_for": "Team Lead, Principal Scientist & Life Sciences Consulting",
        "base_template": "scizor",
        "primary": "rgba(3, 105, 161, 1)",
        "accent_hex": "#0369a1",
        "body_font": "DM Sans",
        "head_font": "DM Sans",
        "ats_safe": True,
    },
    "industry-persian": {
        "id": "industry-persian",
        "category": "industry",
        "label": "Persian Classic — DACH / German Corporate",
        "best_for": "Traditional German Mittelstand & Diagnostics",
        "base_template": "persian",
        "primary": "rgba(51, 65, 85, 1)",
        "accent_hex": "#334155",
        "body_font": "Lato",
        "head_font": "Lato",
        "ats_safe": True,
    },
    # 🎓 ACADEMIC & RESEARCH (5 ATS-Safe 1-Column Templates — Publications, Grants, Teaching, Referees)
    "academic-bronzor": {
        "id": "academic-bronzor",
        "category": "academic",
        "label": "Bronzor Scholar — Classic Postdoc / Research (Default)",
        "best_for": "Postdoc, Research Scientist & Academic Committees",
        "base_template": "bronzor",
        "primary": "rgba(30, 58, 138, 1)",
        "accent_hex": "#1e3a8a",
        "body_font": "Source Sans 3",
        "head_font": "Source Serif 4",
        "ats_safe": True,
    },
    "academic-lapras": {
        "id": "academic-lapras",
        "category": "academic",
        "label": "Lapras Institute — Max Planck / Helmholtz",
        "best_for": "Max Planck, Helmholtz, Leibniz & Core Facilities",
        "base_template": "lapras",
        "primary": "rgba(15, 118, 110, 1)",
        "accent_hex": "#0f766e",
        "body_font": "Source Sans 3",
        "head_font": "Merriweather",
        "ats_safe": True,
    },
    "academic-smeargle": {
        "id": "academic-smeargle",
        "category": "academic",
        "label": "Smeargle Editorial — Fellowship & Group Leader",
        "best_for": "Grants, Fellowships, PI & Senior Research Staff",
        "base_template": "smeargle",
        "primary": "rgba(30, 41, 59, 1)",
        "accent_hex": "#1e293b",
        "body_font": "Inter",
        "head_font": "Lora",
        "ats_safe": True,
    },
    "academic-onyx": {
        "id": "academic-onyx",
        "category": "academic",
        "label": "Onyx Academic — High-Density Publication CV",
        "best_for": "Extensive publication & grant track records",
        "base_template": "onyx",
        "primary": "rgba(30, 64, 175, 1)",
        "accent_hex": "#1e40af",
        "body_font": "IBM Plex Sans",
        "head_font": "IBM Plex Serif",
        "ats_safe": True,
    },
    "academic-persian": {
        "id": "academic-persian",
        "category": "academic",
        "label": "Persian University — Klinikum / Faculty",
        "best_for": "Universitätsklinikum (TUM/LMU/Charité) & Faculty",
        "base_template": "persian",
        "primary": "rgba(23, 37, 84, 1)",
        "accent_hex": "#172554",
        "body_font": "Lato",
        "head_font": "Source Serif 4",
        "ats_safe": True,
    },
}


def resolve_template_preset(cv_style: str, template_preset: Optional[str] = None) -> dict:
    if template_preset and template_preset in ATS_TEMPLATE_CATALOG:
        return ATS_TEMPLATE_CATALOG[template_preset]
    return ATS_TEMPLATE_CATALOG["academic-bronzor" if cv_style == "academic" else "industry-rhyhorn"]

def _clean_text(s: str) -> str:
    txt = str(s or "")
    txt = re.sub(r"\s*\[(?:BASICS|PUB-METRICS|[A-Z]+-\d+[a-z]?)(?:\s*,\s*(?:BASICS|PUB-METRICS|[A-Z]+-\d+[a-z]?))*\]", "", txt)
    txt = re.sub(r"\s+([.,;:])", r"\1", txt)
    txt = re.sub(r"\s{2,}", " ", txt).strip()
    return txt


def _clamp_headline(raw: str, max_len: int = 92) -> tuple[str, bool]:
    h = _clean_text(raw)
    if len(h) <= max_len:
        return h, False
    parts = [p.strip() for p in re.split(r"\s*[|·•—]\s*", h) if p.strip()]
    out = ""
    for p in parts:
        cand = f"{out} | {p}" if out else p
        if len(cand) <= max_len:
            out = cand
        else:
            break
    if not out:
        out = h[:max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-|")
    return out, True


def _clean_skill_keywords(items: list, max_items: int = 7, max_len: int = 48) -> tuple[list[str], bool]:
    changed = False
    out = []
    seen = set()
    for raw in items or []:
        t = _clean_text(raw)
        if not t:
            continue
        if len(t) > max_len:
            # Strip overly verbose parenthetical explanations inside skill tags
            shortened = re.sub(r"\s*\([^)]{18,}\)", "", t).strip()
            if len(shortened) > max_len:
                shortened = shortened[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
            t = shortened
            changed = True
        kl = t.lower()
        if t and kl not in seen:
            seen.add(kl)
            out.append(t)
        if len(out) >= max_items:
            if len(items or []) > max_items:
                changed = True
            break
    return out, changed


def _clamp_sentences(text: str, max_chars: int = 440) -> tuple[str, bool]:
    t = _clean_text(text)
    if len(t) <= max_chars:
        return t, False
    sents = re.split(r"(?<=[.!?])\s+", t)
    out = ""
    for s in sents:
        cand = f"{out} {s}".strip() if out else s
        if len(cand) <= max_chars:
            out = cand
        else:
            break
    if not out:
        out = t[:max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "."
    return out, True


def _est_section_mm(sec_id: str, data: dict, font_pt: float, line_h: float) -> float:
    """Estimate vertical height in mm on a full-width A4 single-column page (~182mm content width)."""
    chars_per_line = max(72, int(106 * (9.5 / font_pt)))
    line_mm = font_pt * 0.3528 * line_h
    if sec_id == "summary":
        html_c = (data.get("summary") or {}).get("content", "")
        paras = re.findall(r"<p>(.*?)</p>", html_c, re.S)
        lis = re.findall(r"<li>(.*?)</li>", html_c, re.S)
        h = 9.0
        for p in paras:
            plain = re.sub(r"<[^>]+>", "", p)
            h += max(1, (len(plain) // chars_per_line) + 1) * line_mm + 2.0
        for li in lis:
            plain = re.sub(r"<[^>]+>", "", li)
            h += max(1, (len(plain) // (chars_per_line - 6)) + 1) * line_mm + 1.2
        return h + 3.0
    sec = (data.get("sections") or {}).get(sec_id) or {}
    if sec.get("hidden") or not sec.get("items"):
        return 0.0
    items = sec["items"]
    h = 9.5
    if sec_id == "experience":
        for it in items:
            h += 10.5
            for li in re.findall(r"<li>(.*?)</li>", it.get("description", ""), re.S):
                plain = re.sub(r"<[^>]+>", "", li)
                h += max(1, (len(plain) // (chars_per_line - 6)) + 1) * line_mm + 1.0
            h += 2.5
    elif sec_id == "skills":
        for it in items:
            kw_str = ", ".join(it.get("keywords") or [])
            lines = max(1, ((len(it.get("name", "")) + len(kw_str) + 4) // chars_per_line) + 1)
            h += lines * line_mm + 2.2
    elif sec_id == "education":
        for it in items:
            h += 11.0
            if it.get("description"):
                plain = re.sub(r"<[^>]+>", "", it["description"])
                h += max(1, (len(plain) // chars_per_line) + 1) * line_mm + 1.5
            h += 2.0
    elif sec_id == "languages":
        cols = max(1, int(sec.get("columns") or 1))
        rows = (len(items) + cols - 1) // cols
        h += rows * (line_mm + 3.0)
    elif sec_id == "publications":
        for it in items:
            plain = f"{it.get('title','')} {it.get('publisher','')}"
            h += max(1, (len(plain) // chars_per_line) + 1) * line_mm + 3.5
    elif sec_id in ("awards", "volunteer", "references"):
        for it in items:
            plain = re.sub(r"<[^>]+>", "", f"{it.get('title','')} {it.get('name','')} {it.get('position','')} {it.get('description','')}")
            h += max(1, (len(plain) // chars_per_line) + 1) * line_mm + 4.5
    return h + 3.0


def _auto_paginate_and_audit(data: dict, style: str, fixes: list[str]) -> dict:
    """Formatting & Layout Layer: guarantees Page 1 always contains Summary + Experience cleanly without half-empty pages or A4 clipping."""
    page_cfg = data["metadata"]["page"]
    typo = data["metadata"]["typography"]["body"]
    font_pt = float(typo["fontSize"])
    line_h = float(typo["lineHeight"])
    usable_h = 297.0 - 2.0 * float(page_cfg["marginY"]) - 10.0  # ~263mm safe height
    header_h = 24.0

    # Ensure Page 1 (header + summary + experience) NEVER overflows and NEVER leaves Page 1 half-empty!
    def p1_height():
        return header_h + _est_section_mm("summary", data, font_pt, line_h) + _est_section_mm("experience", data, font_pt, line_h)

    if p1_height() > usable_h:
        font_pt = 9.0
        line_h = 1.35
        typo["fontSize"] = font_pt
        typo["lineHeight"] = line_h
        page_cfg["gapY"] = 4
        page_cfg["marginY"] = 11
        usable_h = 297.0 - 2.0 * float(page_cfg["marginY"]) - 10.0
        fixes.append("Tightened typography to 9.0pt / 1.35 line-height so Profile + Experience fit cleanly on Page 1")

    # Progressive non-destructive bullet trim on older roles so Page 1 fits cleanly (~80-95%)
    if p1_height() > usable_h:
        exp_items = data["sections"]["experience"]["items"]
        if style == "industry" and len(exp_items) > 4:
            del exp_items[4:]
            fixes.append("Kept top 4 most relevant roles on Industry CV for crisp 2-page balance")
        trimmed = False
        for idx in range(len(exp_items) - 1, -1, -1):
            if p1_height() <= usable_h:
                break
            lis = re.findall(r"<li>(.*?)</li>", exp_items[idx].get("description", ""), re.S)
            cap = 2 if idx >= 2 else 3
            if len(lis) > cap:
                exp_items[idx]["description"] = "<ul>" + "".join(f"<li>{x}</li>" for x in lis[:cap]) + "</ul>"
                trimmed = True
        if trimmed:
            fixes.append("Balanced older role bullet counts (2-3 per role) so Page 1 has zero overflow")

    # If still slightly over on summary+experience, keep 2 highlights instead of 3
    if p1_height() > usable_h and style == "industry":
        sh = data["summary"]["content"]
        lis = re.findall(r"<li>(.*?)</li>", sh, re.S)
        if len(lis) > 2:
            p_part = re.sub(r"<ul>.*</ul>", "", sh, flags=re.S)
            data["summary"]["content"] = p_part + "<ul>" + "".join(f"<li>{x}</li>" for x in lis[:2]) + "</ul>"
            fixes.append("Condensed key highlights to top 2 for clean Page 1 layout")

    ordered_sections = (
        ["summary", "experience", "education", "publications", "awards", "volunteer", "skills", "languages", "references"]
        if style == "academic"
        else ["summary", "experience", "skills", "education", "languages"]
    )
    visible = [
        s for s in ordered_sections
        if s == "summary" or (not (data["sections"].get(s) or {}).get("hidden") and len((data["sections"].get(s) or {}).get("items") or []) > 0)
    ]

    pages = []
    page_heights = []
    cur_main = []
    cur_h = header_h
    for sec_id in visible:
        sh = _est_section_mm(sec_id, data, font_pt, line_h)
        # Never push experience off Page 1 if summary is the only thing on Page 1 and it's within 10% tolerance
        if sec_id == "experience" and cur_main == ["summary"] and (cur_h + sh <= usable_h * 1.06):
            cur_main.append(sec_id)
            cur_h += sh
            continue
        if cur_main and (cur_h + sh > usable_h):
            pages.append({"fullWidth": True, "main": cur_main, "sidebar": []})
            page_heights.append(round(cur_h, 1))
            cur_main = [sec_id]
            cur_h = sh
        else:
            cur_main.append(sec_id)
            cur_h += sh
    if cur_main:
        pages.append({"fullWidth": True, "main": cur_main, "sidebar": []})
        page_heights.append(round(cur_h, 1))

    data["metadata"]["layout"] = {"sidebarWidth": 30, "pages": pages}
    fill_pcts = [min(100, round((h / usable_h) * 100)) for h in page_heights]
    warnings = []
    for idx, h in enumerate(page_heights, 1):
        if h > usable_h + 14:
            warnings.append(f"Page {idx} is dense (~{round(h)}mm / {round(usable_h)}mm)")

    return {
        "passed": len(warnings) == 0,
        "cv_style": style,
        "template": data["metadata"]["template"],
        "preset_id": data["metadata"].get("_preset_id", ""),
        "ats_safe_single_column": True,
        "page_count": len(pages),
        "page_fill_pcts": fill_pcts,
        "auto_fixes_applied": fixes,
        "warnings": warnings,
    }


def build_tailored_reactive_resume(master: dict, clean_draft: dict, job: dict, cv_style: str = "industry", template_preset: Optional[str] = None) -> tuple[dict, dict]:
    preset = resolve_template_preset(
        "academic" if (cv_style or clean_draft.get("cv_style") or "").lower() == "academic" else "industry",
        template_preset,
    )
    style = preset["category"]
    b = master.get("basics", {})
    fixes: list[str] = []

    exp_items = []
    for e in (clean_draft.get("selected_experience") or [])[: (6 if style == "academic" else 5)]:
        cleaned_buls = [_clean_text(bul) for bul in (e.get("bullets") or []) if _clean_text(bul)]
        if style == "industry":
            cleaned_buls = cleaned_buls[:3]
        lis = "".join(f"<li><p>{html_lib.escape(bul)}</p></li>" for bul in cleaned_buls)
        exp_items.append({
            "id": _uid(),
            "hidden": False,
            "company": _clean_text(e.get("company", "")),
            "position": _clean_text(e.get("position", "")),
            "location": _clean_text(e.get("location", "")),
            "period": _clean_text(e.get("period", "")),
            "website": {"url": "", "label": "", "inlineLink": False},
            "roles": [],
            "description": f"<ul>{lis}</ul>" if lis else "",
        })

    edu_items = []
    for ed in master.get("education") or []:
        edu_items.append({
            "id": _uid(),
            "hidden": False,
            "school": ed.get("school", ""),
            "degree": ed.get("degree", ""),
            "area": ed.get("area", ""),
            "grade": ed.get("grade", ""),
            "location": ed.get("location", ""),
            "period": ed.get("period", ""),
            "website": {"url": "", "label": "", "inlineLink": False},
            "description": f"<p>Thesis: {html_lib.escape(ed['thesis'])}</p>" if (style == "academic" and ed.get("thesis")) else "",
        })

    skill_items = []
    for sk in (clean_draft.get("prioritized_skills") or [])[:5]:
        kws, kw_trimmed = _clean_skill_keywords(sk.get("items") or [], max_items=7, max_len=48)
        if kw_trimmed:
            fixes.append(f"Compacted verbose skill tags in '{sk.get('category', 'Skills')}'")
        skill_items.append({
            "id": _uid(),
            "hidden": False,
            "icon": "",
            "iconColor": "",
            "name": _clean_text(sk.get("category", "Skills")),
            "proficiency": "",
            "level": 0,
            "keywords": kws,
        })

    lang_items = []
    for lg in master.get("languages") or []:
        lang_items.append({
            "id": _uid(),
            "hidden": False,
            "language": lg.get("language", ""),
            "fluency": lg.get("level", ""),
            "level": 0,
        })

    pub_by_id = {p["id"]: p for p in (master.get("publications") or [])}
    sel_pub_ids = list(clean_draft.get("selected_publications") or [])
    pub_items = []
    if style == "academic":
        if len(sel_pub_ids) < 6:
            for p in (master.get("publications") or []):
                if p["id"] not in sel_pub_ids:
                    sel_pub_ids.append(p["id"])
                if len(sel_pub_ids) >= 10:
                    break
        for pid in sel_pub_ids:
            pb = pub_by_id.get(pid)
            if not pb:
                continue
            pub_items.append({
                "id": _uid(),
                "hidden": False,
                "title": pb["citation"],
                "publisher": pb["journal"] + (f" ({pb['note']})" if pb.get("note") else ""),
                "date": str(pb["year"]),
                "website": {"url": pb.get("doi", ""), "label": "DOI", "inlineLink": False},
                "description": "",
            })

    # Grants, Fellowships & Awards (Academic only)
    awd_map = {a["id"]: a for a in (master.get("awards_grants_training") or [])}
    sel_awd_ids = (clean_draft.get("selected_awards_grants") or [a["id"] for a in (master.get("awards_grants_training") or [])]) if style == "academic" else []
    award_items = [
        {
            "id": _uid(),
            "hidden": False,
            "title": awd_map[aid].get("title", ""),
            "awarder": str(awd_map[aid].get("type", "Award / Grant")).title(),
            "date": "",
            "website": {"url": "", "label": "", "inlineLink": False},
            "description": "",
        }
        for aid in sel_awd_ids if aid in awd_map
    ]

    # Teaching, Supervision & Mentoring (Academic only)
    teach_map = {t["id"]: t for t in (master.get("teaching_mentoring") or [])}
    sel_teach_ids = (clean_draft.get("selected_teaching") or [t["id"] for t in (master.get("teaching_mentoring") or [])]) if style == "academic" else []
    teach_items = [
        {
            "id": _uid(),
            "hidden": False,
            "organization": "Teaching, Supervision & Mentoring",
            "location": "",
            "period": "",
            "website": {"url": "", "label": "", "inlineLink": False},
            "description": f"<p>{html_lib.escape(teach_map[tid].get('text', ''))}</p>",
        }
        for tid in sel_teach_ids if tid in teach_map
    ]

    ref_items = [
        {
            "id": _uid(),
            "hidden": False,
            "name": rf["name"],
            "position": rf["position"],
            "website": {"url": "", "label": "", "inlineLink": False},
            "phone": rf.get("email", ""),
            "description": f"<p>{html_lib.escape(rf.get('relationship', ''))}</p>",
        }
        for rf in (master.get("references") or [])
    ] if style == "academic" else []

    # Headline & Summary Formatting Hygiene
    headline_txt, h_clamped = _clamp_headline(clean_draft.get("tailored_headline") or b.get("headline", ""), max_len=92)
    if h_clamped:
        fixes.append("Clamped headline to <=92 chars (clean single-line header)")

    raw_sum = clean_draft.get("tailored_summary") or master.get("profiles_summaries", {}).get("SUM-01", "")
    summary_txt, s_clamped = _clamp_sentences(raw_sum, max_chars=(440 if style == "academic" else 340))
    if s_clamped:
        fixes.append("Tightened profile summary to 2-3 scannable sentences")

    # Embed top 3 Key Achievements cleanly inside summary on Industry CV (NO fake 'Highlight 1' boxes!)
    summary_html = f"<p>{html_lib.escape(summary_txt)}</p>"
    if style == "industry":
        kh_list = [_clean_text(x) for x in (clean_draft.get("key_highlights") or []) if _clean_text(x)][:3]
        if kh_list:
            kh_lis = "".join(f"<li><p>{html_lib.escape(x[:145])}</p></li>" for x in kh_list)
            summary_html += f"<ul>{kh_lis}</ul>"

    template_name = preset["base_template"]
    primary_color = preset["primary"]
    body_font = preset["body_font"]
    head_font = preset["head_font"]
    if style == "academic":
        summary_title = "Research Profile"
        exp_title = "Academic & Research Appointments"
        pm = master.get("publication_metrics") or {}
        pub_title = f"Peer-Reviewed Publications ({pm.get('total_peer_reviewed', len(pub_items))} Total · H-index {pm.get('h_index', '—')} · {pm.get('citations', '—')} Citations)" if pm.get("h_index") else "Peer-Reviewed Publications"
        skills_title = "Computational & Methodological Expertise"
        pm = master.get("publication_metrics") or {}
        scholar_lbl = f"Google Scholar (H-index {pm['h_index']} · {pm['citations']} citations)" if pm.get("h_index") else "Google Scholar"
        basics_website = {"url": b.get("google_scholar", ""), "label": scholar_lbl} if b.get("google_scholar") else {"url": b.get("linkedin", ""), "label": re.sub(r"^https?://(www\.)?", "", b.get("linkedin", "")).rstrip("/")}
        basics_custom = [
            {"id": _uid(), "icon": "linkedin-logo", "text": re.sub(r"^https?://(www\.)?", "", b.get("linkedin", "")).rstrip("/"), "link": b.get("linkedin", "")},
            {"id": _uid(), "icon": "github-logo", "text": re.sub(r"^https?://(www\.)?", "", b.get("github", "")).rstrip("/"), "link": b.get("github", "")},
        ]
    else:
        summary_title = "Executive Profile & Key Impact"
        exp_title = "Professional Experience"
        pub_title = "Publications"
        skills_title = "Core Competencies & Technical Skills"
        basics_website = {"url": b.get("linkedin", ""), "label": re.sub(r"^https?://(www\.)?", "", b.get("linkedin", "")).rstrip("/")}
        basics_custom = [
            {"id": _uid(), "icon": "github-logo", "text": re.sub(r"^https?://(www\.)?", "", b.get("github", "")).rstrip("/"), "link": b.get("github", "")},
        ]

    data = {
        "picture": {
            "hidden": True, "fit": "cover", "url": "", "size": 80, "rotation": 0,
            "aspectRatio": 1, "borderRadius": 0, "borderColor": "rgba(0,0,0,0.5)",
            "borderWidth": 0, "shadowColor": "rgba(0,0,0,0.5)", "shadowWidth": 0,
        },
        "basics": {
            "name": b.get("name", "Candidate"),
            "headline": headline_txt,
            "email": b.get("email", ""),
            "phone": b.get("phone", ""),
            "location": b.get("location", ""),
            "website": basics_website,
            "customFields": basics_custom,
        },
        "summary": {**_sec_defaults("article", summary_title), "content": summary_html},
        "sections": {
            "profiles": {**_sec_defaults("messenger-logo", "Profiles"), "hidden": True, "items": []},
            "experience": {**_sec_defaults("briefcase", exp_title), "items": exp_items},
            "education": {**_sec_defaults("graduation-cap", "Education"), "items": edu_items},
            "projects": {**_sec_defaults("code-simple", "Projects"), "hidden": True, "items": []},
            "skills": {**_sec_defaults("compass-tool", skills_title), "columns": 1, "layout": "default", "keywordLayout": "inline", "items": skill_items},
            "languages": {**_sec_defaults("translate", "Languages"), "columns": 2, "items": lang_items},
            "interests": {**_sec_defaults("football", "Interests"), "hidden": True, "items": []},
            "awards": {**_sec_defaults("trophy", "Grants, Fellowships & Honors"), "hidden": (style != "academic" or len(award_items) == 0), "items": award_items},
            "certifications": {**_sec_defaults("certificate", "Certifications"), "hidden": True, "items": []},
            "publications": {**_sec_defaults("books", pub_title), "hidden": (style != "academic" or len(pub_items) == 0), "items": pub_items},
            "volunteer": {**_sec_defaults("chalkboard-teacher", "Teaching, Supervision & Mentoring"), "columns": 1, "hidden": (style != "academic" or len(teach_items) == 0), "items": teach_items},
            "references": {**_sec_defaults("phone", "Academic Referees"), "hidden": (style != "academic" or len(ref_items) == 0), "items": ref_items},
        },
        "customSections": [],
        "metadata": {
            "template": template_name,
            "layout": {"sidebarWidth": 30, "pages": []},
            "page": {
                "gapX": 4, "gapY": 5, "marginX": 14, "marginY": 12, "format": "a4",
                "locale": "en-US", "dateFormat": "short",
                "hideLinkUnderline": False, "hideIcons": False, "hideSectionIcons": True,
            },
            "design": {
                "level": {"icon": "star", "type": "hidden"},
                "colors": {"primary": primary_color, "text": "rgba(15, 23, 42, 1)", "background": "rgba(255, 255, 255, 1)"},
                "entry": {"layout": "stacked", "lead": "organization", "accent": "none"},
            },
            "typography": {
                "body": {"fontFamily": body_font, "fontWeights": ["400", "500"], "fontSize": 9.5, "lineHeight": 1.42},
                "heading": {"fontFamily": head_font, "fontWeights": ["600"], "fontSize": 12, "lineHeight": 1.4},
            },
            "notes": f"Tailored [{style.upper()} CV] for {job.get('institution', '')} — {job.get('title', '')}",
            "styleRules": [],
            "stylesheet": {"mode": "semantic", "source": {"languageVersion": 1, "text": ""}},
        },
    }

    fmt_audit = _auto_paginate_and_audit(data, style, fixes)
    fmt_audit["preset_id"] = preset["id"]
    fmt_audit["preset_label"] = preset["label"]
    return data, fmt_audit


class TailorRequest(BaseModel):
    tier: str = "balanced"
    auto_fix: bool = False
    cv_style: str = "auto"


class PushCvRequest(BaseModel):
    force: bool = False
    template_preset: Optional[str] = None


class MasterCvUpdate(BaseModel):
    master_cv: dict


@router.get("/api/master-cv")
def get_master_cv():
    return {
        "master_cv": load_master_cv(),
        "cv_editor_url": f"{RR_PUBLIC_URL}" if RR_PUBLIC_URL else "",
        "cv_dashboard_url": RR_PUBLIC_URL,
        "reactive_resume_enabled": bool(RR_DB_URL and RR_PUBLIC_URL),
    }


@router.put("/api/master-cv")
def save_master_cv(body: MasterCvUpdate):
    data = body.master_cv
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    MASTER_CV_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"saved": True, "updated_at": data["updated_at"]}


@router.get("/api/tailor/templates")
def list_ats_templates():
    industry = []
    academic = []
    for t in ATS_TEMPLATE_CATALOG.values():
        item = {
            **t,
            "thumb_url": f"{RR_PUBLIC_URL}/templates/thumb/{t['base_template']}.webp" if RR_PUBLIC_URL else "",
        }
        if t["category"] == "academic":
            academic.append(item)
        else:
            industry.append(item)
    return {
        "industry": industry,
        "academic": academic,
        "total": len(industry) + len(academic),
    }


@router.get("/api/tailor/status-map")
def get_tailor_status_map():
    with _db() as con:
        rows = con.execute(
            "SELECT job_id, tier, passed, confidence_score, total_usd, rr_resume_id, rr_editor_url, updated_at FROM tailored_applications"
        ).fetchall()
    return {
        "map": {
            r["job_id"]: {
                "tier": r["tier"],
                "passed": bool(r["passed"]),
                "confidence_score": r["confidence_score"],
                "total_usd": r["total_usd"],
                "rr_resume_id": r["rr_resume_id"],
                "rr_editor_url": r["rr_editor_url"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        }
    }


@router.get("/api/tailor/{job_id:path}")
def get_saved_tailor(job_id: str):
    with _db() as con:
        row = con.execute("SELECT * FROM tailored_applications WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return {"exists": False}
    return {
        "exists": True,
        "tier": row["tier"],
        "passed": bool(row["passed"]),
        "rr_resume_id": row["rr_resume_id"],
        "rr_editor_url": row["rr_editor_url"],
        "rr_cover_letter_id": row["rr_cover_letter_id"] if "rr_cover_letter_id" in row.keys() else "",
        "rr_cover_letter_url": row["rr_cover_letter_url"] if "rr_cover_letter_url" in row.keys() else "",
        "updated_at": row["updated_at"],
        "packet": json.loads(row["packet_json"]),
    }


@router.post("/api/tailor/{job_id:path}/push-cv")
def push_tailored_cv_to_reactive_resume(job_id: str, body: PushCvRequest = PushCvRequest()):
    if not RR_DB_URL:
        raise HTTPException(500, "REACTIVE_RESUME_DB_URL is not configured in .env (optional Reactive Resume integration)")
    with _db() as con:
        trow = con.execute("SELECT * FROM tailored_applications WHERE job_id=?", (job_id,)).fetchone()
        jrow = con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if not trow:
        raise HTTPException(404, "Run Tailor & Audit first before pushing to Reactive Resume")
    # Provenance Audit is advisory for CV tailoring quality — never blocks pushing or applying

    packet = json.loads(trow["packet_json"])
    master = load_master_cv()
    job = dict(jrow) if jrow else {"title": "Tailored Role", "institution": ""}
    cv_style = (packet.get("cv_style") or (packet.get("clean_draft") or {}).get("cv_style") or (packet.get("triage") or {}).get("cv_style") or "industry").lower()
    style_lbl = "Academic" if cv_style == "academic" else "Industry"
    if body.template_preset and body.template_preset in ATS_TEMPLATE_CATALOG:
        cv_style = ATS_TEMPLATE_CATALOG[body.template_preset]["category"]
        style_lbl = "Academic" if cv_style == "academic" else "Industry"
    rr_data, formatting_audit = build_tailored_reactive_resume(
        master, packet.get("clean_draft") or {}, job, cv_style=cv_style, template_preset=body.template_preset
    )

    inst = re.sub(r"[^A-Za-z0-9 ]+", "", job.get("institution") or "Company").strip()[:28]
    role = re.sub(r"[^A-Za-z0-9 ]+", "", job.get("title") or "Role").strip()[:38]
    resume_name = f"{(master.get('basics',{}).get('name') or 'CV').split()[0]} [{style_lbl}] — {inst} — {role}"[:95]
    slug_base = re.sub(r"[^a-z0-9]+", "-", f"tailored-{inst}-{role}".lower()).strip("-")[:50]
    short_tag = uuid.uuid4().hex[:6]
    resume_id = trow["rr_resume_id"] or f"tailored-{short_tag}-{uuid.uuid4().hex[:8]}"
    slug = f"{slug_base}-{short_tag}"[:62]

    pg = psycopg2.connect(RR_DB_URL)
    try:
        with pg.cursor() as cur:
            cur.execute("""SELECT id FROM "user" ORDER BY (CASE WHEN %s != '' AND (lower(username) = %s OR lower(email) = %s) THEN 0 ELSE 1 END), created_at ASC LIMIT 1""", (RR_USERNAME, RR_USERNAME, RR_USERNAME))
            urow = cur.fetchone()
            if not urow:
                raise HTTPException(500, "No user account found in Reactive Resume database")
            rr_user_id = urow[0]
            tags = ["tailored", f"{cv_style}-cv", "provenance-passed" if trow["passed"] else "provenance-review-notes"]
            cur.execute(
                """
                INSERT INTO resume (id, name, slug, tags, is_public, is_locked, data, user_id, is_primary)
                VALUES (%s, %s, %s, %s, false, false, %s::jsonb, %s, false)
                ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, tags = EXCLUDED.tags, data = EXCLUDED.data, updated_at = now()
                """,
                (resume_id, resume_name, slug, tags, json.dumps(rr_data, ensure_ascii=False), rr_user_id),
            )
            # Also push matching, design-linked Cover Letter into Reactive Resume's cover_letter table!
            cl = (packet.get("clean_draft") or {}).get("cover_letter") or {}
            cl_id = ""
            cl_url = ""
            if cl and (cl.get("paragraphs") or []):
                existing_cl_id = trow["rr_cover_letter_id"] if "rr_cover_letter_id" in trow.keys() else ""
                cl_id = existing_cl_id or f"cl-{short_tag}-{uuid.uuid4().hex[:8]}"
                cl_name = f"Cover Letter — {inst} — {role}"[:95]
                cl_meta = {k: v for k, v in rr_data["metadata"].items() if k not in ("notes", "layout")}
                cl_style = {
                    "basics": rr_data["basics"],
                    "picture": rr_data["picture"],
                    "metadata": cl_meta,
                    "sectionId": "library-cover-letter",
                    "itemId": "library-cover-letter-item",
                }
                cl_html = "".join(f"<p>{p}</p>" for p in (cl.get("paragraphs") or []))
                cl_greeting = str(cl.get("salutation") or "Dear Hiring Team,")
                cl_signoff = str(cl.get("sign_off") or f"Kind regards,\n{master.get('basics', {}).get('name', 'Candidate')}")
                cl_recipient_co = str(job.get("institution") or "")
                cl_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                cur.execute(
                    """
                    INSERT INTO cover_letter (
                        id, user_id, name, recipient, content, style, source_resume_id,
                        layout, recipient_name, recipient_company, letter_date,
                        sender_linked, design_linked, tags, greeting, sign_off
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, 'structured', 'Hiring Team', %s, %s, true, true, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        name = EXCLUDED.name, content = EXCLUDED.content, style = EXCLUDED.style,
                        greeting = EXCLUDED.greeting, sign_off = EXCLUDED.sign_off,
                        tags = EXCLUDED.tags, updated_at = now()
                    """,
                    (
                        cl_id, rr_user_id, cl_name, cl_recipient_co, cl_html,
                        json.dumps(cl_style, ensure_ascii=False), resume_id,
                        cl_recipient_co, cl_date, tags, cl_greeting, cl_signoff,
                    ),
                )
                cl_url = f"{RR_PUBLIC_URL}/cover-letters/{cl_id}"
            pg.commit()
    finally:
        pg.close()

    editor_url = f"{RR_PUBLIC_URL}/builder/{resume_id}"
    with _db() as con:
        con.execute(
            "UPDATE tailored_applications SET rr_resume_id=?, rr_editor_url=?, rr_cover_letter_id=?, rr_cover_letter_url=?, updated_at=? WHERE job_id=?",
            (resume_id, editor_url, cl_id, cl_url, datetime.now(timezone.utc).isoformat(), job_id),
        )
        con.commit()

    return {
        "resume_id": resume_id,
        "name": resume_name,
        "editor_url": editor_url,
        "cover_letter_id": cl_id,
        "cover_letter_url": cl_url,
        "formatting_audit": formatting_audit,
    }


@router.post("/api/tailor/{job_id:path}")
async def run_tailor_and_audit(job_id: str, req: TailorRequest = TailorRequest()):
    with _db() as con:
        jrow = con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        prev_row = con.execute("SELECT packet_json, rr_resume_id, rr_editor_url FROM tailored_applications WHERE job_id=?", (job_id,)).fetchone()
    if not jrow:
        raise HTTPException(404, "Job not found")

    job = dict(jrow)
    master = load_master_cv()
    tier = "flagship" if req.tier == "flagship" else "balanced"

    # Closed-loop learning: inject top recent tailoring lessons from past rejection screenings
    with _db() as con:
        lrows = con.execute("SELECT tailoring_lessons_json FROM rejection_analyses ORDER BY analyzed_at DESC LIMIT 12").fetchall()
    learned_lessons = []
    seen_l = set()
    for lr in lrows:
        try:
            for item in json.loads(lr["tailoring_lessons_json"] or "[]"):
                s = str(item).strip()
                if s and s.lower() not in seen_l:
                    seen_l.add(s.lower())
                    learned_lessons.append(s)
        except Exception:
            pass

    payload = {
        "tier": tier,
        "cv_style": req.cv_style,
        "master_cv": master,
        "learned_lessons": learned_lessons[:6],
        "job": {
            "id": job["job_id"],
            "title": job.get("title", ""),
            "company": job.get("institution", ""),
            "location": job.get("location", ""),
            "work_mode": job.get("work_mode", ""),
            "german_requirement": job.get("german_requirement", ""),
            "track": job.get("track", ""),
            "summary": job.get("summary_en", ""),
            "description": (job.get("description") or "")[:6000],
            "apply_url": job.get("direct_apply_url", ""),
        },
    }
    if req.auto_fix and prev_row:
        prev_pkt = json.loads(prev_row["packet_json"])
        payload["fix_violations"] = prev_pkt.get("audit", {}).get("violations", [])
        payload["previous_draft"] = prev_pkt.get("cited_draft", {})

    try:
        async with httpx.AsyncClient(timeout=180) as client:
            r = await client.post(N8N_TAILOR_WEBHOOK, json=payload)
            if r.status_code >= 400:
                raise HTTPException(502, f"n8n pipeline error ({r.status_code}): {r.text[:250]}")
            packet = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Could not reach tailor pipeline: {e}")

    cd = packet.get("clean_draft") or {}
    if not cd.get("tailored_summary") or not (cd.get("selected_experience") or []) or not ((cd.get("cover_letter") or {}).get("paragraphs") or []):
        s2c = (packet.get("costs") or {}).get("stage2") or {}
        fr = packet.get("s2_finish_reason") or "unknown"
        raise HTTPException(
            502,
            f"Stage 2 ({s2c.get('model','?')}) returned an empty or truncated draft "
            f"(finish_reason={fr}, completion_tokens={s2c.get('completion_tokens',0)}). "
            f"Existing draft was not overwritten — please retry.",
        )

    audit = packet.get("audit") or {}
    passed = bool(audit.get("passed"))
    conf = int(audit.get("confidence_score") or 0)
    total_usd = float((packet.get("costs") or {}).get("total_usd") or 0)
    now = datetime.now(timezone.utc).isoformat()
    rr_id = prev_row["rr_resume_id"] if prev_row else ""
    rr_url = prev_row["rr_editor_url"] if prev_row else ""

    with _db() as con:
        con.execute(
            """
            INSERT INTO tailored_applications (job_id, tier, passed, confidence_score, total_usd, packet_json, rr_resume_id, rr_editor_url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                tier=excluded.tier, passed=excluded.passed, confidence_score=excluded.confidence_score,
                total_usd=excluded.total_usd, packet_json=excluded.packet_json, updated_at=excluded.updated_at
            """,
            (job_id, tier, int(passed), conf, total_usd, json.dumps(packet, ensure_ascii=False), rr_id, rr_url, now),
        )
        con.commit()

    return {
        "exists": True,
        "tier": tier,
        "passed": passed,
        "rr_resume_id": rr_id,
        "rr_editor_url": rr_url,
        "updated_at": now,
        "packet": packet,
    }


N8N_INTERVIEW_WEBHOOK = os.environ.get("N8N_INTERVIEW_WEBHOOK_URL", f"{N8N_BASE_URL}/webhook/sciscout-interview-prep")
VALID_STAGES = {"new", "applied", "hr_screen", "interview_invited", "final_round", "offer", "rejected", "ghosted"}
INTERVIEW_STAGES = {"hr_screen", "interview_invited", "final_round", "offer"}


class FunnelUpdate(BaseModel):
    stage: str
    interview_date: Optional[str] = None
    interview_notes: Optional[str] = None


class InterviewPrepReq(BaseModel):
    tier: str = "balanced"
    interview_notes: Optional[str] = None


@router.get("/api/funnel/stats")
def get_funnel_stats():
    with _db() as con:
        # Merge explicit funnel rows with jobs marked status='applied'
        jobs = [dict(r) for r in con.execute("SELECT job_id, title, institution, location, track, status, score_pct FROM jobs").fetchall()]
        f_rows = {r["job_id"]: dict(r) for r in con.execute("SELECT * FROM application_funnel").fetchall()}
        t_rows = {r["job_id"]: dict(r) for r in con.execute("SELECT job_id, tier, passed FROM tailored_applications").fetchall()}
        p_rows = {r["job_id"]: True for r in con.execute("SELECT job_id FROM interview_preps").fetchall()}
        fe_rows = {r["job_id"]: True for r in con.execute("SELECT job_id FROM rejection_feedback_emails WHERE body != ''").fetchall()}

    stage_map = {}
    counts = {s: 0 for s in VALID_STAGES}
    by_track = {}
    tailored_cmp = {
        "tailored": {"applied": 0, "responded": 0, "interviews": 0, "offers": 0},
        "untailored": {"applied": 0, "responded": 0, "interviews": 0, "offers": 0},
    }
    upcoming = []

    for j in jobs:
        jid = j["job_id"]
        fr = f_rows.get(jid)
        st = fr["stage"] if fr else ("applied" if j["status"] == "applied" else "new")
        if st not in VALID_STAGES:
            st = "new"
        stage_map[jid] = {
            "stage": st,
            "applied_at": fr["applied_at"] if fr else "",
            "interview_date": fr["interview_date"] if fr else "",
            "interview_notes": fr["interview_notes"] if fr else "",
            "has_prep": jid in p_rows,
            "has_feedback_email": jid in fe_rows,
        }
        counts[st] += 1

        if st != "new":
            tr = j.get("track") or "Other"
            bt = by_track.setdefault(tr, {"applied": 0, "responded": 0, "interviews": 0, "offers": 0})
            bucket = tailored_cmp["tailored"] if jid in t_rows else tailored_cmp["untailored"]
            bt["applied"] += 1
            bucket["applied"] += 1
            if st in ("hr_screen", "interview_invited", "final_round", "offer", "rejected"):
                bt["responded"] += 1
                bucket["responded"] += 1
            if st in INTERVIEW_STAGES:
                bt["interviews"] += 1
                bucket["interviews"] += 1
            if st == "offer":
                bt["offers"] += 1
                bucket["offers"] += 1

        if st in ("hr_screen", "interview_invited", "final_round"):
            upcoming.append({
                "job_id": jid,
                "title": j["title"],
                "institution": j["institution"],
                "location": j["location"],
                "stage": st,
                "interview_date": fr["interview_date"] if fr else "",
                "interview_notes": fr["interview_notes"] if fr else "",
                "has_prep": jid in p_rows,
            })

    total_applied = sum(counts[s] for s in ("applied", "hr_screen", "interview_invited", "final_round", "offer", "rejected", "ghosted"))
    total_responded = sum(counts[s] for s in ("hr_screen", "interview_invited", "final_round", "offer", "rejected"))
    total_interviews = sum(counts[s] for s in ("hr_screen", "interview_invited", "final_round", "offer"))
    total_offers = counts["offer"]

    def pct(n, d):
        return round((n / d) * 100, 1) if d > 0 else 0.0

    return {
        "stage_map": stage_map,
        "counts": counts,
        "totals": {
            "applied": total_applied,
            "responded": total_responded,
            "interviews": total_interviews,
            "offers": total_offers,
            "response_rate_pct": pct(total_responded, total_applied),
            "interview_rate_pct": pct(total_interviews, total_applied),
            "offer_rate_pct": pct(total_offers, total_applied),
            "tailored_count": len(t_rows),
            "preps_ready": len(p_rows),
        },
        "by_track": {
            k: {**v, "interview_rate_pct": pct(v["interviews"], v["applied"])}
            for k, v in sorted(by_track.items(), key=lambda kv: -kv[1]["applied"])
        },
        "tailored_vs_untailored": {
            k: {**v, "interview_rate_pct": pct(v["interviews"], v["applied"])}
            for k, v in tailored_cmp.items()
        },
        "upcoming_interviews": upcoming,
    }


@router.patch("/api/funnel/{job_id:path}")
def update_funnel_stage(job_id: str, body: FunnelUpdate, background_tasks: BackgroundTasks):
    st = body.stage.strip().lower()
    if st not in VALID_STAGES:
        raise HTTPException(400, f"Invalid stage: {st}")
    now = datetime.now(timezone.utc).isoformat()
    with _db() as con:
        jrow = con.execute("SELECT job_id, status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not jrow:
            raise HTTPException(404, "Job not found")
        prev = con.execute("SELECT * FROM application_funnel WHERE job_id=?", (job_id,)).fetchone()
        prev_stage = prev["stage"] if prev else ("applied" if jrow["status"] == "applied" else "new")
        applied_at = (prev["applied_at"] if prev and prev["applied_at"] else (now if st != "new" else ""))
        idate = body.interview_date if body.interview_date is not None else (prev["interview_date"] if prev else "")
        inotes = body.interview_notes if body.interview_notes is not None else (prev["interview_notes"] if prev else "")

        con.execute(
            """
            INSERT INTO application_funnel (job_id, stage, applied_at, interview_date, interview_notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                stage=excluded.stage,
                applied_at=CASE WHEN excluded.applied_at != '' THEN excluded.applied_at ELSE application_funnel.applied_at END,
                interview_date=excluded.interview_date,
                interview_notes=excluded.interview_notes,
                updated_at=excluded.updated_at
            """,
            (job_id, st, applied_at, idate, inotes, now),
        )
        # Keep jobs.status cleanly synced with applied/new
        if st != "new" and jrow["status"] != "applied":
            con.execute("UPDATE jobs SET status='applied' WHERE job_id=?", (job_id,))
        elif st == "new" and jrow["status"] == "applied":
            con.execute("UPDATE jobs SET status='new' WHERE job_id=?", (job_id,))
        fe_row = con.execute("SELECT body FROM rejection_feedback_emails WHERE job_id=?", (job_id,)).fetchone()
        has_fe = bool(fe_row and fe_row["body"])
        con.commit()

    feedback_email_triggered = False
    if st == "rejected" and not has_fe:
        background_tasks.add_task(_auto_draft_feedback_email_bg, job_id, prev_stage)
        feedback_email_triggered = True

    return {
        "job_id": job_id,
        "stage": st,
        "interview_date": idate,
        "interview_notes": inotes,
        "unlocks_prep": st in INTERVIEW_STAGES,
        "has_feedback_email": has_fe,
        "feedback_email_triggered": feedback_email_triggered,
    }


@router.get("/api/interview-prep/{job_id:path}")
def get_interview_prep(job_id: str):
    with _db() as con:
        row = con.execute("SELECT * FROM interview_preps WHERE job_id=?", (job_id,)).fetchone()
        frow = con.execute("SELECT stage, interview_date, interview_notes FROM application_funnel WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return {
            "exists": False,
            "stage": frow["stage"] if frow else "new",
            "interview_date": frow["interview_date"] if frow else "",
            "interview_notes": frow["interview_notes"] if frow else "",
        }
    return {
        "exists": True,
        "model": row["model"],
        "est_usd": row["est_usd"],
        "updated_at": row["updated_at"],
        "stage": frow["stage"] if frow else "interview_invited",
        "interview_date": frow["interview_date"] if frow else "",
        "interview_notes": frow["interview_notes"] if frow else "",
        "prep": json.loads(row["prep_json"]),
    }


@router.post("/api/interview-prep/{job_id:path}")
async def generate_interview_prep(job_id: str, req: InterviewPrepReq = InterviewPrepReq()):
    with _db() as con:
        jrow = con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        frow = con.execute("SELECT stage, interview_date, interview_notes FROM application_funnel WHERE job_id=?", (job_id,)).fetchone()
        trow = con.execute("SELECT packet_json FROM tailored_applications WHERE job_id=?", (job_id,)).fetchone()
    if not jrow:
        raise HTTPException(404, "Job not found")

    job = dict(jrow)
    master = load_master_cv()
    stage = frow["stage"] if frow else "interview_invited"
    notes = req.interview_notes if req.interview_notes is not None else (frow["interview_notes"] if frow else "")
    tailored_ctx = None
    if trow:
        tp = json.loads(trow["packet_json"])
        tailored_ctx = {
            "triage": tp.get("triage"),
            "headline": (tp.get("clean_draft") or {}).get("tailored_headline"),
            "summary": (tp.get("clean_draft") or {}).get("tailored_summary"),
        }

    payload = {
        "tier": "flagship" if req.tier == "flagship" else "balanced",
        "stage": stage,
        "interview_notes": notes,
        "master_cv": master,
        "tailored_summary": tailored_ctx,
        "job": {
            "id": job["job_id"],
            "title": job.get("title", ""),
            "company": job.get("institution", ""),
            "location": job.get("location", ""),
            "work_mode": job.get("work_mode", ""),
            "german_requirement": job.get("german_requirement", ""),
            "track": job.get("track", ""),
            "summary": job.get("summary_en", ""),
            "description": (job.get("description") or "")[:6000],
        },
    }

    try:
        async with httpx.AsyncClient(timeout=140) as client:
            r = await client.post(N8N_INTERVIEW_WEBHOOK, json=payload)
            if r.status_code >= 400:
                raise HTTPException(502, f"Interview prep workflow error ({r.status_code}): {r.text[:250]}")
            res = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Could not reach interview prep pipeline: {e}")

    prep = res.get("prep") or {}
    model = str(res.get("model") or "")
    est_usd = float((res.get("cost") or {}).get("est_usd") or 0)
    now = datetime.now(timezone.utc).isoformat()

    with _db() as con:
        con.execute(
            """
            INSERT INTO interview_preps (job_id, model, est_usd, prep_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                model=excluded.model, est_usd=excluded.est_usd, prep_json=excluded.prep_json, updated_at=excluded.updated_at
            """,
            (job_id, model, est_usd, json.dumps(prep, ensure_ascii=False), now),
        )
        con.commit()

    return {
        "exists": True,
        "model": model,
        "est_usd": est_usd,
        "updated_at": now,
        "stage": stage,
        "interview_date": frow["interview_date"] if frow else "",
        "interview_notes": notes,
        "prep": prep,
    }


N8N_REJECTION_WEBHOOK = os.environ.get("N8N_REJECTION_WEBHOOK_URL", f"{N8N_BASE_URL}/webhook/sciscout-rejection-screen")


class RejectionItemIn(BaseModel):
    job_id: str
    primary_cause: str = "unknown"
    summary: str = ""
    underemphasized_strengths: list[str] = []
    genuine_gaps: list[str] = []
    tailoring_lessons: list[str] = []


class RejectionIngestIn(BaseModel):
    analyses: list[RejectionItemIn] = []
    model: str = ""
    est_usd: float = 0.0


@router.get("/api/rejections/pending")
def get_pending_rejections(limit: int = 10):
    """Simple deduped check: returns ONLY rejected jobs not yet present in rejection_analyses."""
    with _db() as con:
        rows = con.execute(
            """
            SELECT f.job_id, f.applied_at, f.interview_notes, f.updated_at AS rejected_at,
                   j.title, j.institution, j.location, j.track, j.german_requirement,
                   j.score_pct, j.summary_en, j.description,
                   t.tier AS tailor_tier, t.passed AS audit_passed, t.packet_json
            FROM application_funnel f
            JOIN jobs j ON j.job_id = f.job_id
            LEFT JOIN rejection_analyses r ON r.job_id = f.job_id
            LEFT JOIN tailored_applications t ON t.job_id = f.job_id
            WHERE f.stage = 'rejected' AND r.job_id IS NULL
            ORDER BY f.updated_at DESC
            LIMIT ?
            """,
            (max(1, min(25, limit)),),
        ).fetchall()

    pending = []
    for row in rows:
        tailor_ctx = None
        if row["packet_json"]:
            try:
                pkt = json.loads(row["packet_json"])
                tailor_ctx = {
                    "tier": row["tailor_tier"],
                    "audit_passed": bool(row["audit_passed"]),
                    "triage_gaps": (pkt.get("triage") or {}).get("gaps_or_risks", []),
                    "tailored_headline": (pkt.get("clean_draft") or {}).get("tailored_headline", ""),
                    "tailored_summary": (pkt.get("clean_draft") or {}).get("tailored_summary", ""),
                }
            except Exception:
                pass
        pending.append({
            "job_id": row["job_id"],
            "title": row["title"],
            "company": row["institution"],
            "location": row["location"],
            "track": row["track"],
            "german_requirement": row["german_requirement"],
            "match_score": row["score_pct"],
            "job_summary": row["summary_en"],
            "description": (row["description"] or "")[:3500],
            "user_notes": row["interview_notes"] or "",
            "tailored_cv_used": tailor_ctx,
        })

    return {
        "has_pending": len(pending) > 0,
        "count": len(pending),
        "pending": pending,
        "master_cv": load_master_cv() if pending else None,
    }


@router.post("/api/rejections/ingest")
def ingest_rejection_analyses(payload: RejectionIngestIn):
    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    per_item_usd = round(payload.est_usd / max(1, len(payload.analyses)), 5) if payload.analyses else 0.0
    with _db() as con:
        for a in payload.analyses:
            cur = con.execute(
                """
                INSERT OR IGNORE INTO rejection_analyses (
                    job_id, primary_cause, summary, underemphasized_json,
                    genuine_gaps_json, tailoring_lessons_json, model, est_usd, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    a.job_id,
                    a.primary_cause[:60],
                    a.summary[:500],
                    json.dumps(a.underemphasized_strengths[:6], ensure_ascii=False),
                    json.dumps(a.genuine_gaps[:6], ensure_ascii=False),
                    json.dumps(a.tailoring_lessons[:6], ensure_ascii=False),
                    payload.model[:80],
                    per_item_usd,
                    now,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
        con.commit()
    return {"inserted": inserted, "skipped_duplicates": len(payload.analyses) - inserted}


@router.get("/api/rejections/insights")
def get_rejection_insights():
    with _db() as con:
        pending_cnt = con.execute(
            """
            SELECT COUNT(*) FROM application_funnel f
            LEFT JOIN rejection_analyses r ON r.job_id = f.job_id
            WHERE f.stage = 'rejected' AND r.job_id IS NULL
            """
        ).fetchone()[0]
        rows = con.execute(
            """
            SELECT r.*, j.title, j.institution, j.track
            FROM rejection_analyses r
            LEFT JOIN jobs j ON j.job_id = r.job_id
            ORDER BY r.analyzed_at DESC
            LIMIT 50
            """
        ).fetchall()

    cause_counts = {}
    all_lessons = []
    seen_l = set()
    items = []
    for r in rows:
        c = r["primary_cause"] or "unknown"
        cause_counts[c] = cause_counts.get(c, 0) + 1
        lessons = json.loads(r["tailoring_lessons_json"] or "[]")
        for ls in lessons:
            s = str(ls).strip()
            if s and s.lower() not in seen_l:
                seen_l.add(s.lower())
                all_lessons.append(s)
        items.append({
            "job_id": r["job_id"],
            "title": r["title"] or r["job_id"],
            "institution": r["institution"] or "",
            "track": r["track"] or "",
            "primary_cause": c,
            "summary": r["summary"],
            "underemphasized_strengths": json.loads(r["underemphasized_json"] or "[]"),
            "genuine_gaps": json.loads(r["genuine_gaps_json"] or "[]"),
            "tailoring_lessons": lessons,
            "model": r["model"],
            "est_usd": r["est_usd"],
            "analyzed_at": r["analyzed_at"],
        })

    return {
        "pending_count": pending_cnt,
        "analyzed_count": len(items),
        "cause_counts": dict(sorted(cause_counts.items(), key=lambda kv: -kv[1])),
        "active_lessons": all_lessons[:8],
        "analyses": items,
    }


@router.post("/api/rejections/run-now")
async def trigger_rejection_screening():
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await client.post(N8N_REJECTION_WEBHOOK, json={"source": "ui_manual_button"})
            if r.status_code >= 400:
                raise HTTPException(502, f"Rejection screening error ({r.status_code}): {r.text[:200]}")
            return r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Could not trigger rejection screening: {e}")


# --- Rejection Feedback Email Drafter (Small LLM) ---
N8N_FEEDBACK_EMAIL_WEBHOOK = os.environ.get(
    "N8N_FEEDBACK_EMAIL_WEBHOOK_URL",
    f"{N8N_BASE_URL}/webhook/sciscout-feedback-email",
)


class FeedbackEmailGenerateReq(BaseModel):
    language: str = "en"
    force: bool = False


class FeedbackEmailSaveReq(BaseModel):
    to_email: str = ""
    subject: str = ""
    body: str = ""
    language: str = "en"


async def _draft_feedback_email(job_id: str, language: str = "en", previous_stage: str = "applied", force: bool = False) -> dict:
    lang = "de" if (language or "en").strip().lower() == "de" else "en"
    with _db() as con:
        jrow = con.execute(
            "SELECT job_id, title, institution, location, track, ref_number, apply_email FROM jobs WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if not jrow:
            raise HTTPException(404, "Job not found")
        frow = con.execute(
            "SELECT stage, interview_notes FROM application_funnel WHERE job_id=?",
            (job_id,),
        ).fetchone()
        existing = con.execute(
            "SELECT * FROM rejection_feedback_emails WHERE job_id=?",
            (job_id,),
        ).fetchone()

    if existing and existing["body"] and not force and existing["language"] == lang:
        return {
            "exists": True,
            "cached": True,
            "job_id": job_id,
            "title": jrow["title"],
            "institution": jrow["institution"],
            "to_email": existing["to_email"] or (jrow["apply_email"] or ""),
            "subject": existing["subject"],
            "body": existing["body"],
            "language": existing["language"],
            "model": existing["model"],
            "est_usd": 0.0,
            "saved_est_usd": existing["est_usd"],
            "updated_at": existing["updated_at"],
        }

    payload = {
        "job_id": job_id,
        "title": jrow["title"] or "",
        "company": jrow["institution"] or "",
        "location": jrow["location"] or "",
        "track": jrow["track"] or "",
        "ref_number": jrow["ref_number"] or "",
        "previous_stage": previous_stage or (frow["stage"] if frow else "applied"),
        "interview_notes": (frow["interview_notes"] if frow else "") or "",
        "language": lang,
    }

    async with httpx.AsyncClient(timeout=45) as client:
        r = await client.post(N8N_FEEDBACK_EMAIL_WEBHOOK, json=payload)
        if r.status_code >= 400:
            raise HTTPException(502, f"Feedback email drafter error ({r.status_code}): {r.text[:200]}")
        res = r.json()

    subject = str(res.get("subject") or "").strip()
    body = str(res.get("body") or "").strip()
    if not subject or not body:
        raise HTTPException(502, "Feedback email drafter returned empty subject or body")

    model = str(res.get("model") or "deepseek/deepseek-v4.1-flash")
    est_usd = float(res.get("est_usd") or 0.0)
    to_email = (existing["to_email"] if existing and existing["to_email"] else (jrow["apply_email"] or ""))
    now = datetime.now(timezone.utc).isoformat()

    with _db() as con:
        con.execute(
            """
            INSERT INTO rejection_feedback_emails (job_id, to_email, subject, body, language, model, est_usd, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                to_email=CASE WHEN excluded.to_email != '' THEN excluded.to_email ELSE rejection_feedback_emails.to_email END,
                subject=excluded.subject,
                body=excluded.body,
                language=excluded.language,
                model=excluded.model,
                est_usd=excluded.est_usd,
                updated_at=excluded.updated_at
            """,
            (job_id, to_email, subject, body, lang, model, est_usd, now),
        )
        con.commit()

    return {
        "exists": True,
        "cached": False,
        "job_id": job_id,
        "title": jrow["title"],
        "institution": jrow["institution"],
        "to_email": to_email,
        "subject": subject,
        "body": body,
        "language": lang,
        "model": model,
        "est_usd": est_usd,
        "updated_at": now,
    }


async def _auto_draft_feedback_email_bg(job_id: str, previous_stage: str = "applied"):
    try:
        await _draft_feedback_email(job_id, language="en", previous_stage=previous_stage, force=False)
    except Exception as e:
        print(f"[feedback-email] background auto-draft failed for {job_id}: {e}", flush=True)


@router.get("/api/feedback-email/{job_id:path}")
def get_feedback_email(job_id: str):
    with _db() as con:
        jrow = con.execute(
            "SELECT job_id, title, institution, location, apply_email FROM jobs WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if not jrow:
            raise HTTPException(404, "Job not found")
        row = con.execute(
            "SELECT * FROM rejection_feedback_emails WHERE job_id=?",
            (job_id,),
        ).fetchone()
    if not row or not row["body"]:
        return {
            "exists": False,
            "job_id": job_id,
            "title": jrow["title"],
            "institution": jrow["institution"],
            "to_email": jrow["apply_email"] or "",
            "subject": "",
            "body": "",
            "language": "en",
            "model": "",
            "est_usd": 0.0,
            "updated_at": "",
        }
    return {
        "exists": True,
        "job_id": job_id,
        "title": jrow["title"],
        "institution": jrow["institution"],
        "to_email": row["to_email"] or (jrow["apply_email"] or ""),
        "subject": row["subject"],
        "body": row["body"],
        "language": row["language"],
        "model": row["model"],
        "est_usd": row["est_usd"],
        "updated_at": row["updated_at"],
    }


@router.post("/api/feedback-email/{job_id:path}")
async def generate_feedback_email(job_id: str, body: FeedbackEmailGenerateReq = FeedbackEmailGenerateReq()):
    return await _draft_feedback_email(job_id, language=body.language, force=body.force)


@router.put("/api/feedback-email/{job_id:path}")
def save_feedback_email(job_id: str, body: FeedbackEmailSaveReq):
    now = datetime.now(timezone.utc).isoformat()
    lang = "de" if (body.language or "en").strip().lower() == "de" else "en"
    with _db() as con:
        jrow = con.execute("SELECT job_id FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not jrow:
            raise HTTPException(404, "Job not found")
        con.execute(
            """
            INSERT INTO rejection_feedback_emails (job_id, to_email, subject, body, language, model, est_usd, updated_at)
            VALUES (?, ?, ?, ?, ?, 'edited', 0, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                to_email=excluded.to_email,
                subject=excluded.subject,
                body=excluded.body,
                language=excluded.language,
                updated_at=excluded.updated_at
            """,
            (job_id, body.to_email.strip(), body.subject.strip(), body.body.strip(), lang, now),
        )
        con.commit()
    return {"ok": True, "job_id": job_id, "updated_at": now}


# --- Manual Job URL Importer & Self-Learning Signal Extractor ---
N8N_URL_IMPORT_WEBHOOK = os.environ.get(
    "N8N_URL_IMPORT_WEBHOOK_URL",
    f"{N8N_BASE_URL}/webhook/sciscout-url-importer",
)


class ImportUrlReq(BaseModel):
    url: str
    note: str = ""
    manual_text: str = ""


def _validate_public_http_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        raise HTTPException(400, "Please enter a job posting URL.")
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    p = urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise HTTPException(400, "Invalid URL. Must start with http:// or https://")
    host = p.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.endswith(".home"):
        raise HTTPException(400, "Only public external job posting URLs are allowed.")
    try:
        for res in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(res[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise HTTPException(400, "Private/internal network addresses are not allowed.")
    except HTTPException:
        raise
    except Exception:
        pass
    return u


def _extract_job_posting_ld(html_text: str) -> Optional[dict]:
    blocks = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.S | re.I,
    )
    def find_jp(obj):
        if isinstance(obj, dict):
            t = obj.get("@type")
            if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                return obj
            for k in ("@graph", "mainEntity", "itemListElement"):
                if k in obj:
                    hit = find_jp(obj[k])
                    if hit:
                        return hit
        elif isinstance(obj, list):
            for el in obj:
                hit = find_jp(el)
                if hit:
                    return hit
        return None

    for b in blocks:
        try:
            data = json.loads(b.strip())
            jp = find_jp(data)
            if jp:
                # Strip HTML tags inside description so LLM sees clean compact text
                cleaned = dict(jp)
                if isinstance(cleaned.get("description"), str):
                    d = re.sub(r"<[^>]+>", " ", html_lib.unescape(cleaned["description"]))
                    cleaned["description"] = re.sub(r"\s+", " ", d).strip()[:7000]
                return cleaned
        except Exception:
            continue
    return None


def _html_to_clean_text(html_text: str) -> tuple[str, str]:
    tm = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.S | re.I)
    title = html_lib.unescape(re.sub(r"\s+", " ", tm.group(1))).strip() if tm else ""
    body = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", "\n", body)
    body = html_lib.unescape(body)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in body.splitlines()]
    text = "\n".join([ln for ln in lines if ln])
    return title, text[:12000]


@router.get("/api/learning/signals")
def list_learning_signals():
    with _db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT * FROM learned_search_signals ORDER BY created_at DESC LIMIT 30"
        ).fetchall()]
    out = []
    for r in rows:
        out.append({
            "job_id": r["job_id"],
            "source_url": r["source_url"],
            "title": r["title"],
            "institution": r["institution"],
            "track": r["track"],
            "ba_queries": json.loads(r["ba_queries_json"] or "[]"),
            "js_queries": json.loads(r["js_queries_json"] or "[]"),
            "role_keywords": json.loads(r["role_keywords_json"] or "[]"),
            "learning_summary": r["learning_summary"],
            "created_at": r["created_at"],
        })
    return {"signals": out, "count": len(out)}


@router.delete("/api/learning/signals/{job_id:path}")
def delete_learning_signal(job_id: str):
    with _db() as con:
        con.execute("DELETE FROM learned_search_signals WHERE job_id = ?", (job_id,))
        con.commit()
    return {"ok": True, "job_id": job_id}


@router.post("/api/jobs/import-url")
async def import_job_from_url(req: ImportUrlReq):
    url = _validate_public_http_url(req.url)
    manual_text = (req.manual_text or "").strip()

    page_title = ""
    json_ld = None
    page_text = ""
    fetch_err = ""

    if not manual_text:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,de;q=0.8",
        }
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=22, headers=headers) as client:
                r = await client.get(url)
                if r.status_code >= 400:
                    fetch_err = f"HTTP {r.status_code}"
                else:
                    html_str = r.text
                    json_ld = _extract_job_posting_ld(html_str)
                    page_title, page_text = _html_to_clean_text(html_str)
        except Exception as e:
            fetch_err = str(e)

        if not json_ld and len(page_text) < 220:
            raise HTTPException(
                422,
                f"Could not extract job text automatically from this URL ({fetch_err or 'JS-rendered or gated page'}). "
                f"Paste the job description into the optional 'Paste JD text' box below and submit again.",
            )
    else:
        page_text = manual_text[:12000]

    master_cv = load_master_cv()
    n8n_payload = {
        "url": url,
        "page_title": page_title,
        "json_ld": json_ld,
        "page_text": page_text[:9000],
        "user_note": (req.note or "").strip()[:500],
        "master_cv": master_cv,
    }

    try:
        async with httpx.AsyncClient(timeout=65) as client:
            r = await client.post(N8N_URL_IMPORT_WEBHOOK, json=n8n_payload)
            if r.status_code >= 400:
                raise HTTPException(502, f"URL parser workflow error ({r.status_code}): {r.text[:220]}")
            parsed = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Could not reach URL parser workflow: {e}")

    job = parsed.get("job") or {}
    ls = parsed.get("learned_signals") or {}
    title = str(job.get("title") or page_title or "").strip()
    institution = str(job.get("institution") or urlparse(url).hostname or "").strip()
    if not title:
        raise HTTPException(502, "AI parser could not identify a job title on this page.")

    norm_url = url.split("#")[0].strip()
    job_id = "url:" + hashlib.sha1(norm_url.encode("utf-8")).hexdigest()[:12]
    now = datetime.now(timezone.utc).isoformat()

    score_pct = max(0, min(100, int(job.get("score_pct") or 75)))
    score_domain = max(0, min(45, int(job.get("score_domain") or 35)))
    score_role = max(0, min(25, int(job.get("score_role") or 18)))
    score_language = max(0, min(15, int(job.get("score_language") or 12)))
    score_location = max(0, min(15, int(job.get("score_location") or 10)))
    location = str(job.get("location") or "Germany").strip()
    is_bavaria = 1 if (job.get("is_bavaria") or re.search(r"munich|münchen|bayern|bavaria|erlangen|nürnberg|würzburg|regensburg|augsburg|martinsried|planegg|freising", location, re.I)) else 0
    work_mode = str(job.get("work_mode") or "On-site").strip()
    track = str(job.get("track") or "Clinical Research & Trials").strip()
    german_req = str(job.get("german_requirement") or "None (English)").strip()
    summary_en = str(job.get("summary_en") or "").strip()
    fit_highlights = [str(x).strip() for x in (job.get("fit_highlights") or []) if str(x).strip()][:5]
    caveats = [str(x).strip() for x in (job.get("caveats") or []) if str(x).strip()][:4]
    description = str(job.get("description") or (json_ld.get("description") if isinstance(json_ld, dict) else "") or page_text[:4500]).strip()
    apply_email = str(job.get("apply_email") or "").strip()
    deadline = str(job.get("application_deadline") or "").strip()
    ref_number = str(job.get("ref_number") or "").strip()

    ba_queries = [str(x).strip() for x in (ls.get("ba_queries") or []) if str(x).strip()][:3]
    js_queries = [str(x).strip() for x in (ls.get("js_queries") or []) if str(x).strip()][:2]
    role_keywords = [str(x).strip().lower() for x in (ls.get("role_keywords") or []) if len(str(x).strip()) >= 3][:6]
    learning_summary = str(ls.get("learning_summary") or f"Target {track} roles similar to {title} at {institution}.").strip()[:300]
    fb_reason = f"Submitted target URL — {learning_summary}"[:120]

    with _db() as con:
        con.execute(
            """
            INSERT INTO jobs (
                job_id, source, ref_number, title, institution, location, is_bavaria, work_mode,
                score_pct, score_domain, score_role, score_language, score_location,
                track, german_requirement, summary_en, fit_highlights, caveats, description,
                direct_apply_url, direct_apply_type, apply_email, institution_url, source_url,
                published_at, scraped_at, status, is_favorite, user_feedback, feedback_reason, feedback_at,
                application_deadline
            ) VALUES (
                ?, 'Manual URL', ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, 'direct_ats', ?, ?, ?,
                ?, ?, 'saved', 1, 'liked', ?, ?,
                ?
            )
            ON CONFLICT(job_id) DO UPDATE SET
                title=excluded.title, institution=excluded.institution, location=excluded.location,
                is_bavaria=excluded.is_bavaria, work_mode=excluded.work_mode,
                score_pct=excluded.score_pct, score_domain=excluded.score_domain,
                score_role=excluded.score_role, score_language=excluded.score_language,
                score_location=excluded.score_location, track=excluded.track,
                german_requirement=excluded.german_requirement, summary_en=excluded.summary_en,
                fit_highlights=excluded.fit_highlights, caveats=excluded.caveats,
                description=excluded.description, apply_email=excluded.apply_email,
                application_deadline=excluded.application_deadline,
                is_favorite=1, user_feedback='liked', feedback_reason=excluded.feedback_reason,
                feedback_at=excluded.feedback_at, scraped_at=excluded.scraped_at
            """,
            (
                job_id, ref_number, title, institution, location, is_bavaria, work_mode,
                score_pct, score_domain, score_role, score_language, score_location,
                track, german_req, summary_en, json.dumps(fit_highlights, ensure_ascii=False),
                json.dumps(caveats, ensure_ascii=False), description,
                norm_url, apply_email, f"{urlparse(norm_url).scheme}://{urlparse(norm_url).netloc}", norm_url,
                now[:10], now, fb_reason, now, deadline,
            ),
        )
        con.execute(
            """
            INSERT INTO learned_search_signals (
                job_id, source_url, title, institution, track,
                ba_queries_json, js_queries_json, role_keywords_json, learning_summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                title=excluded.title, institution=excluded.institution, track=excluded.track,
                ba_queries_json=excluded.ba_queries_json, js_queries_json=excluded.js_queries_json,
                role_keywords_json=excluded.role_keywords_json, learning_summary=excluded.learning_summary,
                created_at=excluded.created_at
            """,
            (
                job_id, norm_url, title, institution, track,
                json.dumps(ba_queries, ensure_ascii=False),
                json.dumps(js_queries, ensure_ascii=False),
                json.dumps(role_keywords, ensure_ascii=False),
                learning_summary, now,
            ),
        )
        con.commit()

    return {
        "ok": True,
        "job": {
            "job_id": job_id,
            "title": title,
            "institution": institution,
            "location": location,
            "work_mode": work_mode,
            "track": track,
            "score_pct": score_pct,
            "german_requirement": german_req,
            "summary_en": summary_en,
            "fit_highlights": fit_highlights,
            "caveats": caveats,
            "direct_apply_url": norm_url,
        },
        "learned_signals": {
            "ba_queries": ba_queries,
            "js_queries": js_queries,
            "role_keywords": role_keywords,
            "learning_summary": learning_summary,
        },
        "used_json_ld": bool(json_ld),
        "model": parsed.get("model", "deepseek/deepseek-v4.1-flash"),
        "est_usd": parsed.get("est_usd", 0.0),
    }


# --- Scoring Optimizer (Direct Percentage Calibration & Active Learning) ---
class ScoreCalibrationReq(BaseModel):
    suggested_pct: int
    reason: str = ""


@router.get("/api/scoring/calibrations")
def list_score_calibrations():
    with _db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT * FROM score_calibrations ORDER BY updated_at DESC LIMIT 50"
        ).fetchall()]
    avg_delta = round(sum(r["delta_pct"] for r in rows) / len(rows), 1) if rows else 0.0
    return {
        "count": len(rows),
        "avg_delta": avg_delta,
        "up_count": sum(1 for r in rows if r["delta_pct"] > 0),
        "down_count": sum(1 for r in rows if r["delta_pct"] < 0),
        "calibrations": rows,
    }


@router.post("/api/scoring/calibrate/{job_id:path}")
def save_score_calibration(job_id: str, body: ScoreCalibrationReq):
    pct = max(0, min(100, int(body.suggested_pct)))
    reason = (body.reason or "").strip()[:300]
    now = datetime.now(timezone.utc).isoformat()
    with _db() as con:
        jrow = con.execute(
            "SELECT job_id, title, institution, track, work_mode, location, score_pct FROM jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if not jrow:
            raise HTTPException(404, "Job not found")
        prev = con.execute("SELECT ai_score_pct FROM score_calibrations WHERE job_id = ?", (job_id,)).fetchone()
        ai_pct = int(prev["ai_score_pct"]) if prev else int(jrow["score_pct"] or 0)
        delta = pct - ai_pct
        con.execute(
            """
            INSERT INTO score_calibrations (
                job_id, ai_score_pct, suggested_pct, delta_pct, reason,
                title, institution, track, work_mode, location, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                suggested_pct=excluded.suggested_pct,
                delta_pct=excluded.delta_pct,
                reason=excluded.reason,
                updated_at=excluded.updated_at
            """,
            (
                job_id, ai_pct, pct, delta, reason,
                jrow["title"] or "", jrow["institution"] or "", jrow["track"] or "",
                jrow["work_mode"] or "", jrow["location"] or "", now,
            ),
        )
        con.commit()
    return {
        "ok": True,
        "calibration": {
            "job_id": job_id,
            "ai_score_pct": ai_pct,
            "suggested_pct": pct,
            "delta_pct": delta,
            "reason": reason,
            "title": jrow["title"],
            "institution": jrow["institution"],
            "updated_at": now,
        },
        "expands_discovery": bool(pct >= 85 or delta >= 12),
    }


@router.delete("/api/scoring/calibrate/{job_id:path}")
def delete_score_calibration(job_id: str):
    with _db() as con:
        con.execute("DELETE FROM score_calibrations WHERE job_id = ?", (job_id,))
        con.commit()
    return {"ok": True, "job_id": job_id}

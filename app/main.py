import asyncio
import html
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

DB_PATH = os.environ.get("DB_PATH", "/app/data/jobs.db")
PROFILE_PATH = os.environ.get("PROFILE_PATH", "/app/data/profile.json")
DEFAULT_PROFILE_PATH = "/app/default_profile.json"
N8N_SCAN_WEBHOOK_URL = os.environ.get(
    "N8N_SCAN_WEBHOOK_URL", "http://host.docker.internal:5678/webhook/sciscout-scan"
)
PUBLIC_BOARD_URL = os.environ.get("PUBLIC_BOARD_URL", "http://localhost:8080")

app = FastAPI(title="SciScout API", version="1.0.0")

MIDDLEMAN_DOMAINS = {
    "arbeitsagentur.de",
    "arbeitnow.com",
    "arbeitnow.co.uk",
    "arbeitnow.fr",
    "arbeitnow.ch",
    "arbeitnow.nl",
    "jobicy.com",
    "jobi.cy",
    "himalayas.app",
    "aidevboard.com",
    "stepstone.de",
    "stepstone.com",
    "indeed.com",
    "monster.de",
    "monster.com",
    "stellenanzeigen.de",
    "jobvector.de",
    "jobvector.com",
    "xing.com",
    "linkedin.com",
    "meinestadt.de",
    "kimeta.de",
    "heyjobs.co",
    "academics.de",
    "academics.com",
    "karriere.de",
    "glassdoor.com",
    "glassdoor.de",
    "kununu.com",
    "finest-jobs.com",
    "jobware.de",
    "jooble.org",
    "adzuna.de",
    "adzuna.com",
    "careerjet.de",
    "careerjet.com",
    "talent.com",
    "neuvoo.de",
    "whatjobs.com",
    "google.com",
    "youtube.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "instagram.com",
    "doi.org",
    "orcid.org",
    "creativecommons.org",
    "w3.org",
    "schema.org",
}

KNOWN_ATS_DOMAINS = {
    "myworkdayjobs.com",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "personio.de",
    "personio.com",
    "persy.jobs",
    "smartrecruiters.com",
    "softgarden.io",
    "recruitee.com",
    "bamboohr.com",
    "dvinci.de",
    "dvinci-easy.com",
    "rexx-systems.com",
    "successfactors.eu",
    "successfactors.com",
    "jobs2web.com",
    "taleo.net",
    "icims.com",
    "join.com",
    "teamtailor.com",
    "workable.com",
    "coveto.de",
    "bite.de",
    "interamt.de",
    "stellenticket.de",
    "umantis.com",
    "onlyfy.jobs",
    "prescreen.io",
    "hrworks.de",
    "brassring.com",
    "avature.net",
    "oraclecloud.com",
    "eightfold.ai",
    "pinpointhq.com",
    "breezy.hr",
}

FOREIGN_LOC_RE = re.compile(
    r"\b(zurich|zürich|switzerland|schweiz|basel|geneva|genf|bern|lausanne|zug|"
    r"austria|österreich|oesterreich|vienna|wien|tirol|graz|salzburg|innsbruck|ebbs|"
    r"france|frankreich|paris|lyon|mably|strasbourg|"
    r"united kingdom|\buk\b|england|london|cambridge|oxford|edinburgh|"
    r"netherlands|niederlande|amsterdam|utrecht|rotterdam|belgium|brussels|"
    r"spain|madrid|barcelona|italy|milan|rome|poland|warsaw|krakow|turkey|istanbul|"
    r"usa|united states|canada|toronto|vancouver|australia|sydney|singapore|india|japan|"
    r"boston|san francisco|palo alto|new york|denver|hawthorne|long beach|seattle|austin|chicago|"
    r"remote\s*\(\s*(?:us|usa|uk|emea|americas|apac)\s*\))|(?:,\s*(?:ca|ma|ny|tx|wa|co|il|nc|pa|nj)\b)",
    re.I,
)

GERMAN_LOC_RE = re.compile(
    r"\b(germany|deutschland|bayern|bavaria|baden[-_ ]württemberg|baden[-_ ]wuerttemberg|"
    r"hessen|hesse|nordrhein[-_ ]westfalen|north rhine|niedersachsen|lower saxony|"
    r"sachsen|saxony|brandenburg|schleswig[-_ ]holstein|mecklenburg|thüringen|thueringen|"
    r"rheinland[-_ ]pfalz|saarland|"
    r"munich|münchen|berlin|hamburg|frankfurt|cologne|köln|stuttgart|düsseldorf|duesseldorf|"
    r"leipzig|dresden|heidelberg|tübingen|tuebingen|mainz|bonn|essen|göttingen|goettingen|"
    r"freiburg|mannheim|darmstadt|martinsried|planegg|penzberg|neuried|freising|regensburg|"
    r"würzburg|wuerzburg|erlangen|nürnberg|nuremberg|hannover|bremen|kiel|rostock|"
    r"jena|potsdam|ulm|aachen|münster|muenster|karlsruhe|braunschweig|marburg|gießen|giessen|"
    r"wuppertal|bochum|dortmund|bielefeld|lübeck|luebeck|greifswald|magdeburg|halle|augsburg|"
    r"konstanz|biberach|ingelheim|leverkusen|ludwigshafen|holzkirchen|tutzing)\b",
    re.I,
)

ARCHETYPE_PATTERNS = [
    ("role:PhD student role", 5.0, re.compile(r"\b(phd\s+(?:position|student|candidate|fellow)|doktorand\w*|promotionsstelle)\b", re.I)),
    ("role:Lab / Technical Assistant", 5.0, re.compile(r"\b(technische[\*\w\s:/-]*assistent\w*|biologielaborant\w*|\bbta\b|\bmta\b|\bmtla\b|\bcta\b|lab technician)\b", re.I)),
    ("role:Postdoctoral researcher", 3.5, re.compile(r"\b(postdoc\w*|post-doc\w*)\b", re.I)),
    ("role:Professorship", 4.0, re.compile(r"\b(professor\w*|w2[- ]level|w3[- ]level|juniorprofessor\w*)\b", re.I)),
    ("role:Project / Program Manager", 4.0, re.compile(r"\b(project manager|program manager|projektmanager\w*|alliance manager|product manager|study manager)\b", re.I)),
    ("role:Senior / Lead / Principal", 3.5, re.compile(r"\b(principal|senior|staff|team lead|group leader|head of|director)\b", re.I)),
    ("role:Computational / Data / Bioinfo", 3.5, re.compile(r"\b(bioinformatic\w*|computational\w*|genomic\w*|multiomic\w*|data scien\w*|datenwissenschaft\w*|data engineer\w*|biostatistic\w*)\b", re.I)),
    ("role:Commercial / Sales / Marketing", 4.5, re.compile(r"\b(marketing|sales|account manager|commercial|customer support|business development)\b", re.I)),
]

DOMAIN_PATTERNS = [
    ("topic:NGS & Genomics", 2.5, re.compile(r"\b(ngs|sequencing|rna[- ]seq|genomic\w*|transcriptom\w*)\b", re.I)),
    ("topic:Multiomics & Proteomics", 2.5, re.compile(r"\b(multiomic\w*|proteom\w*|metabolom\w*|single[- ]cell)\b", re.I)),
    ("topic:Immunology & Oncology", 2.5, re.compile(r"\b(immun\w*|oncolog\w*|cancer|tumor|vaccine|virolog\w*)\b", re.I)),
    ("topic:Clinical & Regulatory", 2.5, re.compile(r"\b(clinical trial\w*|clinical data|gxp|gcp|regulatory|compliance)\b", re.I)),
    ("topic:Biopharma & Medtech R&D", 2.5, re.compile(r"\b(biotech\w*|medtech\w*|biopharma\w*|medical device|diagnostics|drug discovery)\b", re.I)),
    ("topic:AI & Machine Learning", 2.5, re.compile(r"\b(machine learning|deep learning|\bai\b|artificial intelligence|llm|evaluation)\b", re.I)),
    ("topic:Python, Cloud & Pipelines", 2.0, re.compile(r"\b(python|nextflow|snakemake|pipeline\w*|hpc|slurm|docker|cloud)\b", re.I)),
]


def load_profile() -> Dict[str, Any]:
    os.makedirs(os.path.dirname(PROFILE_PATH), exist_ok=True)
    default_data = json.loads(Path(DEFAULT_PROFILE_PATH).read_text(encoding="utf-8"))
    p = Path(PROFILE_PATH)
    if not p.exists():
        p.write_text(json.dumps(default_data, indent=2, ensure_ascii=False), encoding="utf-8")
        return default_data
    try:
        saved = json.loads(p.read_text(encoding="utf-8"))
        return {**default_data, **saved}
    except Exception:
        return default_data


def save_profile(new_data: Dict[str, Any]) -> Dict[str, Any]:
    merged = {**load_profile(), **new_data}
    os.makedirs(os.path.dirname(PROFILE_PATH), exist_ok=True)
    Path(PROFILE_PATH).write_text(
        json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return merged


def get_db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    load_profile()
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                ref_number TEXT,
                title TEXT NOT NULL,
                institution TEXT NOT NULL,
                location TEXT,
                work_mode TEXT DEFAULT 'On-site',
                score_pct INTEGER DEFAULT 0,
                score_domain INTEGER DEFAULT 0,
                score_role INTEGER DEFAULT 0,
                score_language INTEGER DEFAULT 0,
                track TEXT DEFAULT 'R&D & Computational',
                german_requirement TEXT DEFAULT 'Unknown',
                summary_en TEXT,
                fit_highlights TEXT DEFAULT '[]',
                caveats TEXT DEFAULT '',
                description TEXT DEFAULT '',
                direct_apply_url TEXT NOT NULL,
                direct_apply_type TEXT DEFAULT 'Official Careers Page',
                apply_email TEXT DEFAULT '',
                institution_url TEXT DEFAULT '',
                source_url TEXT DEFAULT '',
                published_at TEXT,
                scraped_at TEXT NOT NULL,
                status TEXT DEFAULT 'new',
                applied_at TEXT,
                notes TEXT DEFAULT '',
                application_deadline TEXT DEFAULT '',
                is_favorite INTEGER DEFAULT 0,
                user_feedback TEXT DEFAULT '',
                feedback_reason TEXT DEFAULT '',
                feedback_at TEXT DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score_pct DESC);
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ran_at TEXT NOT NULL,
                fetched_total INTEGER DEFAULT 0,
                new_scored INTEGER DEFAULT 0,
                saved_matches INTEGER DEFAULT 0,
                model_used TEXT DEFAULT '',
                notes TEXT DEFAULT ''
            );
            """
        )


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def host_matches(hostname: str, domain_set: set) -> bool:
    h = (hostname or "").lower().strip(".")
    if h.startswith("www."):
        h = h[4:]
    if not h:
        return False
    return any(h == d or h.endswith("." + d) for d in domain_set)


def is_middleman_url(url: str) -> bool:
    if not url:
        return True
    if url.startswith("mailto:"):
        return False
    try:
        parsed = urlparse(url if "://" in url else "https://" + url)
        return host_matches(parsed.hostname or "", MIDDLEMAN_DOMAINS)
    except Exception:
        return True


def is_ats_url(url: str) -> bool:
    try:
        parsed = urlparse(url if "://" in url else "https://" + url)
        return host_matches(parsed.hostname or "", KNOWN_ATS_DOMAINS)
    except Exception:
        return False


def normalize_url(raw: str) -> str:
    if not raw:
        return ""
    u = raw.strip().strip(".,;)>]\"'")
    if u.lower().startswith(("https://mailto:", "http://mailto:")):
        u = re.sub(r"^https?://", "", u, flags=re.I)
    if u.lower().startswith("mailto:"):
        return u
    if u.startswith("www."):
        u = "https://" + u
    if not u.startswith(("http://", "https://")):
        if re.match(r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(/.*)?$", u):
            u = "https://" + u
        else:
            return ""
    if re.search(r"\.(png|jpg|jpeg|gif|svg|webp|css|js|pdf)(\?|$)", u, re.I):
        return ""
    return u


def extract_emails_and_urls(text: str) -> tuple[List[str], List[str]]:
    if not text:
        return [], []
    cleaned = text.replace("\xa0", " ").replace("&nbsp;", " ")
    raw_emails = re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", cleaned)
    emails: List[str] = []
    for e in raw_emails:
        el = e.lower().strip(".")
        domain = el.split("@")[-1]
        if not host_matches(domain, MIDDLEMAN_DOMAINS) and not el.endswith((".png", ".jpg")):
            if el not in emails:
                emails.append(el)

    raw_urls = re.findall(r"(?:https?://|www\.)[^\s<>\"\'\)\]]+", cleaned)
    urls: List[str] = []
    for ru in raw_urls:
        nu = normalize_url(ru)
        if nu.lower().startswith("mailto:"):
            addr = nu[7:].split("?")[0].strip().lower()
            if addr and addr not in emails:
                emails.append(addr)
            continue
        if nu and not is_middleman_url(nu) and nu not in urls:
            urls.append(nu)
    return emails, urls


async def probe_url(client: httpx.AsyncClient, url: str) -> Optional[str]:
    try:
        resp = await client.get(url, follow_redirects=True, timeout=4.0)
        final_url = str(resp.url)
        if resp.status_code < 400 and not is_middleman_url(final_url):
            return final_url
    except Exception:
        pass
    return None


async def ddg_discover_career_url(client: httpx.AsyncClient, institution: str) -> Optional[str]:
    if not institution or len(institution.strip()) < 2:
        return None
    q = quote(f'"{institution}" careers OR karriere OR jobs')
    try:
        resp = await client.get(
            f"https://html.duckduckgo.com/html/?q={q}",
            timeout=5.0,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return None
        matches = re.findall(r"uddg=([^&\"'>]+)", resp.text)
        candidates = [unquote(m) for m in matches] or re.findall(
            r'class="result__a"[^>]*href="(https?://[^"]+)"', resp.text
        )
        for cand in candidates[:8]:
            nu = normalize_url(cand)
            if nu and not is_middleman_url(nu):
                return nu
    except Exception:
        pass
    return None


async def resolve_direct_apply(client: httpx.AsyncClient, item: Dict[str, Any]) -> Dict[str, str]:
    title = item.get("title") or "Position"
    ref = item.get("ref_number") or ""
    institution = item.get("institution") or ""
    desc = item.get("description") or ""
    source_url = item.get("source_url") or ""

    desc_emails, desc_urls = extract_emails_and_urls(desc)
    explicit_urls: List[str] = []
    for field in ("direct_apply_url", "apply_url_in_text", "externe_url", "partner_url"):
        val = normalize_url(str(item.get(field) or ""))
        if val.lower().startswith("mailto:"):
            addr = val[7:].split("?")[0].strip().lower()
            if addr and addr not in desc_emails:
                desc_emails.insert(0, addr)
        elif val and not is_middleman_url(val) and val not in explicit_urls:
            explicit_urls.append(val)

    career_desc_urls = [
        u for u in desc_urls
        if is_ats_url(u) or re.search(r"(career|karriere|job|stellen|vacanc|bewerb|apply|recrui)", u, re.I)
    ]
    other_desc_urls = [u for u in desc_urls if u not in career_desc_urls]
    all_candidate_urls = explicit_urls + career_desc_urls + other_desc_urls

    llm_email = (item.get("apply_email_in_text") or "").strip().lower()
    if llm_email and "@" in llm_email and not host_matches(llm_email.split("@")[-1], MIDDLEMAN_DOMAINS):
        if llm_email not in desc_emails:
            desc_emails.insert(0, llm_email)

    best_web_url = ""
    best_web_type = ""
    for u in all_candidate_urls:
        if is_ats_url(u):
            best_web_url, best_web_type = u, "Direct ATS Portal"
            break
        if re.search(r"(career|karriere|job|stellen|vacanc|bewerb|apply)", u, re.I):
            best_web_url, best_web_type = u, "Official Careers Page"
            break
    if not best_web_url and all_candidate_urls:
        best_web_url, best_web_type = all_candidate_urls[0], "Official Institution Page"

    official_domain = re.sub(r"^https?://", "", (item.get("official_institution_domain") or "").strip().lower()).split("/")[0].strip()
    if official_domain.startswith("www."):
        official_domain = official_domain[4:]
    if not official_domain and desc_emails:
        email_dom = desc_emails[0].split("@")[-1]
        if email_dom not in {"gmail.com", "outlook.com", "yahoo.com", "gmx.de", "web.de", "t-online.de"}:
            official_domain = email_dom

    if not best_web_url and official_domain and not host_matches(official_domain, MIDDLEMAN_DOMAINS):
        probe_candidates = [
            f"https://jobs.{official_domain}",
            f"https://careers.{official_domain}",
            f"https://{official_domain}/careers",
            f"https://{official_domain}/karriere",
            f"https://www.{official_domain}/careers",
            f"https://www.{official_domain}/karriere",
            f"https://{official_domain}/en/careers",
            f"https://{official_domain}/jobs",
        ]
        results = await asyncio.gather(*(probe_url(client, pu) for pu in probe_candidates))
        for res in results:
            if res:
                best_web_url = res
                best_web_type = "Direct ATS Portal" if is_ats_url(res) else "Official Careers Page"
                break
        if not best_web_url:
            root_ok = await probe_url(client, f"https://{official_domain}")
            if root_ok:
                best_web_url, best_web_type = root_ok, "Official Institution Site"

    if not best_web_url and institution:
        discovered = await ddg_discover_career_url(client, institution)
        if discovered:
            best_web_url = discovered
            best_web_type = "Direct ATS Portal" if is_ats_url(discovered) else "Official Careers Page"

    apply_email = desc_emails[0] if desc_emails else ""
    if apply_email and (not best_web_url or best_web_type in ("Official Institution Site", "Official Institution Page")):
        subj = quote(f"Application: {title}" + (f" (Ref: {ref})" if ref else ""))
        return {
            "direct_apply_url": f"mailto:{apply_email}?subject={subj}",
            "direct_apply_type": "Direct HR Email",
            "apply_email": apply_email,
            "institution_url": best_web_url or (f"https://{official_domain}" if official_domain else ""),
        }

    if best_web_url:
        return {
            "direct_apply_url": best_web_url,
            "direct_apply_type": best_web_type,
            "apply_email": apply_email,
            "institution_url": best_web_url,
        }

    fallback = source_url or f"https://duckduckgo.com/?q={quote(institution + ' ' + title + ' careers')}"
    return {
        "direct_apply_url": fallback,
        "direct_apply_type": "Search / Listing Fallback",
        "apply_email": apply_email,
        "institution_url": "",
    }


def is_strictly_germany(loc: str) -> bool:
    s = (loc or "").strip()
    if not s or FOREIGN_LOC_RE.search(s):
        return False
    return bool(GERMAN_LOC_RE.search(s))


def clean_relocation_caveat(caveat: str, relocation_ok: bool = True) -> str:
    if not caveat or not relocation_ok:
        return caveat or ""
    parts = [p.strip() for p in re.split(r"[.;]\s+", caveat) if p.strip()]
    kept = [
        p for p in parts
        if not re.search(r"\b(relocat\w*|commut\w*|located in [a-zäöüß]+|based in [a-zäöüß]+|on-site in [a-zäöüß]+)\b", p, re.I)
    ]
    return "; ".join(kept)


def normalize_deadline(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if s.lower() in ("rolling", "open", "open until filled", "until filled"):
        return "rolling"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(20\d{2})$", s)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return ""


def fallback_extract_deadline(desc: str) -> str:
    if not desc:
        return ""
    cleaned = desc.replace("\xa0", " ").replace("&#32;", " ").replace("*", "")
    if re.search(r"(advertised until (?:it is )?filled|open until filled|solange die stelle|fortlaufend)", cleaned, re.I):
        return "rolling"
    patterns = [
        r"(?:bewerbungsschluss|bewerbungsfrist|application deadline|closing date(?: for applications)?|deadline for (?:submission|applications)|applications? [^\n.]{0,60}?\bby)\s*[:is]*\s*(\d{1,2}\.\d{1,2}\.20\d{2}|20\d{2}-\d{2}-\d{2})",
        r"(?:bis(?: spätestens)? zum|spätestens bis(?: zum)?)\s*(\d{1,2}\.\d{1,2}\.20\d{2})",
    ]
    for pat in patterns:
        m = re.search(pat, cleaned, re.I)
        if m:
            norm = normalize_deadline(m.group(1))
            if norm:
                return norm
    return ""


def extract_job_signals(job: Dict[str, Any]) -> List[tuple[str, float]]:
    title = str(job.get("title") or "")
    summary = str(job.get("summary_en") or "")
    desc_head = str(job.get("description") or "")[:1800]
    track = str(job.get("track") or "")
    mode = str(job.get("work_mode") or "")
    inst = str(job.get("institution") or "").strip()

    signals: List[tuple[str, float]] = []
    for label, weight, pat in ARCHETYPE_PATTERNS:
        if pat.search(title) or pat.search(summary[:220]):
            signals.append((label, weight))
    text_blob = f"{title} {summary} {desc_head}"
    for label, weight, pat in DOMAIN_PATTERNS:
        if pat.search(text_blob):
            signals.append((label, weight))
    if track:
        signals.append((f"track:{track}", 2.0))
    if mode:
        signals.append((f"mode:{mode}", 1.5))
    if inst and len(inst) > 2:
        signals.append((f"inst:{inst[:36]}", 2.5))
    return signals


def compute_preference_model(all_rows: List[Dict[str, Any]], calibrations: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    liked = [
        r for r in all_rows
        if (r.get("is_favorite") or r.get("status") in ("saved", "applied") or r.get("user_feedback") == "liked")
        and r.get("user_feedback") != "disliked"
    ]
    disliked = [r for r in all_rows if r.get("user_feedback") == "disliked"]

    pos_counts: Dict[str, float] = {}
    neg_counts: Dict[str, float] = {}

    for r in liked:
        for sig, w in extract_job_signals(r):
            pos_counts[sig] = pos_counts.get(sig, 0.0) + w

    for r in disliked:
        reason = (r.get("feedback_reason") or "").lower()
        reason_mult = 1.35 if reason else 1.0
        for sig, w in extract_job_signals(r):
            neg_counts[sig] = neg_counts.get(sig, 0.0) + (w * reason_mult)
        if "phd" in reason or "junior" in reason:
            neg_counts["role:PhD student role"] = neg_counts.get("role:PhD student role", 0.0) + 6.0
        if "wet-lab" in reason or "lab" in reason:
            neg_counts["role:Lab / Technical Assistant"] = neg_counts.get("role:Lab / Technical Assistant", 0.0) + 6.0
        if "sales" in reason or "commercial" in reason:
            neg_counts["role:Commercial / Sales / Marketing"] = neg_counts.get("role:Commercial / Sales / Marketing", 0.0) + 6.0

    row_by_id = {r["job_id"]: r for r in all_rows}
    for cal in (calibrations or []):
        delta = int(cal.get("delta_pct") or 0)
        if abs(delta) < 3:
            continue
        ref_row = row_by_id.get(cal["job_id"]) or cal
        strength = min(3.0, abs(delta) / 14.0)
        reason_l = (cal.get("reason") or "").lower()
        target_map = pos_counts if delta > 0 else neg_counts
        for sig, w in extract_job_signals(ref_row):
            target_map[sig] = target_map.get(sig, 0.0) + (w * strength)
        if delta < 0:
            if "wet-lab" in reason_l or "bench" in reason_l:
                neg_counts["role:Lab / Technical Assistant"] = neg_counts.get("role:Lab / Technical Assistant", 0.0) + (4.0 * strength)
            if "junior" in reason_l or "phd student" in reason_l:
                neg_counts["role:PhD student role"] = neg_counts.get("role:PhD student role", 0.0) + (4.0 * strength)
            if "sales" in reason_l or "commercial" in reason_l:
                neg_counts["role:Commercial / Sales / Marketing"] = neg_counts.get("role:Commercial / Sales / Marketing", 0.0) + (4.0 * strength)

    net_weights: Dict[str, float] = {}
    for sig in set(pos_counts) | set(neg_counts):
        diff = pos_counts.get(sig, 0.0) - neg_counts.get(sig, 0.0)
        if abs(diff) >= 1.2:
            net_weights[sig] = max(-7.5, min(6.5, diff * 0.85))

    pos_sorted = sorted([(k.split(":", 1)[1], round(v, 1)) for k, v in net_weights.items() if v > 0.8], key=lambda x: -x[1])[:8]
    neg_sorted = sorted([(k.split(":", 1)[1], round(v, 1)) for k, v in net_weights.items() if v < -0.8], key=lambda x: x[1])[:8]

    return {
        "liked": liked,
        "disliked": disliked,
        "net_weights": net_weights,
        "positive_signals": [label for label, _ in pos_sorted],
        "negative_signals": [label for label, _ in neg_sorted],
    }


def apply_preference_scoring(rows: List[Dict[str, Any]], calibrations: Optional[List[Dict[str, Any]]] = None) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    cals = calibrations or []
    cal_map = {c["job_id"]: c for c in cals}
    model = compute_preference_model(rows, calibrations=cals)
    weights = model["net_weights"]
    has_training = bool(model["liked"] or model["disliked"] or cals)

    for r in rows:
        base = int(r.get("score_pct") or 0)
        r["base_score_pct"] = base
        cal = cal_map.get(r["job_id"])
        if cal:
            r["calibrated"] = True
            r["calibrated_ai_pct"] = int(cal["ai_score_pct"])
            r["calibrated_reason"] = cal.get("reason") or ""
            r["score_pct"] = int(cal["suggested_pct"])
            r["pref_delta"] = int(cal["delta_pct"])
            r["pref_reasons"] = [f"Calibrated ({cal['reason'][:45]})"] if cal.get("reason") else ["Direct score calibration"]
            continue
        r["calibrated"] = False
        r["calibrated_ai_pct"] = base
        r["calibrated_reason"] = ""
        if not has_training or r.get("status") == "auto_hidden":
            r["pref_delta"] = 0
            r["pref_reasons"] = []
            continue

        raw_delta = 0.0
        matched_pos: List[str] = []
        matched_neg: List[str] = []
        for sig, _ in extract_job_signals(r):
            w = weights.get(sig, 0.0)
            if w != 0.0:
                raw_delta += w
                clean_lbl = sig.split(":", 1)[1]
                if w > 0 and clean_lbl not in matched_pos:
                    matched_pos.append(clean_lbl)
                elif w < 0 and clean_lbl not in matched_neg:
                    matched_neg.append(clean_lbl)

        if r.get("is_favorite") or r.get("status") == "saved":
            raw_delta = max(raw_delta, 4.0)

        delta = int(round(max(-18.0, min(12.0, raw_delta))))
        r["pref_delta"] = delta
        r["score_pct"] = max(0, min(100, base + delta))
        r["pref_reasons"] = matched_pos[:2] if delta > 0 else (matched_neg[:2] if delta < 0 else [])

    return rows, model


class IngestPayload(BaseModel):
    jobs: List[Dict[str, Any]] = Field(default_factory=list)
    fetched_total: int = 0
    new_scored: int = 0
    model_used: str = "google/gemini-3.8-flash"
    notes: str = ""


class StatusPatch(BaseModel):
    status: Optional[str] = None
    is_favorite: Optional[bool] = None
    user_feedback: Optional[str] = None
    feedback_reason: Optional[str] = None
    notes: Optional[str] = None
    application_deadline: Optional[str] = None


@app.api_route("/api/health", methods=["GET", "HEAD"])
def health() -> Dict[str, Any]:
    prof = load_profile()
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM jobs WHERE status NOT IN ('hidden', 'auto_hidden')").fetchone()[0]
        last_scan = conn.execute(
            "SELECT ran_at, fetched_total, new_scored, saved_matches, model_used FROM scan_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return {
        "status": "ok",
        "service": prof.get("board_title", "SciScout"),
        "visible_jobs": total,
        "last_scan": dict(last_scan) if last_scan else None,
    }


@app.get("/api/profile")
def get_profile() -> Dict[str, Any]:
    return load_profile()


@app.put("/api/profile")
def update_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    updated = save_profile(payload)
    return {"ok": True, "profile": updated}


@app.get("/api/known-ids")
def known_ids() -> Dict[str, Any]:
    with get_db() as conn:
        rows = conn.execute("SELECT job_id FROM jobs").fetchall()
    return {"ids": [r["job_id"] for r in rows], "count": len(rows)}


@app.post("/api/resolve-and-ingest")
async def resolve_and_ingest(payload: IngestPayload) -> Dict[str, Any]:
    prof = load_profile()
    strict_de = bool(prof.get("strict_germany_only", True))
    relocation_ok = bool(prof.get("relocation_ok", True))
    min_vis = int(prof.get("min_visible_score", 42))
    now_iso = datetime.now(timezone.utc).isoformat()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(headers=headers, verify=False) as client:
        async def resolve_one(j: Dict[str, Any]) -> Dict[str, Any]:
            async with sem:
                res = await resolve_direct_apply(client, j)
                return {**j, **res}

        resolved_jobs = await asyncio.gather(*(resolve_one(j) for j in payload.jobs))

    saved_count = 0
    with get_db() as conn:
        for j in resolved_jobs:
            jid = str(j.get("job_id") or "").strip()
            if not jid:
                continue
            highlights = j.get("fit_highlights") or []
            if not isinstance(highlights, str):
                highlights = json.dumps(highlights, ensure_ascii=False)

            loc = str(j.get("location") or "Germany")
            llm_geo_ok = j.get("is_location_eligible", j.get("is_germany_based", True))
            valid_geo = (bool(llm_geo_ok) and is_strictly_germany(loc)) if strict_de else bool(llm_geo_ok)
            caveat_clean = clean_relocation_caveat(str(j.get("caveats") or ""), relocation_ok=relocation_ok)
            pct_val = int(j.get("score_pct") or 0) if valid_geo else 0
            row_status = "new" if (valid_geo and pct_val >= min_vis) else "auto_hidden"

            desc_str = str(j.get("description") or "")[:15000]
            deadline_str = normalize_deadline(str(j.get("application_deadline") or "")) or fallback_extract_deadline(desc_str)

            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, source, ref_number, title, institution, location,
                    work_mode, score_pct, score_domain, score_role, score_language,
                    track, german_requirement, summary_en, fit_highlights, caveats, description,
                    direct_apply_url, direct_apply_type, apply_email, institution_url, source_url,
                    published_at, scraped_at, status, application_deadline
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                ON CONFLICT(job_id) DO UPDATE SET
                    location=excluded.location,
                    score_pct=excluded.score_pct,
                    score_domain=excluded.score_domain,
                    score_role=excluded.score_role,
                    score_language=excluded.score_language,
                    track=excluded.track,
                    german_requirement=excluded.german_requirement,
                    summary_en=excluded.summary_en,
                    fit_highlights=excluded.fit_highlights,
                    caveats=excluded.caveats,
                    direct_apply_url=excluded.direct_apply_url,
                    direct_apply_type=excluded.direct_apply_type,
                    apply_email=excluded.apply_email,
                    institution_url=excluded.institution_url,
                    application_deadline=CASE WHEN excluded.application_deadline != '' THEN excluded.application_deadline ELSE jobs.application_deadline END,
                    status=CASE WHEN excluded.score_pct < ? AND jobs.user_feedback = '' THEN 'auto_hidden' ELSE jobs.status END
                """,
                (
                    jid,
                    str(j.get("source") or "Jobsuche"),
                    str(j.get("ref_number") or ""),
                    str(j.get("title") or "Untitled Role"),
                    str(j.get("institution") or "Unknown Institution"),
                    loc,
                    str(j.get("work_mode") or "On-site"),
                    pct_val,
                    int(j.get("score_domain") or 0) if valid_geo else 0,
                    int(j.get("score_role") or 0) if valid_geo else 0,
                    int(j.get("score_language") or 0) if valid_geo else 0,
                    str(j.get("track") or "R&D & Computational"),
                    str(j.get("german_requirement") or "Unknown"),
                    str(j.get("summary_en") or ""),
                    highlights,
                    caveat_clean,
                    desc_str,
                    str(j.get("direct_apply_url") or ""),
                    str(j.get("direct_apply_type") or "Official Careers Page"),
                    str(j.get("apply_email") or ""),
                    str(j.get("institution_url") or ""),
                    str(j.get("source_url") or ""),
                    str(j.get("published_at") or now_iso[:10]),
                    now_iso,
                    row_status,
                    deadline_str,
                    min_vis,
                ),
            )
            if valid_geo and pct_val >= min_vis:
                saved_count += 1

        conn.execute(
            """
            INSERT INTO scan_runs (ran_at, fetched_total, new_scored, saved_matches, model_used, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (now_iso, payload.fetched_total, payload.new_scored, saved_count, payload.model_used, payload.notes),
        )

    digest = build_weekly_digest(days=8, min_score=int(prof.get("digest_min_score", 65)))
    return {
        "ok": True,
        "ingested": saved_count,
        "recipient_email": prof.get("recipient_email", ""),
        "digest_subject": digest["subject"],
        "digest_top_count": digest["count"],
        "digest_html": digest["html"],
        "digest_text": digest["text"],
    }


@app.get("/api/jobs")
def list_jobs(include_hidden: bool = True) -> Dict[str, Any]:
    prof = load_profile()
    with get_db() as conn:
        all_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM jobs WHERE status != 'auto_hidden' ORDER BY score_pct DESC, published_at DESC, scraped_at DESC"
            ).fetchall()
        ]
        for r in all_rows:
            try:
                r["fit_highlights"] = json.loads(r.get("fit_highlights") or "[]")
            except Exception:
                r["fit_highlights"] = []

        try:
            cal_rows = [dict(c) for c in conn.execute("SELECT * FROM score_calibrations ORDER BY updated_at DESC LIMIT 50").fetchall()]
        except Exception:
            cal_rows = []
        scored_rows, model = apply_preference_scoring(all_rows, calibrations=cal_rows)
        if not include_hidden:
            scored_rows = [r for r in scored_rows if r.get("status") != "hidden"]
        scored_rows.sort(key=lambda x: (x.get("score_pct", 0), x.get("published_at") or ""), reverse=True)
        last_scan = conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()

    return {
        "jobs": scored_rows,
        "profile": prof,
        "last_scan": dict(last_scan) if last_scan else None,
        "preference_summary": {
            "liked_count": len(model["liked"]),
            "disliked_count": len(model["disliked"]),
            "calibrations_count": len(cal_rows),
            "avg_calibration_delta": round(sum(c["delta_pct"] for c in cal_rows) / len(cal_rows), 1) if cal_rows else 0.0,
            "calibrations": cal_rows[:20],
            "positive_signals": model["positive_signals"],
            "negative_signals": model["negative_signals"],
        },
    }


@app.get("/api/preference-profile")
def get_preference_profile() -> Dict[str, Any]:
    with get_db() as conn:
        all_rows = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE status != 'auto_hidden'").fetchall()]
        try:
            sig_rows = [dict(r) for r in conn.execute("SELECT * FROM learned_search_signals ORDER BY created_at DESC LIMIT 20").fetchall()]
        except Exception:
            sig_rows = []
        try:
            cal_rows = [dict(c) for c in conn.execute("SELECT * FROM score_calibrations ORDER BY updated_at DESC LIMIT 30").fetchall()]
        except Exception:
            cal_rows = []
    model = compute_preference_model(all_rows, calibrations=cal_rows)
    liked_examples = [
        {
            "job_id": r["job_id"],
            "title": r["title"],
            "institution": r["institution"],
            "track": r["track"],
            "work_mode": r["work_mode"],
        }
        for r in sorted(model["liked"], key=lambda x: x.get("feedback_at") or "", reverse=True)[:15]
    ]
    disliked_examples = [
        {
            "job_id": r["job_id"],
            "title": r["title"],
            "institution": r["institution"],
            "track": r["track"],
            "reason": r.get("feedback_reason") or "",
        }
        for r in sorted(model["disliked"], key=lambda x: x.get("feedback_at") or "", reverse=True)[:20]
    ]

    addon_lines: List[str] = []
    if liked_examples or disliked_examples:
        addon_lines.append("\nLEARNED PREFERENCE TRAINING DATA (FROM CANDIDATE SHORTLISTS & REMOVALS):")
        if liked_examples:
            addon_lines.append("FAVORITED / SHORTLISTED ROLES (Boost structurally similar roles by +5 to +10 pts):")
            for ex in liked_examples[:10]:
                addon_lines.append(f'- LIKED: "{ex["title"]}" at {ex["institution"]} ({ex["track"]}, {ex["work_mode"]})')
        if model["positive_signals"]:
            addon_lines.append("Learned Positive Signals: " + ", ".join(model["positive_signals"]))
        if disliked_examples:
            addon_lines.append("EXPLICITLY REMOVED / REJECTED ROLES (Penalize structurally similar roles by -10 to -22 pts):")
            for ex in disliked_examples[:12]:
                rsn = f" — Reason: {ex['reason']}" if ex["reason"] else ""
                addon_lines.append(f'- REMOVED: "{ex["title"]}" at {ex["institution"]} ({ex["track"]}){rsn}')
        if model["negative_signals"]:
            addon_lines.append("Learned Negative Signals to Penalize: " + ", ".join(model["negative_signals"]))

    learned_ba: List[str] = []
    learned_js: List[str] = []
    learned_kw: List[str] = []
    submitted_urls: List[Dict[str, Any]] = []
    seen_ba, seen_js, seen_kw = set(), set(), set()

    for sr in sig_rows:
        submitted_urls.append({
            "job_id": sr["job_id"],
            "title": sr["title"],
            "institution": sr["institution"],
            "track": sr["track"],
            "learning_summary": sr["learning_summary"],
        })
        for q in json.loads(sr.get("ba_queries_json") or "[]"):
            ql = str(q).strip()
            if ql and ql.lower() not in seen_ba:
                seen_ba.add(ql.lower()); learned_ba.append(ql)
        for q in json.loads(sr.get("js_queries_json") or "[]"):
            ql = str(q).strip()
            if ql and ql.lower() not in seen_js:
                seen_js.add(ql.lower()); learned_js.append(ql)
        for k in json.loads(sr.get("role_keywords_json") or "[]"):
            kl = str(k).strip().lower()
            if len(kl) >= 3 and kl not in seen_kw:
                seen_kw.add(kl); learned_kw.append(kl)

    _stop = {
        "the", "and", "for", "with", "from", "into", "that", "this", "role", "position", "job",
        "und", "der", "die", "das", "mit", "für", "von", "zur", "zum", "im", "in", "at", "of", "to",
        "senior", "junior", "full", "time", "part", "remote", "hybrid", "onsite",
    }
    def _clean_search_title(raw_t: str) -> str:
        t = re.sub(r"\([^)]*(?:m/f/d|m/w/d|w/m/d|f/m/d|d/m/w|gn|all genders|phd|dr\.)[^)]*\)", "", raw_t or "", flags=re.I)
        t = re.sub(r"\s*[-–—|/,].*$", "", t).strip()
        t = re.sub(r"\s+", " ", t).strip()
        words = t.split()
        return " ".join(words[:4]) if len(words) > 4 else t

    for c in cal_rows:
        if int(c.get("suggested_pct") or 0) >= 85 or int(c.get("delta_pct") or 0) >= 12:
            q_title = _clean_search_title(c.get("title") or "")
            if len(q_title) >= 5:
                if q_title.lower() not in seen_ba:
                    seen_ba.add(q_title.lower()); learned_ba.append(q_title)
                js_q = q_title.lower()
                if js_q not in seen_js:
                    seen_js.add(js_q); learned_js.append(js_q)
                for tok in re.findall(r"[a-zA-ZäöüÄÖÜß-]{4,}", q_title.lower()):
                    if tok not in _stop and tok not in seen_kw:
                        seen_kw.add(tok); learned_kw.append(tok)

    if cal_rows:
        addon_lines.append("\nSCORING OPTIMIZER CALIBRATIONS (DIRECT % CORRECTIONS — USE AS FEW-SHOT SCORING ANCHORS):")
        for c in cal_rows[:12]:
            direction = "CALIBRATE UP" if c["delta_pct"] > 0 else ("CALIBRATE DOWN" if c["delta_pct"] < 0 else "CONFIRMED")
            sign = "+" if c["delta_pct"] > 0 else ""
            rsn = f' — Reason: "{c["reason"]}"' if c.get("reason") else ""
            addon_lines.append(f'- {direction}: "{c["title"]}" at {c["institution"]} ({c["track"]}, {c["work_mode"]}) — AI scored {c["ai_score_pct"]}%, Candidate set {c["suggested_pct"]}% ({sign}{c["delta_pct"]}%){rsn}')

    if submitted_urls:
        addon_lines.append("\nMANUALLY SUBMITTED TARGET URLS (HIGHEST-PRIORITY SELF-LEARNING — Boost similar roles/companies by +8 to +14 pts):")
        for su in submitted_urls[:8]:
            addon_lines.append(f'- TARGET: "{su["title"]}" at {su["institution"]} ({su["track"]}) — {su["learning_summary"]}')

    return {
        "liked_count": len(model["liked"]),
        "disliked_count": len(model["disliked"]),
        "positive_signals": model["positive_signals"],
        "negative_signals": model["negative_signals"],
        "liked_examples": liked_examples,
        "disliked_examples": disliked_examples,
        "learned_ba_queries": learned_ba[:6],
        "learned_js_queries": learned_js[:5],
        "learned_role_keywords": learned_kw[:24],
        "submitted_urls": submitted_urls[:10],
        "calibrations_count": len(cal_rows),
        "score_calibrations": cal_rows[:15],
        "llm_prompt_addon": "\n".join(addon_lines),
    }


@app.patch("/api/jobs/{job_id:path}/status")
def update_job_status(job_id: str, patch: StatusPatch) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        row = conn.execute("SELECT job_id, status, is_favorite, user_feedback FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        cur_status = patch.status if patch.status is not None else row["status"]
        cur_fav = (1 if patch.is_favorite else 0) if patch.is_favorite is not None else int(row["is_favorite"] or 0)

        if patch.status is not None:
            if patch.status not in ("new", "saved", "applied", "hidden"):
                raise HTTPException(status_code=400, detail="Invalid status")
            applied_at = now_iso if patch.status == "applied" else None
            conn.execute(
                "UPDATE jobs SET status = ?, applied_at = COALESCE(?, applied_at) WHERE job_id = ?",
                (patch.status, applied_at, job_id),
            )

        if patch.is_favorite is not None:
            if patch.is_favorite and cur_status == "hidden":
                cur_status = "new"
                conn.execute("UPDATE jobs SET status = 'new' WHERE job_id = ?", (job_id,))
            conn.execute("UPDATE jobs SET is_favorite = ? WHERE job_id = ?", (1 if patch.is_favorite else 0, job_id))

        if patch.user_feedback is not None:
            fb = patch.user_feedback
        elif cur_status == "hidden":
            fb = "disliked"
        elif cur_fav == 1 or cur_status in ("saved", "applied"):
            fb = "liked"
        else:
            fb = ""

        conn.execute("UPDATE jobs SET user_feedback = ?, feedback_at = ? WHERE job_id = ?", (fb, now_iso if fb else "", job_id))
        if fb != "disliked" and patch.feedback_reason is None:
            conn.execute("UPDATE jobs SET feedback_reason = '' WHERE job_id = ?", (job_id,))
        if patch.feedback_reason is not None:
            conn.execute("UPDATE jobs SET feedback_reason = ? WHERE job_id = ?", (patch.feedback_reason.strip()[:120], job_id))
        if patch.notes is not None:
            conn.execute("UPDATE jobs SET notes = ? WHERE job_id = ?", (patch.notes, job_id))
        if patch.application_deadline is not None:
            conn.execute("UPDATE jobs SET application_deadline = ? WHERE job_id = ?", (normalize_deadline(patch.application_deadline), job_id))

        updated = dict(
            conn.execute(
                "SELECT job_id, status, is_favorite, user_feedback, feedback_reason, applied_at, notes, application_deadline FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        )
    return {"ok": True, "job": updated}


@app.post("/api/trigger-scan")
async def trigger_scan() -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(N8N_SCAN_WEBHOOK_URL, json={"source": "ui_manual_button"})
            return {
                "ok": resp.status_code < 400,
                "status_code": resp.status_code,
                "message": "Scan workflow triggered in n8n! New matches will appear in ~45–90 seconds.",
            }
    except Exception as e:
        return {"ok": False, "message": f"Could not reach n8n webhook ({N8N_SCAN_WEBHOOK_URL}): {e}"}


def build_weekly_digest(days: int = 8, min_score: int = 65) -> Dict[str, Any]:
    prof = load_profile()
    board_title = prof.get("board_title", "SciScout")
    with get_db() as conn:
        all_rows = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE status != 'auto_hidden'").fetchall()]
    scored_all, _ = apply_preference_scoring(all_rows)
    cutoff = datetime.now(timezone.utc).timestamp() - (days * 86400)
    visible = [r for r in scored_all if r.get("status") != "hidden" and r.get("score_pct", 0) >= min_score]
    recent = []
    for r in visible:
        try:
            if datetime.fromisoformat(r["scraped_at"]).timestamp() >= cutoff:
                recent.append(r)
        except Exception:
            recent.append(r)
    rows = sorted(recent or visible, key=lambda x: (x.get("score_pct", 0), x.get("published_at") or ""), reverse=True)[:20]

    top_score = rows[0]["score_pct"] if rows else 0
    subject = (
        f"🎯 {board_title} — {len(rows)} Curated Matches (Top Fit: {top_score}%)"
        if rows
        else f"🎯 {board_title} — Weekly Scan Complete"
    )

    cards_html: List[str] = []
    text_lines = [f"{board_title} — Weekly Digest ({len(rows)} matches)", f"Open Board: {PUBLIC_BOARD_URL}", ""]

    for r in rows:
        dl_raw = (r.get("application_deadline") or "").strip()
        dl_badge = ""
        if dl_raw and dl_raw != "rolling" and re.match(r"^\d{4}-\d{2}-\d{2}$", dl_raw):
            try:
                days_left = (datetime.strptime(dl_raw, "%Y-%m-%d").date() - datetime.now(timezone.utc).date()).days
                if days_left < 0:
                    continue
                dl_bg = "#ffe4e6" if days_left <= 5 else ("#fef3c7" if days_left <= 14 else "#f0fdf4")
                dl_fg = "#be123c" if days_left <= 5 else ("#92400e" if days_left <= 14 else "#166534")
                dl_lbl = f"⏰ Due {dl_raw} ({days_left}d left)" if days_left <= 14 else f"📅 Apply by {dl_raw}"
                dl_badge = f'<span style="display:inline-block;background:{dl_bg};color:{dl_fg};font-weight:600;font-size:12px;padding:3px 9px;border-radius:999px;margin-left:4px;">{html.escape(dl_lbl)}</span>'
            except Exception:
                pass
        elif dl_raw == "rolling":
            dl_badge = '<span style="display:inline-block;background:#f1f5f9;color:#475569;font-size:12px;padding:3px 9px;border-radius:999px;margin-left:4px;">♾️ Open until filled</span>'

        score = r["score_pct"]
        badge_bg = "#059669" if score >= 80 else ("#0d9488" if score >= 70 else "#d97706")
        title_esc = html.escape(r["title"])
        inst_esc = html.escape(r["institution"])
        loc_esc = html.escape(r["location"] or "Germany")
        mode_esc = html.escape(r["work_mode"] or "On-site")
        lang_esc = html.escape(r["german_requirement"] or "English OK")
        track_esc = html.escape(r["track"] or "")
        sum_esc = html.escape(r["summary_en"] or "")
        apply_url = html.escape(r["direct_apply_url"] or PUBLIC_BOARD_URL)
        apply_type = html.escape(r["direct_apply_type"] or "Direct Apply")
        cta_label = (
            f"Email {html.escape(r['apply_email'])}"
            if r.get("apply_email") and r["direct_apply_url"].startswith("mailto:")
            else f"Apply Directly at {inst_esc} ↗"
        )

        cards_html.append(
            f"""
            <div style="border:1px solid #e2e8f0;border-radius:12px;padding:18px;margin-bottom:14px;background:#ffffff;">
              <div>
                <span style="display:inline-block;background:{badge_bg};color:#fff;font-weight:700;font-size:12px;padding:3px 9px;border-radius:999px;margin-bottom:6px;">{score}% Match</span>
                <span style="display:inline-block;background:#f1f5f9;color:#334155;font-size:12px;padding:3px 9px;border-radius:999px;margin-left:4px;">{track_esc}</span>
                <span style="display:inline-block;background:#ecfeff;color:#0f766e;font-size:12px;padding:3px 9px;border-radius:999px;margin-left:4px;">{lang_esc}</span>
                {dl_badge}
                <h3 style="margin:6px 0 3px 0;font-size:17px;color:#0f172a;">{title_esc}</h3>
                <div style="font-size:14px;color:#475569;font-weight:600;">{inst_esc} · <span style="font-weight:400;">{loc_esc} ({mode_esc})</span></div>
              </div>
              <p style="font-size:14px;line-height:1.5;color:#334155;margin:10px 0 14px 0;">{sum_esc}</p>
              <div>
                <a href="{apply_url}" style="display:inline-block;background:#0f766e;color:#ffffff;text-decoration:none;font-weight:600;font-size:13px;padding:9px 15px;border-radius:8px;">{cta_label}</a>
                <span style="font-size:11px;color:#64748b;margin-left:8px;">({apply_type})</span>
              </div>
            </div>
            """
        )
        text_lines.append(
            f"[{score}%] {r['title']} — {r['institution']} ({r['location']} | {r['work_mode']} | {r['german_requirement']})\n"
            f"  Apply ({r['direct_apply_type']}): {r['direct_apply_url']}\n"
        )

    full_html = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#0f172a;">
  <div style="max-width:680px;margin:0 auto;">
    <div style="background:linear-gradient(135deg,#0f172a,#134e4a);color:#ffffff;padding:24px;border-radius:14px;margin-bottom:20px;">
      <div style="font-size:12px;text-transform:uppercase;letter-spacing:0.08em;color:#5eead4;font-weight:700;">Weekly Curated Digest</div>
      <h1 style="margin:6px 0 8px 0;font-size:24px;">{html.escape(board_title)}</h1>
      <p style="margin:0 0 16px 0;font-size:14px;color:#cbd5e1;">AI-scored matches with direct employer links, deadline alerts, and adaptive preference ranking.</p>
      <a href="{html.escape(PUBLIC_BOARD_URL)}" style="display:inline-block;background:#14b8a6;color:#042f2e;text-decoration:none;font-weight:700;font-size:13px;padding:10px 16px;border-radius:8px;">Open {html.escape(board_title)} ↗</a>
    </div>
    {''.join(cards_html) if cards_html else '<p style="color:#475569;">No new roles above the threshold this week.</p>'}
    <div style="text-align:center;font-size:12px;color:#94a3b8;margin-top:20px;">
      Self-Hosted {html.escape(board_title)} · Powered by n8n &amp; OpenRouter
    </div>
  </div>
</body>
</html>"""

    return {"subject": subject, "count": len(rows), "html": full_html, "text": "\n".join(text_lines)}


@app.get("/api/weekly-digest")
def get_weekly_digest(
    days: int = Query(8, ge=1, le=90),
    min_score: int = Query(65, ge=0, le=100),
    preview: bool = False,
):
    digest = build_weekly_digest(days=days, min_score=min_score)
    if preview:
        return HTMLResponse(content=digest["html"])
    return JSONResponse(content=digest)


app.mount("/static", StaticFiles(directory="/app/static"), name="static")


@app.get("/favicon.svg")
@app.get("/favicon.ico")
def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@app.api_route("/", methods=["GET", "HEAD"])
def index() -> FileResponse:
    return FileResponse("/app/static/index.html")

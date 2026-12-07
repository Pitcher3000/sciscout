# SciScout

A **self-hosted, general-purpose AI job discovery, active-learning scoring, provenance-checked CV & cover-letter tailoring, and application pipeline copilot** powered by FastAPI, SQLite, n8n, and OpenRouter.

Works for **any industry or academic track** (Engineering, Data & AI, Biotech/Life Sciences, Product & Project Management, Operations, Academia/Research) — completely tweakable from your browser via `profile.json` and your canonical `master_cv.json`.

---

## Key Features

### 1. Multi-Source Job Discovery & Universal URL Importer
* **Free Public Job Sources Out of the Box:** Scrapes Bundesagentur für Arbeit (`jobsuche.api.bund.dev`), Arbeitnow, Jobicy, Himalayas, and AI Dev Jobs — plus optional JSearch (LinkedIn/Google Jobs) support.
* **Direct Employer Application Links:** Strips aggregator middlemen and resolves verified **Direct ATS Portals** (*Workday, Greenhouse, Personio, Lever, SmartRecruiters*), official career pages, or HR emails.
* **`🔗 + Add Job URL` (Any Portal):** Paste any job offer URL to automatically scrape (`schema.org/JobPosting` JSON-LD + HTML fallback + manual paste fallback), score it against your CV, add it to your board, and extract **self-learning discovery queries** for future weekly scrapes.

### 2. Closed-Loop Active Learning & Scoring Optimizer
* **`🎯 Scoring Optimizer` (`Tune`):** Override any job's AI match `%` with your own suggested percentage (`0–100%`) and a short reason.
  * **Instant live re-ranking** across the board (`$0.00`).
  * Injected as **few-shot calibration anchors** into future weekly AI scoring prompts.
  * Strong upward calibrations (`≥ 85%` or `+12%`) automatically expand future scraper search queries and pre-filter keywords.
* **`🧠 Taste Model`:** Shortlisting (`★`) boosts similar roles and Removing (`✕`) with reasons suppresses unwanted patterns both locally and in future AI scans.

### 3. 4-Stage CV & Cover Letter Tailoring with Provenance Check
* **Stage 1 — JD Triage:** Scores fit (`1–10`), extracts hard requirements & honest gaps, detects application language, and auto-classifies **`🏢 Industry CV`** vs. **`🎓 Academic CV`** (overridable in UI).
* **Stage 2 — Tailored Draft (`[SRC-ID]` Citations):** Rewrites headline, summary, experience bullets, prioritized skills, and a complete 3–4 paragraph **Cover Letter** grounded strictly in your canonical `master_cv.json`.
  * **Industry CVs:** Strictly business/corporate (1–2 pages A4, zero academic bloat).
  * **Academic CVs:** Full scholarly structure (Publications, PhD/MSc Thesis, Grants/Awards, Teaching/Mentoring, Referees).
* **Stage 3 — Invalid-Claim Provenance Check & Transferable Skills:** Flags only genuine fabrications (never blocks applying), offers 1-click **Auto-Fix**, and highlights **Verified Transferable Skills** (`candidate_skill → target_jd_need`) with `[SRC-ID]` citations.
* **Stage 4 — ATS Form Mapping & Screening Q&As:** Pre-fills standard ATS fields from `master_cv.json` and flags unknown questions (salary, visa, notice period) for manual confirmation.
* **12 Sorted ATS-Safe Templates + Formatting & Auto-Pagination Layer (Optional Reactive Resume v5 Integration):**
  * **7 Industry & Business** (`rhyhorn`, `onyx`, `kakuna`, `meowth`, `porygon`, `scizor`, `persian`) and **5 Academic & Research** (`bronzor`, `lapras`, `smeargle`, `onyx`, `persian`) single-column ATS-safe presets.
  * Automatically clamps headlines, removes visual clutter, paginates cleanly for A4, and pushes both CV and a design-linked **Cover Letter** into self-hosted **Reactive Resume v5** (`$0.00` template switching).

### 4. Application Pipeline, Interview Prep & Rejection Learning
* **Conversion Funnel (`📊 Funnel`) & Optional Scrum Board (`🗂️ Scrum Board`):** Track every role across `Shortlisted → Applied → HR Screen → Interview Invited → Final Round → Offer` (+ collapsible `Rejected / Ghosted` archive) with drag-and-drop and live conversion rates.
* **Grounded AI Interview Prep Kit (`🎤 Interview Prep`):** Auto-unlocks when invited to an interview — generates role-specific Q&As, STAR stories from your Master CV, honest gap scripts, and smart questions to ask.
* **Deduped Rejection Root-Cause Screener:** Runs automatically alongside Monday's weekly scan (`$0.00` short-circuit when no new rejections exist), extracts reusable tailoring lessons, and feeds them back into future Stage 2 CV drafts.
* **Auto-Drafted Post-Rejection Feedback Email (`✉️`):** Automatically drafts a concise, polite feedback request email (English or German) in ~2s (`~$0.0002`) whenever a role moves to `Rejected`, with 1-click Copy and `mailto:`.
* **Dual Desktop & Mobile Responsive UI:** Clean widescreen PC layout + mobile bottom-sheet modals and scroll-snap Kanban board, with a 1-click `🖥️ PC / 📱 Mobile` switcher.

---

## Quick Start (60 Seconds)

```bash
chmod +x setup.sh
./setup.sh
```

1. Open `http://localhost:8080` → click **`⚙️ Profile & Search Config`** to set your search queries, target domains, languages, and optional digest email.
2. Click **`📄 Master CV`** to paste or edit your canonical `master_cv.json` (pre-seeded from `config/master_cv.example.json`).
3. Import the 6 workflows from **`n8n/`** into your n8n instance, attach your **OpenRouter API Key** credential, publish/activate them, and hit **`↻ Scan Fresh Jobs`**.

See **[INSTALL.md](./INSTALL.md)** for full setup instructions (including optional Reactive Resume v5 & SMTP configuration) and **[TECHNICAL_DOCUMENTATION.md](./TECHNICAL_DOCUMENTATION.md)** for architecture and API details.

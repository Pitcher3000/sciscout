# Technical Documentation & System Specifications — SciScout

## 1. System & Hardware Specifications

### Minimum & Recommended Server Specs
| Resource | Board Only (`sciscout` container) | Bundled Stack (`sciscout` + `n8n`) |
| :--- | :--- | :--- |
| **CPU** | 1 vCPU (`x86_64` / `amd64` or `arm64` / Raspberry Pi 4+) | 1–2 vCPUs |
| **RAM** | **~55 MB** idle / **~90 MB** during link resolution | **~350–500 MB** total (`n8n` uses ~280–400 MB) |
| **Disk Space** | **~220 MB** Docker image + **< 25 MB/year** SQLite data | **~1.1 GB** Docker images + **~100 MB** volumes |
| **OS** | Linux (Debian/Ubuntu/Alpine/Unraid/Proxmox LXC), macOS, Windows WSL2 | Same |
| **Network** | Outbound HTTPS (`443`) to public job APIs & `openrouter.ai`; optional outbound SMTP (`465`/`587`) | Same |

### External Service & API Requirements
* **Job Board APIs (Zero Cost, Zero Signup):**
  1. `rest.arbeitsagentur.de` (`jobsuche.api.bund.dev`) — Public header `X-API-Key: jobboerse-jobsuche` (`/pc/v6/jobs` search + `/pc/v4/jobdetails/{base64(refnr)}`)
  2. `arbeitnow.com/api/job-board-api` — Keyless public REST JSON
  3. `jobicy.com/api/v2/remote-jobs` — Keyless public REST JSON
  4. `himalayas.app/jobs/api` — Keyless public REST JSON
  5. `aidevboard.com/api/v1/jobs` — Keyless public REST JSON
* **LLM Scoring Provider:**
  * **OpenRouter (`openrouter.ai/api/v1/chat/completions`)** — Any model supporting JSON mode (`response_format: { "type": "json_object" }`).
  * **Recommended Models:** `google/gemini-3.8-flash`, `openai/gpt-5-mini`, or `openai/gpt-4.1-mini`.
  * **Token & Cost Profile:** Initial 30-day seed (~45–65 unseen full-text jobs in batches of 5) uses ~120k input / ~12k output tokens (**~\$0.12–\$0.18** once). Subsequent weekly delta runs (only newly posted unseen IDs) cost **~\$0.01–\$0.04/week**.
* **Optional Outbound Email (SMTP):**
  * Standard authenticated SMTP (`465` SSL/TLS or `587` STARTTLS) via any transactional or personal mail provider (Purelymail, Fastmail, Gmail App Password, Brevo, Resend), or self-hosted open-source relays (**Stalwart Mail Server**, **Mox**, **Postal**) on a static-IP host with matching reverse DNS (`PTR`) + SPF/DKIM/DMARC.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph Sources["5 Free Public Job APIs"]
        BA["Arbeitsagentur (v6 + v4)"]
        AN["Arbeitnow"]
        JC["Jobicy"]
        HM["Himalayas"]
        AI["AI Dev Jobs"]
    end

    subgraph Orchestrator["n8n Workflow (Weekly Cron + Webhook)"]
        SC["1. Fetch Profile, Known IDs & Taste Model"]
        DD["2. Scrape, Geo-Filter & Deduplicate"]
        OR["3. Batch Score & Extract Deadlines (OpenRouter)"]
        EM["4. Optional Weekly HTML Email Digest (SMTP)"]
    end

    subgraph App["SciScout Container (FastAPI + SQLite WAL)"]
        LR["Direct Employer Link Resolver"]
        DB[("SQLite WAL (jobs.db + profile.json)")]
        PL["Closed-Loop Preference Engine"]
        UI["Single-Page Web UI (:8080)"]
    end

    Sources --> DD
    DB <--> SC
    SC --> DD --> OR --> LR
    LR --> DB
    DB <--> PL <--> UI
    LR --> EM
```

---

## 3. Core Subsystems

### 3.1 Deduplication & Incremental Delta Scraping
* Before calling OpenRouter, `n8n` requests `GET /api/known-ids` to obtain every previously evaluated `job_id` (`ba:<refnr>`, `an:<slug>`, `jc:<id>`, `hm:<slug>`, `ai:<id>`), including low-scoring `auto_hidden` items and user-removed `hidden` items.
* Each job posting is scored by the LLM **only once** across the lifetime of the database, preventing duplicate token spend.

### 3.2 Direct Employer Application Link Resolver (`resolve_direct_apply`)
Aggregator boards frequently trap applicants in redirect loops. On ingestion (`POST /api/resolve-and-ingest`), the backend runs a 3-stage async resolution pipeline (`httpx`, concurrency cap `8`):
1. **Middleman Blocklist & ATS Recognition:** Strips 30+ aggregator/social domains (`arbeitsagentur.de`, `stepstone.de`, `indeed.com`, `arbeitnow.com`, `jobicy.com`, `himalayas.app`, `jobvector.de`, `linkedin.com`, etc.) while recognizing 30+ authentic employer ATS hosts (`myworkdayjobs.com`, `greenhouse.io`, `personio.de`, `lever.co`, `ashbyhq.com`, `smartrecruiters.com`, `softgarden.io`, `recruitee.com`, etc.).
2. **Description & Domain Probing:** Extracts embedded career URLs and HR emails from full descriptions (including cleaning malformed prefixes like `https://mailto:...`). If no direct career link is embedded, probes `official_institution_domain` across standard career paths (`https://jobs.<domain>`, `https://careers.<domain>`, `/careers`, `/karriere`, `/en/careers`, `/jobs`).
3. **Search Discovery Fallback:** Queries DuckDuckGo HTML (`"<Institution>" careers OR karriere OR jobs`) and picks the top verified non-middleman URL, badging every card transparently (`Direct ATS Portal`, `Official Careers Page`, `Direct HR Email`).

### 3.3 Accurate Deadline Extraction
* Both the head (`2,600` chars) and tail (`2,200` chars — where German `Bewerbungsfrist` / `Closing date` sections appear) of each listing are passed to the LLM with explicit instructions to distinguish **application submission deadlines** from *contract start dates (`Eintritt`)* and *fixed-term end dates (`befristet bis`)*.
* A server-side regex fallback parser (`fallback_extract_deadline`) provides secondary extraction and normalizes dates to `YYYY-MM-DD` or `rolling`.

### 3.4 Closed-Loop Preference Learning (`apply_preference_scoring`)
* **Clean Signal Separation:** Low-scoring roles (`< min_visible_score`) are stored as `status = 'auto_hidden'` so `user_feedback = 'disliked'` reflects **only** intentional human clicks on `✕ Remove` (alongside optional reason tags), while `★ Shortlist` and `✓ Applied` record `user_feedback = 'liked'`.
* **Two-Stage Adaptation:**
  1. **Real-Time Re-Ranking:** Extracts role archetypes (*PhD student, Lab assistant, Postdoc, Project Manager, Senior/Principal, Computational/Data, Commercial*) + domain topics + track + work mode + employer. Computes bounded net weights (`pref_delta ∈ [-18%, +12%]`) dynamically over immutable `base_score_pct`, so un-favoriting or undoing a removal recalculates instantaneously without cumulative score drift.
  2. **Future Scan Prompt Injection:** `GET /api/preference-profile` compiles a structured `LEARNED PREFERENCE TRAINING DATA` block (recent `LIKED` and `REMOVED` exemplars + extracted positive/negative traits) that `n8n` appends to the OpenRouter system prompt on every subsequent scan.

---

## 4. REST API Reference

| Method & Path | Description |
| :--- | :--- |
| `GET /api/health` | Container health, visible job count, and latest scan metadata. |
| `GET /api/profile` | Returns current candidate CV/search configuration (`data/profile.json`). |
| `PUT /api/profile` | Updates candidate profile, search queries, recipient email, and model settings. |
| `GET /api/known-ids` | Returns all known `job_id` strings for pre-LLM deduplication in `n8n`. |
| `GET /api/preference-profile` | Returns learned positive/negative signals and the `llm_prompt_addon` string for `n8n`. |
| `POST /api/resolve-and-ingest` | Resolves direct employer links, stores scored jobs in SQLite, and returns weekly digest HTML/text. |
| `GET /api/jobs` | Returns all non-`auto_hidden` jobs with live preference-adjusted scores (`score_pct`, `pref_delta`). |
| `PATCH /api/jobs/{job_id}/status` | Updates `status` (`new`, `applied`, `hidden`), `is_favorite`, `feedback_reason`, or `notes`. |
| `POST /api/trigger-scan` | Fires `N8N_SCAN_WEBHOOK_URL` to start an asynchronous background scan. |
| `GET /api/weekly-digest` | Returns weekly digest JSON (or rendered HTML email preview when `?preview=true`). |

---

## 5. Production Reverse Proxy & Security Recommendations

**SciScout** is designed as a single-user/household self-hosted tool without built-in multi-tenant login:
* **LAN-Only Usage:** Safe out-of-the-box on a trusted home network or Tailscale/WireGuard tailnet (`http://<tailscale-ip>:8080`).
* **Public Internet Exposure:** Always place behind an authenticating reverse proxy (e.g., **Caddy / Nginx Proxy Manager + TinyAuth / Authelia / Authentik / Pocket ID**, or **Cloudflare Zero Trust Access**) over HTTPS (`TLS 1.2+`), and keep port `5678` (`n8n`) restricted to LAN or authenticated admin access.

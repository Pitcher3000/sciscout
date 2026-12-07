# SciScout Installation & Configuration Guide

## Prerequisites
- **Docker** & **Docker Compose**
- An **OpenRouter API Key** (for AI scoring, CV tailoring, interview prep, URL parsing, and rejection learning)
- **n8n** (either your existing instance, or use the bundled `--profile with-n8n` Compose profile)
- *(Optional)* **Reactive Resume v5** + PostgreSQL if you want 1-click CV & Cover Letter push with 12 ATS-safe templates

---

## 1. Quick Setup

```bash
git clone https://github.com/Pitcher3000/sciscout.git
cd sciscout
chmod +x setup.sh
./setup.sh
```

This creates:
- `.env` (from `.env.example`)
- `data/profile.json` (from `config/profile.example.json`)
- `data/master_cv.json` (from `config/master_cv.example.json`)

---

## 2. Import the 6 n8n Workflows

In your n8n UI (`http://localhost:5678`), import all 6 JSON files from `n8n/`:

| File | Webhook Path | Purpose |
| :--- | :--- | :--- |
| `01-sciscout-weekly-scraper.json` | `/webhook/sciscout-scan` | Weekly Monday 08:00 scraper + on-demand scan + weekly deduped rejection check |
| `02-sciscout-tailor-audit.json` | `/webhook/sciscout-tailor-audit` | 4-Stage Tailor + Provenance Check + Transferable Skills + Academic/Industry CV |
| `03-sciscout-interview-prep.json` | `/webhook/sciscout-interview-prep` | Grounded AI Interview Prep Kit (STAR stories, Q&As, gap scripts) |
| `04-sciscout-rejection-screen.json` | `/webhook/sciscout-rejection-screen` | Deduped rejection root-cause screener (`$0.00` when none pending) |
| `05-sciscout-feedback-email.json` | `/webhook/sciscout-feedback-email` | Small-LLM post-rejection feedback request email drafter (EN/DE) |
| `06-sciscout-url-importer.json` | `/webhook/sciscout-url-importer` | Universal job URL scraper, scorer & self-learning query extractor |

For each workflow:
1. Open the OpenRouter HTTP Request node(s) and select your **OpenRouter API** credential (`YOUR_OPENROUTER_CREDENTIAL_ID` placeholder).
2. *(Optional)* In `01-sciscout-weekly-scraper.json`, attach an SMTP credential if you want weekly HTML digest emails.
3. Click **Publish / Activate**.

---

## 3. Configure Your Profile & Canonical Master CV

Everything is tweakable directly in the web UI (`http://localhost:8080`):
1. **`⚙️ Profile & Search Config`** (`data/profile.json`): Set your board title, candidate name, search queries, target domains/roles, language preferences, and weekly email recipient.
2. **`📄 Master CV`** (`data/master_cv.json`): Replace the fictional `Alex Morgan` template with your real career history, keeping deterministic IDs (`[BASICS]`, `[ACH-01]`, `[EXP-01]`, `[EDU-01]`, `[SKILL-01]`, `[PUB-01]`, `[LANG-01]`) so the Provenance Check can verify every claim.

---

## 4. Optional: Connect Self-Hosted Reactive Resume v5

To enable 1-click pushing of tailored CVs and design-linked Cover Letters across all 12 sorted ATS-safe templates:

1. Attach `sciscout` to your Reactive Resume Docker network (or expose Postgres on the host network).
2. Set in `.env`:
   ```env
   REACTIVE_RESUME_DB_URL=postgresql://postgres:yourpass@reactive-resume-db:5432/postgres
   REACTIVE_RESUME_PUBLIC_URL=https://cv.yourdomain.com
   REACTIVE_RESUME_USERNAME=your_username
   ```
3. Restart SciScout:
   ```bash
   docker compose up -d --build
   ```

If left blank, SciScout still runs completely standalone — you can view, copy, and Print/Save PDF directly from the Tailor modal.

# Installation & Setup Guide — SciScout

Follow these steps to get **SciScout** running on any Linux server, Raspberry Pi / mini-PC homelab, macOS, or Windows (WSL2) machine in under **5 minutes**.

---

## 1. Prerequisites Checklist

1. **Docker & Docker Compose v2** installed (`docker --version` and `docker compose version`).
2. **OpenRouter API Key** ([https://openrouter.ai/keys](https://openrouter.ai/keys)):
   * Create a key with a small spending cap (e.g. **\$3–\$5**).
   * Using the default `google/gemini-3.8-flash` (or `openai/gpt-4.1-mini` / `openai/gpt-5-mini`), weekly scans cost roughly **\$0.02–\$0.05/week** (~1–2 years on a \$3 budget).
3. *(Optional)* **SMTP Credentials** if you want automated Monday morning HTML email digests (e.g., Gmail App Password, Purelymail, Fastmail, Brevo, Resend, or a self-hosted SMTP server). *If you skip email, the web board still works 100%.*

---

## 2. Start the Containers

Open a terminal inside the `sciscout/` folder and run the interactive installer:

```bash
chmod +x setup.sh
./setup.sh
```

### What `setup.sh` asks you:
* **Already running `n8n`?**
  * Type **`y`** and enter your n8n URL (default `http://host.docker.internal:5678`) — only the lightweight `sciscout` container (`:8080`) will start.
  * Type **`N`** if you don't have `n8n` yet — Docker Compose will start **both** `sciscout` (`:8080`) and a dedicated `sciscout-n8n` container (`:5678`).

*(Manual alternative without the wizard: `cp .env.example .env && mkdir -p data && cp config/profile.example.json data/profile.json && docker compose --profile with-n8n up -d --build`)*

---

## 3. Configure Your Candidate Profile (In Browser)

1. Open **`http://localhost:8080`** (or `http://<your-server-ip>:8080`).
2. Click **`⚙️ Profile & Search Config`** in the top-right header.
3. Fill in:
   * **Board Title** (e.g., `Alex's Job Radar` or `SciScout`)
   * **Weekly Digest Recipient Email** (where Monday reports should go; leave `you@example.com` if not using email)
   * **CV & Qualifications Summary** (paste a 5–10 sentence summary of your degree, skills, tech stack, and achievements)
   * **Language Proficiency** (e.g., `English (C1), German (B1)`)
   * **Target Industries & Target Role Titles**
   * **Jobsuche Search Queries** (comma-separated terms searched weekly, e.g., `Bioinformatics, Data Scientist Biotech, Medtech, R&D Project Manager`)
4. Click **Save Configuration**.

---

## 4. Import & Activate the `n8n` Workflow

1. Open your **n8n Editor** (`http://localhost:5678` if using the bundled `n8n`).
2. Create a new workflow → click the **`⋮` menu (top right) → Import from File...** → select:
   ```
   n8n/sciscout-workflow.json
   ```
3. **Attach your OpenRouter Key:**
   * Double-click the **`OpenRouter — Score Against Candidate Profile`** node.
   * Under **Credential for OpenRouter**, click **Create New Credential** → paste your `sk-or-v1-...` API key → **Save**.
4. *(Optional)* **Attach SMTP for Weekly Emails:**
   * Double-click **`Send Weekly Email Digest (Optional SMTP)`**.
   * Create/select an **SMTP** credential (`Host`, `Port`, `User`, `Password`, `SSL/TLS`) and set `From Email` to match your sender address.
   * *Don't want email?* Either leave `Recipient Email` as `you@example.com` in Profile Config or right-click the Email node → **Deactivate** (if n8n asks for an SMTP credential when publishing without email, deactivate that single node).
5. Click **Publish / Activate** in the top-right corner of n8n!

---

## 5. Run Your First Scan

1. Go back to **`http://localhost:8080`** and click **`↻ Scan Fresh Jobs`**.
2. Wait ~45–60 seconds while n8n scrapes all 5 APIs, scores unseen roles via OpenRouter, resolves direct employer apply links, and extracts deadlines.
3. Refresh (or wait for the automatic 45s reload):
   * Click **`★ Shortlist`** on roles you love — similar roles immediately receive an affinity boost!
   * Click **`✕`** on roles you don't want (optionally tagging *Too junior*, *Too wet-lab*, *Commercial*, or *Wrong domain*) — similar roles immediately drop in rank and future AI scans learn to avoid them.

---

## 6. Updating, Backups & Uninstalling

* **Where is all my data stored?** Everything lives inside `./data/` (`./data/jobs.db` SQLite database and `./data/profile.json`). Back up `./data/` to preserve all jobs, shortlists, applied history, and learned taste weights.
* **Logs & Healthcheck:**
  ```bash
  curl http://localhost:8080/api/health
  docker compose logs -f sciscout
  ```
* **Stop / Uninstall:**
  ```bash
  docker compose --profile with-n8n down
  ```

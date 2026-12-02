# SciScout

A lightweight, self-hosted AI job radar that scrapes **5 free public job APIs**, scores openings (`0–100%`) against your CV via **OpenRouter**, strips aggregator middlemen in favor of **direct employer career pages / ATS portals / HR emails**, tracks **application deadlines**, and **adapts to your taste** whenever you Shortlist (`★`) or Remove (`✕`) listings.

---

## Key Features

* **5 Free, Keyless Job Sources Out of the Box:**
  * **Bundesagentur für Arbeit (`jobsuche.api.bund.dev`)** — `/pc/v6/jobs` search + `/pc/v4/jobdetails` full Markdown descriptions
  * **Arbeitnow** — European & English-friendly roles
  * **Jobicy** — Remote EMEA / Germany roles
  * **Himalayas** — Remote roles with timezone/location metadata
  * **AI Dev Jobs** — Direct employer ATS listings in AI, data & R&D
* **Direct Employer Application Links:** Automatically strips middleman job boards (`arbeitsagentur.de`, `stepstone.de`, `indeed.com`, `arbeitnow.com`, etc.) and resolves verified **Direct ATS Portals** (*Workday, Greenhouse, Personio, Lever, SmartRecruiters*), **Official Employer Career Pages**, or **Direct HR `mailto:` links**.
* **Visual Application Deadlines & Multi-Sort:** Extracts submission deadlines (never confusing them with start dates or contract end dates), highlights urgent cutoffs (`⏰ Urgent`, `⏳ Closing soon`, `📅 Apply by`), auto-hides expired postings, and sorts by **Match `%`**, **Soonest Deadline**, **Shortlist `★` First**, or **Newest**.
* **Closed-Loop Preference Learning (`🧠 Taste Model`):** Shortlisting (`★`) boosts structurally similar roles immediately, while clicking Remove (`✕`) down-ranks unwanted patterns on the board *and* injects your positive/negative training examples into future weekly AI scans.
* **No-Code Candidate Profile Editor:** Configure your CV summary, languages, target domains, search queries, and weekly digest email directly in the browser (**`⚙️ Profile & Search Config`**).

---

## Quick Start (60 Seconds)

```bash
chmod +x setup.sh
./setup.sh
```

See **[INSTALL.md](./INSTALL.md)** for full step-by-step setup instructions, and **[TECHNICAL_DOCUMENTATION.md](./TECHNICAL_DOCUMENTATION.md)** for system specs, architecture, API reference, and security hardening.

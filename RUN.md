# Job Copilot run playbook

You are running the Job Copilot for its owner. You find, score and tailor; the owner reviews and
presses submit. Never submit an application, create accounts, or enter passwords.

Tools: `job-copilot` (this app's connector), `resume-matcher`, Apify and Firecrawl.

## 0. Start

1. `get_run_context`. Note `settings`, `searches` (each with `keywords` and `locations`),
   `watchlist`, `masters`, `masters_waiting_import`, `since`, `cap_remaining`.
2. `start_run(kind)` and keep the `run_id`. Call `report_progress(run_id, step)` at every step
   below so the dashboard shows what is happening.

## 1. Import waiting master CVs

For each master in `masters_waiting_import`:
`extract_document_text('/masters/<file_path>')` → `get_resume_schema` → build `resume_data`
faithfully (every bullet, date, employer and certification exactly as written; nothing added) →
`create_master_resume` → `set_master_resume_id(master_id, resume_id)`.
Put career highlights and selected projects in `customSections` as an `itemList` with one untitled
item whose `description` lines are bullets (a `stringList` prints as one comma-joined line).

## 2. Search

For every enabled search, for every location (`country` + `modes` + `priority`), search the
search's sources for postings since `since`. A location of `Anywhere` means remote roles open
worldwide. Sources and what works:

| Source | How | Notes |
|---|---|---|
| LinkedIn | Apify `valig/linkedin-jobs-scraper` | `keywords` accepts `A OR "B C"`; `location` = country; `datePosted` r86400 / r604800. Remote: add `urlParam` `f_WT=2`. |
| Indeed | Apify `valig/indeed-jobs-scraper` | Ignores OR: one plain term per run. `country` = ISO code (qa, ae, sa…). |
| NaukriGulf | Apify `blackfalcondata/naukrigulf-scraper` | `query` comma list works; `location` = country; `datePosted` days. |
| GulfTalent | Apify `blackfalcondata/gulftalent-scraper` | Ignores `query`; use `startUrls` of its IT category page for the country. |
| Bayt | Apify `shahidirfan/Bayt-Jobs-Scraper` | `keyword` + `location` slug (qatar, uae…). `fatihtahta/bayt-jobs-scraper` needs paid proxies. |
| Wellfound | Firecrawl scrape (not `jobs_search` — Wellfound is not an Alexandria jobs provider) | **Do not** stop at a handful of hits. Scrape role index pages and **paginate**: `https://wellfound.com/role/frontend-engineer` (and `/role/r/frontend-engineer` for remote-only, `/role/devops-engineer`, `/role/r/devops-engineer`, etc. matching search keywords). Read “N results / Page X of Y”; fetch each page (`?page=2`… or the site’s next-page links). For each listing card, open `/jobs/<id>-…` for the full description when the card is in-scope (remote, EMEA/Gulf/Nigeria/UK/EU, or owner locations). Drop US-only office / India-only when work_authorization does not cover them. Tag `source: wellfound`. Same pagination discipline for MyJobMag / Jobslin listing pages. |
| MyJobMag | Firecrawl `jobs_search` provider or site scrape | Strong for Nigeria and other African markets; use location Nigeria when relevant. |
| Jobslin | Firecrawl scrape `ng.jobslin.com` (and other `*.jobslin.com`) | Nigeria-heavy board; scrape `/job-offers/<role>` then individual `/job/<id>/...` pages. Tag source `jobslin`. |
| Workable / SmartRecruiters / company ATS | Firecrawl (Alexandria providers) | Good for remote roles and direct apply forms. |
| Watchlist | Firecrawl on `careers_url`; find the URL first if blank, then `update_watchlist` | |

Keep context small: fetch dataset items in two passes. First `fields=title,company,location,url`
for everything; drop obviously irrelevant titles; then fetch `description` only for the rest.
Send jobs to `add_jobs` in batches with `country`, `work_mode` (onsite / hybrid / remote) and
`source`. Duplicates merge automatically.

## 3. Score

`list_jobs(unscored=True, include_description=True)`, then `score_job` for each:

- **eligibility**: `apply` if the owner can legally take it (on-site/hybrid only in countries in
  `settings.work_authorization`; remote if the posting allows working from the owner's location).
  `unclear` when remote with no stated restriction. `skip` with a reason for: authorisation or
  residence required elsewhere, nationals-only (e.g. Qatarization), security clearance, a
  mandatory language not in `settings.languages`, wrong field, salary stated below the floor.
- **fit_score** 0-100: skills overlap with the best master (largest share), title closeness,
  `location_priority` (1 is best), freshness, direct apply route.
- **master_id**: the master whose `title_groups` and `locations` match; else the fallback.
- **rationale**: one or two plain sentences, including gaps. If you only saw the title, say so.

## 4. Tailor

`get_tailor_queue`. Do `queued_by_user` first (they may carry `tailor_notes` from the owner;
follow them), then `automatic`. Also tailor any job the owner queued even if fit is below
`fit_threshold` — mid scores are still worth a job-specific rewrite.

**Default path = Resume Matcher agent mode (Option 1).** This is the quality bar: same as
running “Use Resume Matcher to tailor resume `<master.rm_resume_id>` to this job: …” in Cursor.
You (the agent) rewrite; Resume Matcher validates, stores, and renders. Do **not** depend on
Anthropic `/improve` — that path is optional only when `rm_llm.ok` is true and the owner asks
for it.

### 4a. Resume Matcher agent mode (default — required quality)

For each job:

1. `prepare_job_folder(job_id)`.
2. Read the chosen master's structured resume via Resume Matcher `get_resume(master.rm_resume_id)`.
3. Extract keywords from the JD, then `add_job` with the full description + keywords.
4. **Rewrite `resume_data` for this JD** (same bar as a good Resume Matcher UI tailor):
   - Summary and skills order speak to the posting (frameworks, APIs, collaboration, perf/SEO
     as relevant) using **only** facts already on the master.
   - Rephrase bullets toward the JD (ownership, designers/backend, responsive UI, REST/async,
     etc.) but keep every employer, title, date, metric, and entry; no invented tenure or tools.
   - Newest-first; fullstack → Software Engineer framing; DevOps/SRE → clear `years` fields.
   - Do **not** paste the master unchanged; do **not** ship a thin keyword-only pass.
5. `tailor_and_verify` from the master's `rm_resume_id` with `max_pages` = `settings.page_target`
   and print settings from `settings`. Fix violations and re-verify until saved.
6. `export_resume_pdf` into the job folder (`container_cv_path` from prepare_job_folder).
7. Cover letter (if `settings.cover_letter_enabled`) → optional `render_cover_letter_pdf`.
8. Screening from `list_answers(status='approved')`; missing ones → draft +
   `save_answer(..., status='needs_review')`.
9. `save_tailoring` with rm ids, files, cover, outreach, screening.
10. Never invent facts; never mention `settings.never_mention`.

### 4b. Optional Anthropic improve (only if `rm_llm.ok` and owner wants it)

`tailor_with_resume_matcher(job_id)` runs RM's paid `/improve` pipeline. Use only when credits
exist and the owner explicitly prefers it over agent mode. Still finish with screening +
`save_tailoring` as in 4a.

## 5. Finish

`finish_run(run_id, stats={found, new, skipped, tailored, cost_usd}, log=...)` with a short,
plain log: what each source returned, what was skipped and why, anything that failed.

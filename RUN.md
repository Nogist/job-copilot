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
follow them), then `automatic`. For each job:

1. `prepare_job_folder(job_id)`.
2. Resume Matcher: `add_job` with the description and extracted keywords →
   `tailor_and_verify` from the master's `rm_resume_id`, `max_pages` = `settings.page_target`,
   print settings from `settings` (template `cv_template`, `fontSize` `cv_font_size`,
   `pageSize` `page_size`). Rules enforced by Resume Matcher: keep every source bullet, employer,
   date and entry; reorder and rephrase only; custom section items keep their order. If it returns
   `repaired_resume_data`, check it and resubmit that. Never add skills, tools or metrics.
3. `export_resume_pdf` to `container_cv_path`.
4. If `settings.cover_letter_enabled`: write a letter within `cover_letter_words`, tone
   `cover_letter_tone`, using `settings.standard_sentences` (`local_roles` for jobs where the owner
   is authorised, `remote_roles` otherwise). Say "available immediately" only if the answer bank
   says so. `set_cover_letter`, then `render_cover_letter_pdf`.
5. Never mention anything in `settings.never_mention`.
6. Screening answers from `list_answers(status='approved')`; for anything missing, draft from the
   CV and `save_answer(..., status='needs_review')` and flag it `needs_review` on the job.
7. If `settings.outreach_enabled`: a hiring-manager message within `outreach_words`.
8. `save_tailoring`.

## 5. Finish

`finish_run(run_id, stats={found, new, skipped, tailored, cost_usd}, log=...)` with a short,
plain log: what each source returned, what was skipped and why, anything that failed.

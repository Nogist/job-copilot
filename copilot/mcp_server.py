"""Claude's connector to the Job Copilot database.

Claude is the engine: it searches (Apify, Firecrawl), scores, tailors (Resume Matcher) and
prefills. This server only stores and serves the copilot's state, so every step is visible
in the dashboard at http://localhost:3200.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from . import db
from . import rm_improve

INSTRUCTIONS = """Job Copilot stores the job search; you do the thinking. The full run playbook is
RUN.md in the job-copilot repository (get_run_context returns it as 'playbook'). Summary:
1. get_run_context: settings (incl. tailoring rules), enabled searches with their locations, the
   watchlist, masters (import any waiting_import first), the 'since' cut-off and the daily cap left.
   Call start_run, keep the run_id, and call report_progress at each step.
2. Search every enabled source for postings since the cut-off (Apify actors for LinkedIn, Bayt,
   GulfTalent, NaukriGulf; Firecrawl for Indeed, Workable, SmartRecruiters, company ATS boards,
   Wellfound, MyJobMag, Jobslin, and watchlist career pages). Send results in batches to add_jobs;
   duplicates merge automatically.
3. list_jobs(unscored=True), read each posting, then score_job: eligibility (apply / unclear /
   skip with a reason), fit 0-100, the master CV to use, and a one-line rationale.
4. get_tailor_queue, then for each job use Resume Matcher **agent mode** (default): prepare_job_folder,
   get_resume(master.rm_resume_id), add_job with JD+keywords, rewrite resume_data for the JD
   (summary, bullet emphasis, skills order — same quality as a good RM UI tailor; keep all facts),
   tailor_and_verify, export_resume_pdf, cover + screening, save_tailoring. Do not paste the master
   unchanged. tailor_with_resume_matcher (Anthropic /improve) only if rm_llm.ok and the owner asks.
5. finish_run with counts and a short log.
Rules: never invent facts or tenure (“X years”); experience newest-first; DevOps/SRE clear date
fields; full-stack postings use Software Engineer framing not Frontend-only; facts of record
(employers, role titles at employers, certifications, contact) never change; screening must
appear on Review before approve. Never submit an application: the user presses submit."""

mcp = FastMCP("job-copilot", instructions=INSTRUCTIONS)


def _con():
    con = db.connect()
    db.init(con)
    return con


# ------------------------------------------------------------------ context

@mcp.tool()
def get_run_context() -> dict:
    """Everything needed to start a run: settings, enabled searches, watchlist, masters,
    the cut-off date for new postings, and how many tailoring slots are left today."""
    con = _con()
    s = db.get_settings(con)
    last_ok = con.execute(
        "SELECT started_at FROM runs WHERE status='done' ORDER BY id DESC LIMIT 1").fetchone()
    lookback = s.get("run_lookback_days")
    try:
        lookback = int(lookback) if lookback not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        lookback = None
    if lookback and lookback > 0:
        since = datetime.now(timezone.utc) - timedelta(days=lookback)
        lookback_mode = f"last_{lookback}_days"
    elif last_ok:
        since = (datetime.fromisoformat(last_ok[0]) - timedelta(hours=2))
        lookback_mode = "since_last_run"
    else:
        since = datetime.now(timezone.utc) - timedelta(days=int(s["first_run_lookback_days"]))
        lookback_mode = "first_run"
    done_today = db.tailored_today(con)
    rm_llm = rm_improve.llm_status(s)
    return {
        "settings": s,
        "rm_llm": rm_llm,
        "since": since.replace(microsecond=0).isoformat(),
        "lookback_mode": lookback_mode,
        "first_run": last_ok is None,
        "tailored_today": done_today,
        "cap_remaining": max(0, int(s["daily_cap"]) - done_today),
        "queued_by_user": con.execute("SELECT COUNT(*) FROM jobs WHERE status='queued'").fetchone()[0],
        "searches": db.rows(con.execute("SELECT * FROM searches WHERE enabled=1 ORDER BY priority, id")),
        "watchlist": db.rows(con.execute("SELECT * FROM watchlist WHERE enabled=1 ORDER BY id")),
        "masters": db.rows(con.execute("SELECT * FROM masters WHERE status!='archived' ORDER BY id")),
        "masters_waiting_import": db.rows(con.execute("SELECT * FROM masters WHERE status='waiting_import'")),
        "playbook": (db.APP_DIR / "RUN.md").read_text(encoding="utf-8") if (db.APP_DIR / "RUN.md").exists() else "",
        "paths": {
            "applications_host": str(db.APPLICATIONS),
            "applications_in_resume_matcher": db.CONTAINER_WORK,
            "masters_in_resume_matcher": db.CONTAINER_MASTERS,
        },
        "job_counts": {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status")},
    }


@mcp.tool()
def start_run(kind: str = "manual") -> dict:
    """Open a run record. kind: 'scheduled' or 'manual'."""
    con = _con()
    cur = con.execute("INSERT INTO runs(kind, started_at) VALUES (?, ?)", (kind, db.now()))
    con.commit()
    return {"run_id": cur.lastrowid}


@mcp.tool()
def report_progress(run_id: int, step: str) -> dict:
    """Show what the run is doing in the dashboard's status bar, e.g. 'Searching LinkedIn (Qatar)',
    'Scoring 12 jobs', 'Tailoring 3 of 8: Acme Corp SIEM Engineer'."""
    con = _con()
    con.execute("UPDATE runs SET step=? WHERE id=?", (step[:200], run_id))
    con.commit()
    return {"ok": True}


@mcp.tool()
def finish_run(run_id: int, stats: dict, log: str = "", status: str = "done") -> dict:
    """Close a run. stats keys shown in the dashboard: found, new, skipped, tailored
    (add any others you like, e.g. cost_usd, sources). status: 'done' or 'failed'."""
    con = _con()
    con.execute("UPDATE runs SET finished_at=?, status=?, stats=?, log=?, step='' WHERE id=?",
                (db.now(), status, json.dumps(stats), log, run_id))
    con.commit()
    return db.row(con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())


# ------------------------------------------------------------------- jobs

@mcp.tool()
def add_jobs(jobs: list[dict[str, Any]], run_id: int | None = None) -> dict:
    """Store postings found by a search. Each job: title, company (required); location, country,
    scope ('qatar' | 'gulf_remote' | 'remote'), work_mode ('onsite' | 'hybrid' | 'remote'),
    employment_type, url (listing), apply_url (direct application page if known), source
    ('linkedin', 'bayt', 'gulftalent', 'naukrigulf', 'indeed', 'workable', 'smartrecruiters',
    'company', 'watchlist', ...), posted_at (ISO date), description (full text), salary_text,
    salary_qar_month (number, only if stated). Same company+title+country merges into one job."""
    con = _con()
    results = [db.add_job(con, j, run_id) for j in jobs]
    return {
        "created": sum(r["result"] == "created" for r in results),
        "merged": sum(r["result"] == "merged" for r in results),
        "rejected": sum(r["result"] == "rejected" for r in results),
        "results": results,
    }


@mcp.tool()
def list_jobs(status: str | None = None, eligibility: str | None = None, scope: str | None = None,
              unscored: bool = False, min_score: int | None = None, limit: int = 50,
              include_description: bool = False) -> list[dict]:
    """List jobs. status may be comma separated (new,queued,tailored,ready,applied,contacted,
    interviewing,offer,rejected,skipped). unscored=True returns jobs not yet scored."""
    con = _con()
    where, args = [], []
    if status:
        sts = status.split(",")
        where.append(f"status IN ({','.join('?' * len(sts))})")
        args += sts
    if eligibility:
        where.append("eligibility=?")
        args.append(eligibility)
    if scope:
        where.append("scope=?")
        args.append(scope)
    if unscored:
        where.append("fit_score IS NULL")
    if min_score is not None:
        where.append("fit_score>=?")
        args.append(min_score)
    cols = ("id, title, company, location, country, scope, work_mode, source, sources, posted_at, found_at,"
            " salary_text, salary_qar_month, eligibility, skip_reason, fit_score, master_id, status,"
            " apply_url, url, folder, follow_up_date")
    if include_description:
        cols += ", description"
    sql = f"SELECT {cols} FROM jobs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(fit_score, -1) DESC, found_at DESC LIMIT ?"
    return db.rows(con.execute(sql, (*args, limit)))


@mcp.tool()
def get_job(job_id: int) -> dict:
    """One job with its full description, documents, screening answers and history."""
    j = db.get_job(_con(), job_id)
    if not j:
        raise ValueError(f"No job {job_id}")
    return j


@mcp.tool()
def score_job(job_id: int, eligibility: str, fit_score: int, master_id: int, rationale: str,
              skip_reason: str = "", score_breakdown: dict | None = None) -> dict:
    """Record the assessment of a job.
    eligibility: 'apply' (you can legally take it), 'unclear' (remote, no restriction stated),
    'skip' (needs authorisation/residence elsewhere, nationals only, clearance, mandatory
    non-English language, wrong field, or Gulf salary stated below the floor).
    fit_score 0-100: skills overlap with the chosen master (largest share), title closeness,
    location (Qatar highest, then Gulf remote, then remote), freshness, direct apply route.
    master_id: which of the four master CVs fits best. skip jobs get status 'skipped'."""
    if eligibility not in db.ELIGIBILITY:
        raise ValueError(f"eligibility must be one of {db.ELIGIBILITY}")
    con = _con()
    fields = {"eligibility": eligibility, "fit_score": max(0, min(100, int(fit_score))),
              "master_id": master_id, "rationale": rationale, "skip_reason": skip_reason,
              "score_breakdown": score_breakdown or {}}
    j = db.get_job(con, job_id)
    if not j:
        raise ValueError(f"No job {job_id}")
    if j.get("location_priority") is None:
        fields["location_priority"] = db.location_priority(con, j["country"], j["work_mode"])
    if eligibility == "skip" and j["status"] == "new" and not j["override"]:
        fields["status"] = "skipped"
    return db.update_job(con, job_id, fields, event=f"scored {fields['fit_score']} ({eligibility})")


@mcp.tool()
def get_tailor_queue() -> dict:
    """Jobs to tailor now: everything you queued by hand first (not counted against the cap),
    including re-tailor requests with the user's notes, then eligible jobs at or above the fit
    threshold, highest location priority first, up to today's remaining cap."""
    con = _con()
    s = db.get_settings(con)
    remaining = max(0, int(s["daily_cap"]) - db.tailored_today(con))
    queued = db.rows(con.execute(
        "SELECT id, title, company, scope, fit_score, master_id, tailor_notes, rm_resume_id AS previous_rm_resume_id"
        " FROM jobs WHERE status='queued' ORDER BY id"))
    auto = db.rows(con.execute(
        """SELECT id, title, company, scope, fit_score, master_id, tailor_notes FROM jobs
           WHERE status='new' AND eligibility='apply' AND fit_score>=?
           ORDER BY COALESCE(location_priority, 9), fit_score DESC, COALESCE(posted_at, found_at) DESC
           LIMIT ?""", (int(s["fit_threshold"]), remaining)))
    return {"cap_remaining": remaining, "queued_by_user": queued, "automatic": auto}


@mcp.tool()
def tailor_with_resume_matcher(job_id: int, prompt_id: str = "heavy") -> dict:
    """Tailor one Job Copilot job through Resume Matcher's Anthropic improve pipeline
    (keyword extract → diffs → refine → writing loop). Requires rm_llm.ok from get_run_context.
    Creates the job folder, uploads the JD, runs /resumes/improve, applies owner post-rules
    (DevOps date-less, Software Engineer framing), writes the CV PDF, and returns fields for
    save_tailoring. You still build screening answers and call save_tailoring afterward."""
    con = _con()
    s = db.get_settings(con)
    status = rm_improve.llm_status(s)
    if not status.get("ok"):
        raise RuntimeError(
            status.get("error")
            or "Resume Matcher LLM not configured. Set LLM_PROVIDER=anthropic and LLM_API_KEY in .env"
        )
    j = db.get_job(con, job_id)
    if not j:
        raise ValueError(f"No job {job_id}")
    master = None
    if j.get("master_id"):
        master = db.row(con.execute("SELECT * FROM masters WHERE id=?", (j["master_id"],)).fetchone())
    if not master or not master.get("rm_resume_id"):
        raise ValueError("Job has no master with rm_resume_id — score_job / assign a master first")
    desc = (j.get("description") or "").strip()
    if len(desc) < 40:
        raise ValueError("Job description is too short to tailor — refresh the posting text first")

    info = prepare_job_folder(job_id)
    rm_improve.ensure_features(s)
    rm_job_id = rm_improve.upload_job(s, desc, resume_id=master["rm_resume_id"])
    improved = rm_improve.improve_resume(
        s,
        resume_id=master["rm_resume_id"],
        job_id=rm_job_id,
        prompt_id=prompt_id or "heavy",
        max_pages=int(s.get("page_target") or 2),
        template=s.get("cv_template") or "swiss-single",
        font_size=int(s.get("cv_font_size") or 2),
        page_size=s.get("page_size") or "A4",
    )
    data = improved.get("data") or improved
    tailored_id = data.get("resume_id")
    if not tailored_id:
        raise RuntimeError(f"RM improve returned no resume_id: {str(improved)[:400]}")

    post = rm_improve.apply_post_rules(
        s,
        tailored_id=tailored_id,
        job_title=j.get("title") or "",
        master_track=master.get("track") or "",
        master_label=master.get("label") or "",
    )

    cover = (data.get("cover_letter") or "").strip()
    outreach = (data.get("outreach_message") or "").strip()
    if not cover and s.get("cover_letter_enabled"):
        try:
            cover = (rm_improve.generate_cover_letter(s, tailored_id) or "").strip()
        except Exception as e:
            cover = ""
            post = {**post, "cover_error": str(e)[:200]}
    if cover:
        try:
            rm_improve.set_cover_letter(s, tailored_id, cover)
        except Exception:
            pass

    pdf = rm_improve.download_pdf(
        s,
        tailored_id,
        template=s.get("cv_template") or "swiss-single",
        font_size=int(s.get("cv_font_size") or 2),
        page_size=s.get("page_size") or "A4",
    )
    cv_path = db.APPLICATIONS / info["folder"] / info["cv_file"]
    cv_path.write_bytes(pdf)

    preview = data.get("resume_preview") or {}
    if hasattr(preview, "model_dump"):
        preview = preview.model_dump()
    summary = ""
    title = ""
    if isinstance(preview, dict):
        summary = (preview.get("summary") or "")[:300]
        title = ((preview.get("personalInfo") or {}).get("title") or "")

    return {
        "job_id": job_id,
        "rm_job_id": rm_job_id,
        "rm_resume_id": tailored_id,
        "cv_file": info["cv_file"],
        "cover_file": info["cover_file"],
        "folder": info["folder"],
        "cover_letter": cover,
        "outreach": outreach,
        "ats_score": data.get("ats_score"),
        "warnings": data.get("warnings") or [],
        "post_rules": post,
        "summary_preview": summary,
        "title_preview": title or post.get("title") or "",
        "rm_llm": status,
        "bytes": len(pdf),
    }


@mcp.tool()
def prepare_job_folder(job_id: int) -> dict:
    """Create the job's folder under the data folder's applications/ and return the file names and the
    matching paths inside Resume Matcher (use container_cv_path for export_resume_pdf)."""
    con = _con()
    j = db.get_job(con, job_id)
    if not j:
        raise ValueError(f"No job {job_id}")
    folder = j["folder"] or db.job_folder_name(j)
    (db.APPLICATIONS / folder).mkdir(parents=True, exist_ok=True)
    clean = lambda s: "".join(ch for ch in s if ch not in '/\\:*?"<>|').strip()[:60]
    name = db.file_prefix(con)
    cv = f"{name} - CV - {clean(j['company'])} - {clean(j['title'])}.pdf"
    cover = f"{name} - Cover Letter - {clean(j['company'])} - {clean(j['title'])}.pdf"
    if not j["folder"]:
        db.update_job(con, job_id, {"folder": folder})
    return {
        "folder": folder,
        "host_dir": str(db.APPLICATIONS / folder),
        "cv_file": cv,
        "cover_file": cover,
        "container_cv_path": f"{db.CONTAINER_WORK}/{folder}/{cv}",
        "container_cover_path": f"{db.CONTAINER_WORK}/{folder}/{cover}",
    }


@mcp.tool()
def render_cover_letter_pdf(job_id: int, rm_resume_id: str, page_size: str = "A4") -> dict:
    """Render the cover letter stored on a tailored resume (set_cover_letter in Resume Matcher)
    to PDF in the job's folder. Call prepare_job_folder first."""
    con = _con()
    j = db.get_job(con, job_id)
    if not j or not j["folder"]:
        raise ValueError("Call prepare_job_folder first")
    info = prepare_job_folder(job_id)
    base = db.get_settings(con)["resume_matcher_url"]
    r = httpx.get(f"{base}/api/v1/resumes/{rm_resume_id}/cover-letter/pdf",
                  params={"pageSize": page_size}, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Resume Matcher returned {r.status_code}: {r.text[:300]}")
    path = db.APPLICATIONS / info["folder"] / info["cover_file"]
    path.write_bytes(r.content)
    return {"path": str(path), "bytes": len(r.content)}


@mcp.tool()
def save_tailoring(job_id: int, rm_job_id: str, rm_resume_id: str, cv_file: str,
                   cover_letter: str, cover_file: str = "",
                   screening: list[dict[str, Any]] | None = None, outreach: str = "",
                   notes: str = "") -> dict:
    """Record a finished tailoring and move the job to 'tailored' for the user's review.
    cv_file / cover_file: file names inside the job folder (from prepare_job_folder).
    screening: [{question, answer, answer_id?, needs_review: bool}] for questions this
    application is known to ask. Also writes answers.md and cover-letter.md into the folder."""
    con = _con()
    j = db.get_job(con, job_id)
    if not j or not j["folder"]:
        raise ValueError("Call prepare_job_folder first")
    folder = db.APPLICATIONS / j["folder"]
    if not (folder / cv_file).exists():
        raise ValueError(f"CV file not found: {folder / cv_file}")
    screening = screening or []
    (folder / "cover-letter.md").write_text(cover_letter.strip() + "\n", encoding="utf-8")
    lines = [f"# {j['title']} · {j['company']}", "", f"Apply: {j['apply_url'] or j['url']}", ""]
    for s in screening:
        flag = "  (check this)" if s.get("needs_review") else ""
        lines += [f"**{s.get('question', '')}**{flag}", "", s.get("answer", ""), ""]
    if outreach:
        lines += ["## Message to the hiring manager", "", outreach, ""]
    (folder / "answers.md").write_text("\n".join(lines), encoding="utf-8")
    fields = {"rm_job_id": rm_job_id, "rm_resume_id": rm_resume_id, "cv_file": cv_file,
              "cover_file": cover_file, "cover_letter": cover_letter, "screening": screening,
              "outreach": outreach, "tailored_at": db.now(), "status": "tailored"}
    if notes:
        fields["notes"] = (j["notes"] + "\n" + notes).strip()
    return db.update_job(con, job_id, fields, event="tailored")


@mcp.tool()
def update_job(job_id: int, fields: dict[str, Any], event: str = "") -> dict:
    """Change a job: status, notes, follow_up_date (YYYY-MM-DD), apply_url, prefill_status
    ('prefilled', 'needs account', 'captcha', 'failed: ...'), outreach, screening, eligibility,
    description, etc. Use event to log what happened, e.g. 'prefilled in Chrome'."""
    return db.update_job(_con(), job_id, fields, event=event or None)


# ----------------------------------------------------------------- answers

@mcp.tool()
def list_answers(category: str | None = None, status: str | None = None,
                 search: str | None = None) -> list[dict]:
    """The answer bank. status: 'approved' or 'needs_review'. Only approved answers may be
    entered into a form without flagging them to the user."""
    con = _con()
    where, args = [], []
    if category:
        where.append("category=?")
        args.append(category)
    if status:
        where.append("status=?")
        args.append(status)
    if search:
        where.append("(question LIKE ? OR answer LIKE ?)")
        args += [f"%{search}%"] * 2
    sql = "SELECT id, category, question, answer, source, status, notes FROM answers"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return db.rows(con.execute(sql + " ORDER BY category, id", args))


@mcp.tool()
def save_answer(question: str, answer: str, category: str = "Other", source: str = "drafted",
                status: str = "needs_review", notes: str = "", answer_id: int | None = None) -> dict:
    """Add or update an answer. Answers you draft stay 'needs_review' until the user approves
    them in the dashboard. source: cv | jobcopilot | drafted | you."""
    con = _con()
    if answer_id:
        con.execute("UPDATE answers SET question=?, answer=?, category=?, source=?, status=?, notes=?,"
                    " updated_at=? WHERE id=?",
                    (question, answer, category, source, status, notes, db.now(), answer_id))
    else:
        dup = con.execute("SELECT id FROM answers WHERE lower(question)=lower(?)", (question,)).fetchone()
        if dup:
            return {"exists": True, "id": dup[0], "note": "Same question already in the bank; pass answer_id to update it."}
        cur = con.execute("INSERT INTO answers(category, question, answer, source, status, notes, updated_at)"
                          " VALUES (?,?,?,?,?,?,?)",
                          (category, question, answer, source, status, notes, db.now()))
        answer_id = cur.lastrowid
    con.commit()
    return db.row(con.execute("SELECT * FROM answers WHERE id=?", (answer_id,)).fetchone())


# --------------------------------------------------------- masters/watchlist

@mcp.tool()
def set_master_resume_id(master_id: int, rm_resume_id: str) -> dict:
    """Link a master CV to its structured master in Resume Matcher and mark it ready. Import a
    waiting master with extract_document_text('/masters/<file_path>') then create_master_resume.
    If it replaces an older master, the older one is archived."""
    con = _con()
    con.execute("UPDATE masters SET rm_resume_id=?, status='ready' WHERE id=?", (rm_resume_id, master_id))
    old = con.execute("SELECT replaces_id FROM masters WHERE id=?", (master_id,)).fetchone()
    if old and old[0]:
        was_fallback = con.execute("SELECT is_fallback FROM masters WHERE id=?", (old[0],)).fetchone()[0]
        con.execute("UPDATE masters SET status='archived', is_fallback=0 WHERE id=?", (old[0],))
        if was_fallback:
            con.execute("UPDATE masters SET is_fallback=1 WHERE id=?", (master_id,))
    con.commit()
    return db.row(con.execute("SELECT * FROM masters WHERE id=?", (master_id,)).fetchone())


@mcp.tool()
def update_watchlist(watch_id: int, careers_url: str | None = None, ats: str | None = None,
                     notes: str | None = None, mark_checked: bool = False) -> dict:
    """Record a watchlist employer's careers page and ATS (greenhouse, lever, workday, ...)."""
    con = _con()
    vals = {k: v for k, v in {"careers_url": careers_url, "ats": ats, "notes": notes}.items() if v is not None}
    if mark_checked:
        vals["last_checked"] = db.now()
    if vals:
        con.execute(f"UPDATE watchlist SET {', '.join(f'{k}=?' for k in vals)} WHERE id=?",
                    (*vals.values(), watch_id))
        con.commit()
    return db.row(con.execute("SELECT * FROM watchlist WHERE id=?", (watch_id,)).fetchone())


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

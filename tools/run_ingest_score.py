"""Ingest found jobs into Job Copilot and score them for run_id=1."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

DOCKER = r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"
LOG = Path(r"C:/Users/HP/Documents/Job-Copilot-Data/copilot-data/logs")


def jc(tool: str, args: dict | None = None):
    payload = json.dumps(args or {})
    r = subprocess.run(
        [DOCKER, "exec", "-i", "job-copilot", "python", "-m", "copilot.call", tool, payload],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"{tool} failed: {r.stderr or r.stdout}")
    return json.loads(r.stdout)


def work_mode(text: str, location: str = "") -> str:
    t = f"{text} {location}".lower()
    if "hybrid" in t:
        return "hybrid"
    if any(x in t for x in ("remote", "telecommute", "work from home", "wfh")):
        return "remote"
    return "onsite"


def country_from(location: str, default: str = "") -> str:
    loc = (location or "").lower()
    mapping = [
        ("qatar", "Qatar"), ("doha", "Qatar"),
        ("nigeria", "Nigeria"), ("lagos", "Nigeria"),
        ("germany", "Germany"), ("france", "France"),
        ("united states", "United States"), ("usa", "United States"), ("u.s.", "United States"),
        ("remote", "Anywhere"), ("telecommute", "Anywhere"),
        ("egypt", "Egypt"), ("cairo", "Egypt"),
        ("india", "India"), ("cyprus", "Cyprus"),
        ("colombia", "Colombia"), ("mexico", "Mexico"),
        ("amsterdam", "Netherlands"), ("canada", "Canada"),
    ]
    for needle, country in mapping:
        if needle in loc:
            return country
    return default or "Unknown"


FIRECRAWL_JOBS = [
    {
        "title": "Frontend Engineer (React / Next.js)",
        "company": "99brightminds",
        "location": "Remote / Cairo",
        "country": "Anywhere",
        "work_mode": "remote",
        "url": "https://jobs.workable.com/view/s4GY73vXLAb2NNgM755pDf/remote-frontend-engineer-(react-%2F-next.js)-in-cairo-at-99brightminds",
        "apply_url": "https://jobs.workable.com/view/s4GY73vXLAb2NNgM755pDf/remote-frontend-engineer-(react-%2F-next.js)-in-cairo-at-99brightminds",
        "source": "workable",
        "description": "Experienced Frontend Engineer for React.js and Next.js apps. 4+ years React, 2+ years Next.js, TypeScript, WCAG, Jest/Playwright. Immediate join. Remote.",
    },
    {
        "title": "Senior Frontend Engineer, Work Management",
        "company": "Quo",
        "location": "Remote - United States & Canada",
        "country": "United States",
        "work_mode": "remote",
        "url": "https://jobs.ashbyhq.com/quo/54413dfb-f107-4376-8bd6-1ff2a8c1bee0",
        "apply_url": "https://jobs.ashbyhq.com/quo/54413dfb-f107-4376-8bd6-1ff2a8c1bee0",
        "source": "indeed",
        "description": "Senior Frontend Engineer remote US & Canada. Component design, state management, testing, observability.",
    },
    {
        "title": "DevOps Engineer – Azure / CI/CD / Cloud",
        "company": "Grupo Axo",
        "location": "Doha",
        "country": "Qatar",
        "work_mode": "onsite",
        "url": "https://qa.indeed.com/viewjob?jk=bd20b975874044be",
        "apply_url": "https://qa.indeed.com/viewjob?jk=bd20b975874044be",
        "source": "indeed",
        "description": "DevOps/SRE for Azure, CI/CD, Docker/K8s, Terraform. 6+ years. Doha onsite.",
    },
    {
        "title": "Senior DevOps Engineer",
        "company": "EMMA Systems",
        "location": "Doha",
        "country": "Qatar",
        "work_mode": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4496334765/",
        "apply_url": "https://www.linkedin.com/jobs/view/4496334765/",
        "source": "linkedin",
        "description": "Senior DevOps for airport ops software. Kubernetes, CI/CD, AWS/Azure, on-prem. On-site Doha; relocate OK.",
    },
    {
        "title": "Cloud DevOps Engineer – Azure and Terraform",
        "company": "Gulf Power Alliance",
        "location": "Doha",
        "country": "Qatar",
        "work_mode": "onsite",
        "url": "https://www.naukrigulf.com/-jid-211126000135",
        "apply_url": "https://www.naukrigulf.com/-jid-211126000135",
        "source": "naukrigulf",
        "description": "Azure + Terraform CI/CD DevOps. 5+ years. Doha project to Dec 2027; offshore possible.",
    },
    {
        "title": "Application Support Development",
        "company": "SFAI Qatar",
        "location": "Doha",
        "country": "Qatar",
        "work_mode": "onsite",
        "url": "https://sfaiqatar.com/careers/application-support-development/",
        "apply_url": "https://sfaiqatar.com/careers/application-support-development/",
        "source": "company",
        "description": "Application support with Power Platform, Power Apps/Automate/BI, SharePoint. 8+ years.",
    },
    {
        "title": "Cloud / DevOps Engineer (Azure)",
        "company": "Bolder Apps",
        "location": "Remote",
        "country": "Anywhere",
        "work_mode": "remote",
        "url": "https://jobs.workable.com/view/d58trKA5TfYkvdswLTmbLx/remote-cloud-%2F-devops-engineer-(azure)-in-colombia-at-bolder-apps",
        "apply_url": "https://jobs.workable.com/view/d58trKA5TfYkvdswLTmbLx/remote-cloud-%2F-devops-engineer-(azure)-in-colombia-at-bolder-apps",
        "source": "workable",
        "description": "Azure DevOps with Terraform, GitHub Actions, Docker. 4+ years. Remote in listed countries.",
    },
    {
        "title": "Senior DevOps Engineer",
        "company": "FP Markets",
        "location": "Remote EMEA / Cyprus hybrid",
        "country": "Anywhere",
        "work_mode": "remote",
        "url": "https://jobs.workable.com/view/46mgwxeRr1nQ3yz6yQemGn/remote-senior-devops-engineer-in-cyprus-at-fp-markets",
        "apply_url": "https://jobs.workable.com/view/46mgwxeRr1nQ3yz6yQemGn/remote-senior-devops-engineer-in-cyprus-at-fp-markets",
        "source": "workable",
        "description": "Senior DevOps remote EMEA. AWS, Terraform, K8s, Bitbucket CI/CD for trading platforms.",
    },
]


def score_one(job: dict, masters: dict) -> dict:
    title = (job.get("title") or "").lower()
    desc = (job.get("description") or "").lower()
    blob = title + " " + desc
    country = job.get("country") or ""
    mode = job.get("work_mode") or ""
    auth = {"Qatar", "Nigeria", "United States", "Germany", "France", "EMEA", "united states"}
    # normalize
    auth_l = {a.lower() for a in auth}

    eligibility = "apply"
    skip_reason = ""
    if mode in ("onsite", "hybrid") and country.lower() not in auth_l and country not in ("Qatar", "Nigeria", "Germany", "France", "United States"):
        # allow Qatar explicitly
        if country not in ("Qatar", "Nigeria", "Germany", "France", "United States"):
            eligibility = "skip"
            skip_reason = f"On-site/hybrid in {country}; not in work authorization"
    if mode == "remote" and country in ("United States",) and "united states" in auth_l:
        eligibility = "apply"
    if mode == "remote" and "must be" in desc and "us citizen" in desc:
        eligibility = "skip"
        skip_reason = "US citizenship required"
    if "arabic and english" in desc and "mandatory" in desc and "fluent" in desc:
        # Axo tier1 requires Arabic - skip for English-only profile
        if "arabic" in desc and "mandatory" in blob:
            eligibility = "skip"
            skip_reason = "Arabic language mandatory"
    if "ophthalmology" in blob or "biomedical" in blob:
        eligibility = "skip"
        skip_reason = "Wrong field (medical devices)"
    if "oracle ebs" in blob and "supply chain" in blob and "10+" in blob:
        eligibility = "skip"
        skip_reason = "Oracle EBS SCM specialist; wrong field vs masters"
    if "internship" in title:
        eligibility = "skip"
        skip_reason = "Internship"

    # pick master
    frontend_score = sum(1 for k in ("frontend", "react", "next.js", "ui ", "typescript", "vue") if k in blob)
    devops_score = sum(1 for k in ("devops", "kubernetes", "terraform", "ci/cd", "sre", "azure devops", "docker") if k in blob)
    support_score = sum(1 for k in ("application support", "api", "payments", "support", "fullstack", "full stack", "full-stack") if k in blob)

    if frontend_score >= devops_score and frontend_score >= support_score and frontend_score > 0:
        master_id = 2
        fit = 55 + min(35, frontend_score * 8)
        track = "frontend"
    elif devops_score >= support_score and devops_score > 0:
        master_id = 3
        fit = 55 + min(35, devops_score * 7)
        track = "devops"
    else:
        master_id = 1
        fit = 50 + min(30, max(support_score, 1) * 6)
        track = "payments-support"

    # location priority boost
    if country == "Qatar":
        fit = min(100, fit + 12)
        loc_pri = 1
    elif mode == "remote":
        fit = min(100, fit + 4)
        loc_pri = 3
    else:
        loc_pri = 5

    # title closeness
    if any(x in title for x in ("frontend", "react", "devops", "full stack", "fullstack", "application support", "cloudops")):
        fit = min(100, fit + 5)

    if eligibility == "unclear":
        pass
    if mode == "remote" and country in ("Anywhere", "Unknown", ""):
        if eligibility == "apply":
            # remote with no geo restriction stated often unclear for visa
            eligibility = "unclear" if "anywhere" in (country or "").lower() or country in ("Anywhere", "Unknown") else eligibility

    # Prefer apply for Qatar onsite we're authorized for
    if country == "Qatar" and mode in ("onsite", "hybrid", "remote") and eligibility != "skip":
        eligibility = "apply"

    # Remote EMEA-friendly roles
    if mode == "remote" and eligibility == "unclear" and "emea" in blob:
        eligibility = "apply"

    if mode == "remote" and eligibility not in ("skip",) and country in ("Anywhere",):
        # remote open worldwide / listed countries - treat as apply if English OK
        eligibility = "apply"

    rationale = f"Best master: {track}. Skills overlap signals={frontend_score}/{devops_score}/{support_score}. {country}/{mode}."
    if skip_reason:
        rationale = skip_reason

    return {
        "eligibility": eligibility,
        "fit_score": int(max(0, min(100, fit))),
        "master_id": master_id,
        "rationale": rationale,
        "skip_reason": skip_reason,
        "location_priority": loc_pri,
    }


def main():
    linkedin = json.loads((LOG / "linkedin_items.json").read_text(encoding="utf-8"))
    jobs = []
    for it in linkedin:
        loc = it.get("location") or ""
        desc = it.get("description") or ""
        wm = work_mode(f"{it.get('workType','')} {desc}", loc)
        # LinkedIn workType often sector not remote flag
        if "remote" in (it.get("workType") or "").lower():
            wm = "remote"
        jobs.append({
            "title": it.get("title") or "",
            "company": it.get("companyName") or "",
            "location": loc,
            "country": country_from(loc, "Qatar"),
            "work_mode": wm,
            "url": it.get("url") or "",
            "apply_url": it.get("applyUrl") or it.get("url") or "",
            "source": "linkedin",
            "description": desc[:8000],
            "salary_text": it.get("salary") or "",
            "posted_at": it.get("postedDate") or "",
        })
    jobs.extend(FIRECRAWL_JOBS)

    # filter obviously irrelevant titles before add
    keep = []
    for j in jobs:
        t = j["title"].lower()
        if any(bad in t for bad in ("ophthalmology", "internship", "expert senior manager")):
            # still add but will skip on score - or drop internship
            if "internship" in t:
                continue
        keep.append(j)

    print(f"Adding {len(keep)} jobs...")
    res = jc("add_jobs", {"jobs": keep, "run_id": 1})
    print(json.dumps(res, indent=2)[:1500])

    jc("report_progress", {"run_id": 1, "step": "Scoring jobs against master CVs"})
    unscored = jc("list_jobs", {"unscored": True, "include_description": True, "limit": 100})
    # list_jobs may return list or dict
    rows = unscored if isinstance(unscored, list) else unscored.get("jobs") or unscored.get("items") or []
    print(f"Scoring {len(rows)} jobs...")
    scored = []
    for j in rows:
        s = score_one(j, {})
        out = jc("score_job", {
            "job_id": j["id"],
            "eligibility": s["eligibility"],
            "fit_score": s["fit_score"],
            "master_id": s["master_id"],
            "rationale": s["rationale"],
            "skip_reason": s["skip_reason"],
            "score_breakdown": {"location_priority": s["location_priority"]},
        })
        # also set location_priority if update_job supports it
        try:
            jc("update_job", {"job_id": j["id"], "fields": {"location_priority": s["location_priority"], "work_mode": j.get("work_mode") or "", "country": j.get("country") or ""}})
        except Exception:
            pass
        scored.append({"id": j["id"], "title": j["title"], "company": j["company"], **s})

    scored.sort(key=lambda x: (-(x["eligibility"] == "apply"), -x["fit_score"]))
    (LOG / "scored_summary.json").write_text(json.dumps(scored, indent=2), encoding="utf-8")
    print("Top apply:")
    for s in scored:
        if s["eligibility"] == "apply":
            print(f"  {s['fit_score']} [{s['master_id']}] {s['title']} @ {s['company']}")
    print("Done scoring", len(scored))


if __name__ == "__main__":
    main()

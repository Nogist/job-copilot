"""Call Resume Matcher's built-in LLM tailor pipeline over HTTP.

Job Copilot orchestrates; Resume Matcher (with LLM_PROVIDER=anthropic) does the rewrite.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

DEVOPS_TRACK_HINTS = re.compile(
    r"\b(devops|sre|cloudops|platform|site.?reliability|azure.?devops)\b", re.I
)
FULLSTACK_HINTS = re.compile(
    r"\b(full.?stack|software engineer|backend|trading|java)\b", re.I
)


def _rm_base(settings: dict) -> str:
    return (settings.get("resume_matcher_url") or "http://resume-matcher:3000").rstrip("/")


def _rm_headers(json_body: bool = False) -> dict[str, str]:
    # Resume Matcher's host guard rejects Host: resume-matcher unless listed.
    h = {"Host": "localhost:3000"}
    if json_body:
        h["Content-Type"] = "application/json"
    return h


def llm_status(settings: dict, timeout: float = 15.0) -> dict[str, Any]:
    """Whether Resume Matcher can run its improve pipeline (not agent mode)."""
    base = _rm_base(settings)
    try:
        r = httpx.get(
            f"{base}/api/v1/config/llm-api-key",
            headers=_rm_headers(),
            timeout=timeout,
        )
        if r.status_code != 200:
            return {"ok": False, "error": f"config {r.status_code}", "provider": None}
        data = r.json()
        provider = (data.get("provider") or "").lower()
        model = data.get("model") or ""
        # Masked key presence varies by schema; treat agent as not usable for /improve.
        if provider in ("", "agent"):
            return {
                "ok": False,
                "provider": provider or "agent",
                "model": model,
                "error": "Resume Matcher is in agent mode — set LLM_PROVIDER=anthropic and LLM_API_KEY in job-copilot/.env",
            }
        return {"ok": True, "provider": provider, "model": model}
    except Exception as e:
        return {"ok": False, "error": str(e), "provider": None}


def ensure_features(settings: dict, timeout: float = 15.0) -> None:
    """Turn on cover letter + outreach generation inside Resume Matcher when possible."""
    base = _rm_base(settings)
    try:
        httpx.put(
            f"{base}/api/v1/config/features",
            headers=_rm_headers(json_body=True),
            json={
                "enable_cover_letter": True,
                "enable_outreach_message": True,
            },
            timeout=timeout,
        )
    except Exception:
        pass


def upload_job(settings: dict, description: str, resume_id: str | None = None,
               timeout: float = 60.0) -> str:
    base = _rm_base(settings)
    body: dict[str, Any] = {"job_descriptions": [description]}
    if resume_id:
        body["resume_id"] = resume_id
    r = httpx.post(
        f"{base}/api/v1/jobs/upload",
        headers=_rm_headers(json_body=True),
        json=body,
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM job upload {r.status_code}: {r.text[:400]}")
    ids = r.json().get("job_id") or []
    if not ids:
        raise RuntimeError("RM job upload returned no job_id")
    return ids[0]


def improve_resume(
    settings: dict,
    *,
    resume_id: str,
    job_id: str,
    prompt_id: str | None = "heavy",
    max_pages: int = 2,
    template: str = "swiss-single",
    font_size: int = 2,
    page_size: str = "A4",
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Run RM's full LLM tailor pipeline and persist a tailored resume."""
    base = _rm_base(settings)
    payload = {
        "resume_id": resume_id,
        "job_id": job_id,
        "prompt_id": prompt_id,
        "max_pages": max_pages,
        "page_fit": {
            "template": template,
            "fontSize": font_size,
            "pageSize": page_size,
        },
    }
    r = httpx.post(
        f"{base}/api/v1/resumes/improve",
        headers=_rm_headers(json_body=True),
        json=payload,
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM improve {r.status_code}: {r.text[:600]}")
    return r.json()


def get_resume(settings: dict, resume_id: str, timeout: float = 30.0) -> dict[str, Any]:
    # RM exposes fetch as GET /api/v1/resumes?resume_id=... (not /resumes/{id}).
    base = _rm_base(settings)
    r = httpx.get(
        f"{base}/api/v1/resumes",
        headers=_rm_headers(),
        params={"resume_id": resume_id},
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM get resume {r.status_code}: {r.text[:300]}")
    return r.json()


def patch_resume(settings: dict, resume_id: str, resume_data: dict, timeout: float = 60.0) -> dict:
    base = _rm_base(settings)
    r = httpx.patch(
        f"{base}/api/v1/resumes/{resume_id}",
        headers=_rm_headers(json_body=True),
        json=resume_data,
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM patch resume {r.status_code}: {r.text[:400]}")
    return r.json()


def set_cover_letter(settings: dict, resume_id: str, text: str, timeout: float = 30.0) -> None:
    base = _rm_base(settings)
    r = httpx.patch(
        f"{base}/api/v1/resumes/{resume_id}/cover-letter",
        headers=_rm_headers(json_body=True),
        json={"content": text},
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM set cover {r.status_code}: {r.text[:300]}")


def generate_cover_letter(settings: dict, resume_id: str, timeout: float = 120.0) -> str:
    base = _rm_base(settings)
    r = httpx.post(
        f"{base}/api/v1/resumes/{resume_id}/generate-cover-letter",
        headers=_rm_headers(json_body=True),
        json={},
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM generate cover {r.status_code}: {r.text[:400]}")
    data = r.json()
    if isinstance(data.get("content"), str):
        return data["content"]
    if isinstance(data.get("data"), dict):
        return data["data"].get("content") or data["data"].get("cover_letter") or ""
    return data.get("cover_letter") or ""


def download_pdf(
    settings: dict,
    resume_id: str,
    *,
    template: str = "swiss-single",
    font_size: int = 2,
    page_size: str = "A4",
    timeout: float = 120.0,
) -> bytes:
    base = _rm_base(settings)
    r = httpx.get(
        f"{base}/api/v1/resumes/{resume_id}/pdf",
        headers=_rm_headers(),
        params={"template": template, "fontSize": font_size, "pageSize": page_size},
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"RM pdf {r.status_code}: {r.text[:300]}")
    return r.content


def clear_years(data: dict) -> dict:
    for key in ("workExperience", "education", "personalProjects"):
        for item in data.get(key) or []:
            if isinstance(item, dict) and "years" in item:
                item["years"] = ""
    return data


def _extract_resume_data(payload: dict) -> dict | None:
    """Normalize GET /resumes/{id} shapes into a ResumeData dict."""
    if not isinstance(payload, dict):
        return None
    for key in ("processed_resume", "processed_data", "resume_data", "data"):
        val = payload.get(key)
        if isinstance(val, dict) and ("personalInfo" in val or "summary" in val or "workExperience" in val):
            return val
        if isinstance(val, dict) and "resume_data" in val:
            inner = val["resume_data"]
            if isinstance(inner, dict):
                return inner
    data = payload.get("data")
    if isinstance(data, dict):
        return _extract_resume_data(data)
    return None


def apply_post_rules(
    settings: dict,
    *,
    tailored_id: str,
    job_title: str,
    master_track: str,
    master_label: str = "",
) -> dict[str, Any]:
    """Owner rules that RM's generic pipeline may not know: DevOps no dates, SE framing."""
    raw = get_resume(settings, tailored_id)
    data = _extract_resume_data(raw)
    if not isinstance(data, dict):
        return {"patched": False, "reason": "no resume data"}

    changed = False
    blob = f"{job_title} {master_track} {master_label}"
    if DEVOPS_TRACK_HINTS.search(blob) or (master_track or "").lower() in {
        "devops", "sre", "cloud", "platform",
    }:
        clear_years(data)
        changed = True

    if FULLSTACK_HINTS.search(job_title or ""):
        pi = data.setdefault("personalInfo", {})
        if (pi.get("title") or "").lower() in {
            "frontend engineer", "frontend developer", "front-end engineer",
        } or "frontend" in (pi.get("title") or "").lower():
            pi["title"] = "Software Engineer"
            changed = True

    if not changed:
        return {"patched": False}

    patch_resume(settings, tailored_id, data)
    return {"patched": True, "title": (data.get("personalInfo") or {}).get("title")}

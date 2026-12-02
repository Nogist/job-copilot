"""Fetch a public job URL and pull a short summary for the dashboard add-by-link UI."""

from __future__ import annotations

import html as html_lib
import re
from urllib.parse import urlparse

import httpx

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

SOURCE_HOST = (
    ("linkedin.com", "linkedin"),
    ("wellfound.com", "wellfound"),
    ("angel.co", "wellfound"),
    ("indeed.com", "indeed"),
    ("myjobmag.com", "myjobmag"),
    ("jobslin.com", "jobslin"),
    ("naukrigulf.com", "naukrigulf"),
    ("bayt.com", "bayt"),
    ("gulftalent.com", "gulftalent"),
    ("workable.com", "workable"),
    ("smartrecruiters.com", "smartrecruiters"),
    ("greenhouse.io", "company"),
    ("lever.co", "company"),
    ("ashbyhq.com", "company"),
)


def _meta(html: str, *names: str) -> str:
    for name in names:
        m = re.search(
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]+content=["\']([^"\']+)["\']',
            html, re.I,
        ) or re.search(
            rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(name)}["\']',
            html, re.I,
        )
        if m:
            return html_lib.unescape(m.group(1)).strip()
    return ""


def _tag_text(html: str, tag: str) -> str:
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", html, re.I | re.S)
    if not m:
        return ""
    text = re.sub(r"<[^>]+>", " ", m.group(1))
    return html_lib.unescape(re.sub(r"\s+", " ", text)).strip()


def source_for_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for needle, src in SOURCE_HOST:
        if needle in host:
            return src
    return "manual"


def guess_company(url: str, title: str, site_name: str) -> str:
    if site_name and site_name.lower() not in {
        "linkedin", "indeed", "wellfound", "myjobmag", "jobslin", "workable",
    }:
        return site_name
    # "Role at Company | LinkedIn"
    m = re.search(r"\bat\s+([^|·\-\n]{2,80})", title, re.I)
    if m:
        return m.group(1).strip(" ·-|")
    host = (urlparse(url).hostname or "").split(".")
    if len(host) >= 2 and host[-2] not in {"com", "co", "org", "net"}:
        return host[-2].replace("-", " ").title()
    return ""


def preview_url(url: str, timeout: float = 20.0) -> dict:
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("Paste a full http(s) job link")
    try:
        r = httpx.get(
            url,
            headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
            follow_redirects=True,
            timeout=timeout,
        )
    except httpx.HTTPError as e:
        raise ValueError(f"Could not open that link ({e.__class__.__name__})") from e
    if r.status_code >= 400:
        raise ValueError(f"That page returned HTTP {r.status_code} — not added")
    raw = r.text or ""
    if len(raw) < 80:
        raise ValueError("That page returned almost no content — not added")

    title = _meta(raw, "og:title", "twitter:title") or _tag_text(raw, "title")
    title = re.sub(r"\s*[|\-·].*(LinkedIn|Indeed|Wellfound|MyJobMag).*$", "", title, flags=re.I).strip()
    desc = _meta(raw, "og:description", "description", "twitter:description")
    site = _meta(raw, "og:site_name")
    company = guess_company(str(r.url), title, site)
    location = ""
    loc_m = re.search(
        r"(Doha|Qatar|Dubai|Abu Dhabi|UAE|Lagos|Nigeria|Remote|Germany|United Kingdom|London)",
        desc or title or "",
        re.I,
    )
    if loc_m:
        location = loc_m.group(1)

    if not title or len(title) < 3:
        raise ValueError("Could not read a job title from that page — not added")

    return {
        "ok": True,
        "url": str(r.url),
        "title": title[:200],
        "company": (company or "Unknown company")[:120],
        "location": location[:120],
        "description": (desc or "")[:4000],
        "source": source_for_url(str(r.url)),
        "summary": f"{title} · {company or 'Unknown'} · {location or 'location unclear'}",
    }

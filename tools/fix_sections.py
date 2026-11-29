"""Render the CV's list sections as bullets instead of one comma-joined line.

Resume Matcher prints 'stringList' custom sections inline, separated by commas. This
converts Career Highlights and Selected Projects to a single untitled 'itemList' entry
whose lines are bullets. Content is unchanged. Usage: python3 fix_sections.py <resume_id>...
"""
import json, sys, urllib.request

BASE = "http://localhost:3100/api/v1/resumes"
LISTS = ("careerHighlights", "projectsCommunity")


def call(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


for rid in sys.argv[1:]:
    data = call("GET", f"{BASE}?resume_id={rid}")["data"]["processed_resume"]
    changed = []
    for key in LISTS:
        sec = (data.get("customSections") or {}).get(key)
        if sec and sec.get("sectionType") == "stringList":
            lines = sec.get("strings") or []
            data["customSections"][key] = {"sectionType": "itemList", "items": [{
                "id": 1, "title": "", "subtitle": None, "location": None, "years": "",
                "description": lines, "descriptionStyles": ["bullet"] * len(lines)}]}
            for m in data["sectionMeta"]:
                if m["key"] == key:
                    m["sectionType"] = "itemList"
            changed.append(key)
    if changed:
        call("PATCH", f"{BASE}/{rid}", data)
    print(rid[:8], "converted:", ", ".join(changed) or "nothing to do")

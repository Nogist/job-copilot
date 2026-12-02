"use strict";

// ------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const main = () => $("#main");

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body);
    init.headers["Content-Type"] = "application/json";
  }
  const r = await fetch("/api" + path, init);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    if (Array.isArray(msg)) msg = msg.map((x) => x.msg || x).join("; ");
    toast(msg, true);
    throw new Error(msg);
  }
  return r.json();
}

function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("err", !!isError);
  t.classList.add("on");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("on", "err"), isError ? 4200 : 2400);
}

const SCOPE_LABEL = { qatar: "Qatar", gulf_remote: "Gulf remote", remote: "Remote" };
const ELIG_LABEL = { apply: "Eligible", unclear: "Eligibility unclear", skip: "Skipped" };
const STATUS_LABEL = {
  new: "Saved", queued: "Queued for tailoring", tailored: "Tailored, to review", ready: "Ready to apply",
  applied: "Applied", contacted: "Contacted", interviewing: "Interviewing", offer: "Offer",
  rejected: "Rejected", skipped: "Skipped",
};

function ago(iso) {
  if (!iso) return "";
  const d = (Date.now() - new Date(iso).getTime()) / 36e5;
  if (isNaN(d)) return esc(iso);
  if (d < 1) return "just now";
  if (d < 24) return `${Math.round(d)}h ago`;
  const days = Math.round(d / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}
const fmtDate = (iso) => iso ? new Date(iso).toLocaleString(undefined,
  { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";

function scoreBadge(s) {
  if (s === null || s === undefined) return `<span class="score" title="Not scored yet">–</span>`;
  const cls = s >= 70 ? "hi" : s >= 50 ? "mid" : "lo";
  return `<span class="score ${cls}">${s}</span>`;
}
const scopeTag = (s) => `<span class="tag ${/remote/i.test(s || "") ? "remote" : "qatar"}">${esc(SCOPE_LABEL[s] || s || "")}</span>`;
const eligTag = (e, reason) => e
  ? `<span class="tag ${esc(e)}" title="${esc(reason || "")}">${esc(ELIG_LABEL[e])}</span>` : "";

let MASTERS = [];
const masterLabel = (id) => (MASTERS.find((m) => m.id === id) || {}).label || "";

// ------------------------------------------------------------ chrome
async function refreshSide() {
  try {
    const s = await api("/summary");
    const b = s.by_status || {};
    $("#c-jobs").textContent = s.total || "";
    $("#c-review").textContent = (b.tailored || 0) || "";
    $("#c-answers").textContent = s.answers_to_review || "";
    $("#c-masters").textContent = s.masters_waiting || "";
    api("/setup").then((st) => { const n = st.steps.filter((x) => !x.done).length; $("#c-start").textContent = n || ""; $("#nav-start").hidden = n === 0; }).catch(() => {});
    const pct = Math.min(100, Math.round((s.tailored_today / Math.max(1, s.daily_cap)) * 100));
    $("#cap").innerHTML = `Tailored today: <b>${s.tailored_today}</b> of ${s.daily_cap}
      <div class="meter"><i style="width:${pct}%"></i></div>`;
    $("#lastrun").innerHTML = s.last_run
      ? `Last run ${ago(s.last_run.started_at)} · ${esc(s.last_run.status)}` : "No runs yet";
    return s;
  } catch { return {}; }
}

// ------------------------------------------------------------ router
const views = { start: viewStart, jobs: viewJobs, review: viewReview, tracker: viewTracker, answers: viewAnswers,
  searches: viewSearches, masters: viewMasters, settings: viewSettings };

async function route() {
  const [name, arg] = (location.hash.slice(1) || "jobs").split("/");
  const view = views[name] || viewJobs;
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.view === (views[name] ? name : "jobs")));
  closeDrawer();
  main().innerHTML = `<div class="loading">Loading…</div>`;
  try { await view(arg); } catch (e) { main().innerHTML = `<div class="empty"><b>Something went wrong</b>${esc(e.message)}</div>`; }
  refreshSide();
}
window.addEventListener("hashchange", route);

// ------------------------------------------------------------ jobs
const jobFilters = { status: "", eligibility: "", scope: "", q: "", sort: "score" };

async function viewJobs() {
  main().innerHTML = `
    <h1>Jobs</h1>
    <p class="sub">Everything the copilot found, best fit first.</p>
    <div class="card pad" id="add-link-box" style="margin-bottom:14px">
      <h2 style="margin:0 0 6px;font-size:15px">Add a job by link</h2>
      <p class="small muted" style="margin:0 0 10px">Paste a posting URL. We show a short summary; you confirm before it is saved.</p>
      <div class="row">
        <input type="url" id="add-url" placeholder="https://…" style="flex:1;min-width:200px" autocomplete="off">
        <button class="primary" id="add-lookup">Look up</button>
      </div>
      <div id="add-preview" hidden style="margin-top:12px;padding-top:12px;border-top:1px solid var(--line)">
        <div class="field"><label>Title</label><input type="text" id="add-title"></div>
        <div class="field"><label>Company</label><input type="text" id="add-company"></div>
        <div class="field"><label>Location</label><input type="text" id="add-location" placeholder="Optional"></div>
        <div class="field"><label>Summary from the page</label>
          <p class="small" id="add-summary" style="margin:0;white-space:pre-wrap;color:var(--muted)"></p></div>
        <div class="row">
          <button class="primary" id="add-save">Add job</button>
          <button type="button" id="add-cancel">Cancel</button>
        </div>
      </div>
    </div>
    <div class="bar">
      <input type="search" id="f-q" placeholder="Search title, company, location" value="${esc(jobFilters.q)}">
      <select id="f-elig"><option value="">Any eligibility</option><option value="apply">Eligible</option>
        <option value="unclear">Eligibility unclear</option><option value="skip">Skipped</option><option value="unscored">Not scored yet</option></select>
      <select id="f-status"><option value="">Any status</option>
        ${Object.entries(STATUS_LABEL).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      <span class="grow"></span>
      <select id="f-sort"><option value="score">Best fit</option><option value="newest">Newest posting</option>
        <option value="found">Recently found</option><option value="company">Company</option></select>
    </div>
    <div class="card" id="jobs-table"></div>`;
  for (const [id, key] of [["f-elig", "eligibility"], ["f-status", "status"], ["f-sort", "sort"]]) {
    $("#" + id).value = jobFilters[key];
    $("#" + id).onchange = (e) => { jobFilters[key] = e.target.value; loadJobs(); };
  }
  let t;
  $("#f-q").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { jobFilters.q = e.target.value; loadJobs(); }, 250); };
  wireAddByLink();
  await loadJobs();
}

function wireAddByLink() {
  const preview = $("#add-preview");
  const hide = () => { preview.hidden = true; };
  $("#add-cancel").onclick = hide;
  $("#add-lookup").onclick = async () => {
    const url = $("#add-url").value.trim();
    if (!url) { toast("Paste a job link first", true); return; }
    const btn = $("#add-lookup");
    btn.disabled = true; btn.textContent = "Looking up…";
    try {
      const p = await api("/jobs/preview-url", { method: "POST", body: { url } });
      $("#add-title").value = p.title || "";
      $("#add-company").value = p.company || "";
      $("#add-location").value = p.location || "";
      $("#add-summary").textContent = p.description
        ? (p.description.length > 420 ? p.description.slice(0, 420) + "…" : p.description)
        : (p.summary || "No description text on the page.");
      preview.dataset.url = p.url || url;
      preview.dataset.source = p.source || "manual";
      preview.dataset.description = p.description || "";
      preview.hidden = false;
      toast("Summary ready — check and add");
    } catch {
      hide();
      /* api() already toasted “not added” style errors */
    } finally {
      btn.disabled = false; btn.textContent = "Look up";
    }
  };
  $("#add-url").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#add-lookup").click(); } };
  $("#add-save").onclick = async () => {
    const btn = $("#add-save");
    btn.disabled = true;
    try {
      const r = await api("/jobs/from-url", {
        method: "POST",
        body: {
          url: preview.dataset.url || $("#add-url").value.trim(),
          title: $("#add-title").value.trim(),
          company: $("#add-company").value.trim(),
          location: $("#add-location").value.trim(),
          description: preview.dataset.description || "",
          source: preview.dataset.source || "manual",
        },
      });
      toast(r.message || "Added");
      $("#add-url").value = "";
      hide();
      await loadJobs();
      refreshSide();
    } catch {
      /* toast already shown */
    } finally {
      btn.disabled = false;
    }
  };
}

async function loadJobs() {
  const p = new URLSearchParams(Object.entries(jobFilters).filter(([, v]) => v));
  const jobs = await api("/jobs?" + p);
  const box = $("#jobs-table");
  if (!jobs.length) {
    box.innerHTML = `<div class="empty"><b>No jobs here yet</b>The first run fills this list. Ask Claude to “run the job copilot”, or wait for the next scheduled run.</div>`;
    return;
  }
  box.innerHTML = `<table><thead><tr><th>Fit</th><th>Role</th><th class="hide-sm">Where</th>
    <th class="hide-sm">Posted</th><th>Status</th><th></th></tr></thead><tbody>
    ${jobs.map((j) => `<tr class="click" data-id="${j.id}">
      <td>${scoreBadge(j.fit_score)}</td>
      <td><div class="t-title">${esc(j.title)}</div><div class="t-co">${esc(j.company)}${j.salary_text ? " · " + esc(j.salary_text) : ""}</div></td>
      <td class="hide-sm">${scopeTag(j.scope)} ${j.work_mode ? `<span class="tag">${esc(j.work_mode)}</span>` : ""}
        <div class="small muted">${esc(j.location)}</div></td>
      <td class="hide-sm small muted">${ago(j.posted_at || j.found_at)}<div class="faint">${esc((j.sources || []).join(", "))}</div></td>
      <td>${eligTag(j.eligibility, j.skip_reason)} <span class="tag status">${esc(STATUS_LABEL[j.status])}</span></td>
      <td>${["new", "skipped"].includes(j.status)
        ? `<button class="small" data-queue="${j.id}">Tailor this</button>` : ""}</td>
    </tr>`).join("")}</tbody></table>`;
  $$("tr.click", box).forEach((tr) => tr.onclick = (e) => {
    if (e.target.dataset.queue) return;
    openJob(+tr.dataset.id);
  });
  $$("[data-queue]", box).forEach((b) => b.onclick = async () => {
    await api(`/jobs/${b.dataset.queue}/queue`, { method: "POST" });
    toast("Queued: Claude tailors it on the next run");
    loadJobs(); refreshSide();
  });
}

// ------------------------------------------------------------ job drawer
function closeDrawer() { $$(".drawer, .drawer-bg").forEach((e) => e.remove()); }

async function openJob(id) {
  const j = await api(`/jobs/${id}`);
  closeDrawer();
  const bg = document.createElement("div"); bg.className = "drawer-bg"; bg.onclick = closeDrawer;
  const d = document.createElement("div"); d.className = "drawer";
  const br = j.score_breakdown || {};
  d.innerHTML = `
    <button class="close small" aria-label="Close">Close</button>
    <h1>${esc(j.title)}</h1>
    <p class="sub">${esc(j.company)} · ${esc(j.location)}</p>
    <div class="row" style="margin-bottom:14px">${scoreBadge(j.fit_score)} ${scopeTag(j.scope)} ${eligTag(j.eligibility, j.skip_reason)}
      <span class="tag status">${esc(STATUS_LABEL[j.status])}</span></div>
    ${j.skip_reason ? `<div class="banner warn"><b>Skip reason:</b> ${esc(j.skip_reason)}</div>` : ""}
    ${j.rationale ? `<p>${esc(j.rationale)}</p>` : ""}
    ${Object.keys(br).length ? `<h3>Score</h3><dl class="kv">${Object.entries(br).map(([k, v]) =>
      `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""}
    <h3>Details</h3>
    <dl class="kv">
      <dt>Work mode</dt><dd>${esc(j.work_mode || "Not stated")}</dd>
      <dt>Salary</dt><dd>${esc(j.salary_text || "Not stated")}</dd>
      <dt>Posted</dt><dd>${ago(j.posted_at) || "Unknown"} <span class="faint">(found ${ago(j.found_at)})</span></dd>
      <dt>Found on</dt><dd>${esc((j.sources || []).join(", "))}</dd>
      <dt>CV to use</dt><dd>${esc(masterLabel(j.master_id) || "Chosen when scored")}</dd>
      <dt>Apply</dt><dd>${j.apply_url ? `<a href="${esc(j.apply_url)}" target="_blank" rel="noopener">Open application page ↗</a>` : "No link"}</dd>
    </dl>
    ${(j.status === "new" && (j.fit_score ?? 0) >= 55 && (j.fit_score ?? 0) < 70)
      ? `<div class="banner warn"><b>Recommend tailor:</b> score is mid-range, but a job-specific rewrite can still raise your odds.</div>` : ""}
    <div class="row" style="margin:16px 0">
      ${["new", "skipped"].includes(j.status) ? `<button class="primary" data-act="queue">Tailor this</button>` : ""}
      ${["tailored", "ready"].includes(j.status) ? `<a class="btn primary" href="#review/${j.id}">Open in Review</a>` : ""}
      ${j.status !== "skipped" ? `<button data-act="skip">Not interested</button>` : ""}
      <select data-act="status">${Object.entries(STATUS_LABEL).map(([k, v]) =>
        `<option value="${k}" ${k === j.status ? "selected" : ""}>${v}</option>`).join("")}</select>
    </div>
    <h3>Notes for tailoring</h3>
    <textarea rows="3" data-act="tnotes" placeholder="e.g. Software Engineer framing; hide dates for DevOps; lead with Azure from existing bullets">${esc(j.tailor_notes)}</textarea>
    <div class="row" style="margin-top:6px"><button class="small" data-act="retailor">${j.cv_file ? "Re-tailor with these notes" : "Tailor with these notes"}</button>
      <span class="small faint">Queued — then ask Cursor to run Job Copilot. Earlier versions are kept.</span></div>
    <h3>Your notes</h3>
    <textarea rows="3" data-act="notes" placeholder="Your own notes on this job">${esc(j.notes)}</textarea>
    <h3>Posting</h3>
    <div class="desc">${esc(j.description || "No description captured.")}</div>
    <h3>History</h3>
    <div class="small muted">${(j.events || []).map((e) => `${fmtDate(e.at)} · ${esc(e.event)} ${esc(e.detail)}`).join("<br>")}</div>`;
  document.body.append(bg, d);
  $(".close", d).onclick = closeDrawer;
  const after = () => { refreshSide(); if (location.hash.startsWith("#jobs") || !location.hash) loadJobs(); if (location.hash.startsWith("#tracker")) viewTracker(); };
  const q = $("[data-act=queue]", d);
  if (q) q.onclick = async () => { await api(`/jobs/${id}/queue`, { method: "POST" }); toast("Queued for the next run"); openJob(id); after(); };
  const sk = $("[data-act=skip]", d);
  if (sk) sk.onclick = async () => { await api(`/jobs/${id}`, { method: "PATCH", body: { status: "skipped" } }); toast("Skipped"); closeDrawer(); after(); };
  $("[data-act=status]", d).onchange = async (e) => { await api(`/jobs/${id}`, { method: "PATCH", body: { status: e.target.value } }); toast("Status updated"); after(); };
  $("[data-act=notes]", d).onchange = async (e) => { await api(`/jobs/${id}`, { method: "PATCH", body: { notes: e.target.value } }); toast("Notes saved"); };
  $("[data-act=tnotes]", d).onchange = async (e) => { await api(`/jobs/${id}`, { method: "PATCH", body: { tailor_notes: e.target.value } }); toast("Saved"); };
  $("[data-act=retailor]", d).onclick = async () => {
    await api(`/jobs/${id}/retailor`, { method: "POST", body: { tailor_notes: $("[data-act=tnotes]", d).value } });
    toast("Queued: Claude tailors it on the next run"); openJob(id); after();
  };
}

// ------------------------------------------------------------ review
async function viewReview(arg) {
  const jobs = await api("/jobs?status=tailored,ready&sort=score");
  if (!jobs.length) {
    main().innerHTML = `<h1>Review</h1><div class="card empty"><b>Nothing to review</b>
      Tailored CVs, cover letters and screening answers appear here after a run.</div>`;
    return;
  }
  const current = +arg || jobs[0].id;
  main().innerHTML = `<h1>Review</h1>
    <p class="sub">Check each tailored application, then approve it. Approved jobs are what Claude prefills in Chrome.</p>
    <div class="split">
      <div class="card list">${jobs.map((j) => `
        <div class="item ${j.id === current ? "on" : ""}" data-id="${j.id}">
          <div class="row">${scoreBadge(j.fit_score)} <span class="tag ${j.status === "ready" ? "apply" : "status"}">${j.status === "ready" ? "Approved" : "To review"}</span></div>
          <div class="t-title">${esc(j.title)}</div><div class="t-co">${esc(j.company)} · ${esc(SCOPE_LABEL[j.scope] || j.scope)}</div>
        </div>`).join("")}</div>
      <div id="review-pane"></div>
    </div>`;
  $$(".list .item").forEach((it) => it.onclick = () => { location.hash = `#review/${it.dataset.id}`; });
  await renderReview(current);
}

async function renderReview(id) {
  const [j, bank] = await Promise.all([api(`/jobs/${id}`), api("/answers").catch(() => [])]);
  const pane = $("#review-pane");
  const screening = j.screening || [];
  const approvedBank = (bank || []).filter((a) => a.status === "approved" && (a.answer || "").trim());
  const bankPreview = approvedBank.slice(0, 12);
  pane.innerHTML = `
    <div class="card pad">
      <div class="row" style="justify-content:space-between">
        <div><h1>${esc(j.title)}</h1><div class="muted">${esc(j.company)} · ${esc(j.location)}</div></div>
        <div class="row">
          ${j.apply_url ? `<a class="btn" href="${esc(j.apply_url)}" target="_blank" rel="noopener">Application page ↗</a>` : ""}
          ${j.status === "tailored" ? `<button class="primary" data-act="approve">Approve for prefill</button>` : ""}
          ${j.status === "ready" ? `<button data-act="unapprove">Back to review</button><button class="primary" data-act="applied">I submitted it</button>` : ""}
          <button class="danger" data-act="reject">Not applying</button>
        </div>
      </div>
      ${j.rationale ? `<p class="muted" style="margin-bottom:0">${esc(j.rationale)}</p>` : ""}
      <div class="small faint" style="margin-top:6px">CV used: ${esc(masterLabel(j.master_id))}${j.folder ? ` · Folder: applications/${esc(j.folder)}` : ""}</div>
    </div>
    <div class="docs" style="margin-top:16px">
      <div>
        <h3>Tailored CV</h3>
        ${j.cv_file ? `<iframe class="pdf" src="/api/jobs/${id}/file/cv"></iframe>
          <div class="row" style="margin-top:6px"><a class="btn small" href="/api/jobs/${id}/file/cv" target="_blank">Open PDF ↗</a></div>`
          : `<div class="card empty">No CV file yet.</div>`}
      </div>
      <div>
        <h3>Cover letter</h3>
        <textarea rows="14" data-f="cover_letter">${esc(j.cover_letter)}</textarea>
        <div class="row" style="margin-top:6px">
          ${j.cover_file ? `<a class="btn small" href="/api/jobs/${id}/file/cover" target="_blank">Open PDF ↗</a>` : ""}
          <span class="small faint">Edits save for prefill; re-tailor or ask Cursor to re-render the PDF after big changes.</span>
        </div>
        <h3>Screening answers for this job</h3>
        ${screening.length ? screening.map((s, i) => `
          <div class="qa"><div class="q">${esc(s.question)} ${s.needs_review ? `<span class="tag unclear">check this</span>` : ""}</div>
          <div class="a"><span>${esc(s.answer)}</span><button class="small" data-copy="${i}">Copy</button></div></div>`).join("")
          : `<div class="card empty" style="padding:12px"><b>None captured for this application yet</b>
            <p class="small muted" style="margin:6px 0 0">They should be drafted on the next tailor/re-tailor from the posting + answer bank. Do not approve for prefill until you have reviewed answers against the application page.</p></div>`}
        ${bankPreview.length ? `<h3>Answer bank (approved)</h3>
          <p class="small muted">Reusable answers ready for forms. Edit them under Answers.</p>
          ${bankPreview.map((a) => `
            <div class="qa"><div class="q">${esc(a.question)}</div>
            <div class="a"><span>${esc(a.answer)}</span></div></div>`).join("")}` : ""}
        <h3>Notes for re-tailor</h3>
        <textarea rows="3" data-f="tailor_notes" placeholder="What should change? e.g. Software Engineer framing; hide dates; lead with Azure">${esc(j.tailor_notes)}</textarea>
        <div class="row" style="margin-top:6px"><button class="small" data-act="retailor">Re-tailor with these notes</button></div>
        <h3>Message to the hiring manager</h3>
        <textarea rows="6" data-f="outreach" placeholder="Drafted after you apply">${esc(j.outreach)}</textarea>
        <h3>Posting</h3>
        <div class="desc">${esc(j.description)}</div>
      </div>
    </div>`;
  const set = async (body, msg) => { await api(`/jobs/${id}`, { method: "PATCH", body }); toast(msg); viewReview(id); };
  const on = (a, f) => { const b = $(`[data-act=${a}]`, pane); if (b) b.onclick = f; };
  on("approve", () => {
    if (!screening.length && !confirm("No screening answers were captured for this job yet. Approve for prefill anyway?")) return;
    set({ status: "ready" }, "Approved: ready for prefill");
  });
  on("unapprove", () => set({ status: "tailored" }, "Moved back to review"));
  on("applied", () => {
    const fu = new Date(Date.now() + 5 * 864e5).toISOString().slice(0, 10);
    set({ status: "applied", follow_up_date: fu }, "Marked applied · follow-up in 5 days");
  });
  on("reject", () => set({ status: "skipped" }, "Removed from the queue"));
  on("retailor", async () => {
    await api(`/jobs/${id}/retailor`, { method: "POST", body: { tailor_notes: $("[data-f=tailor_notes]", pane).value } });
    toast("Queued for re-tailoring — ask Cursor to run Job Copilot"); viewReview();
  });
  $$("[data-f]", pane).forEach((t) => t.onchange = async () => {
    await api(`/jobs/${id}`, { method: "PATCH", body: { [t.dataset.f]: t.value } }); toast("Saved");
  });
  $$("[data-copy]", pane).forEach((b) => b.onclick = () => {
    navigator.clipboard.writeText(screening[+b.dataset.copy].answer); toast("Copied");
  });
}

// ------------------------------------------------------------ tracker
const COLUMNS = [
  ["Saved", ["new", "queued"]], ["Tailored", ["tailored"]], ["Ready to apply", ["ready"]],
  ["Applied", ["applied"]], ["Contacted", ["contacted"]], ["Interviewing", ["interviewing"]],
  ["Offer", ["offer"]], ["Rejected", ["rejected"]],
];

async function viewTracker() {
  const jobs = await api("/jobs?status=" + COLUMNS.flatMap((c) => c[1]).join(",") + "&sort=score&limit=2000");
  const saved = jobs.filter((j) => ["new", "queued"].includes(j.status));
  const savedShown = saved.filter((j) => j.status === "queued" || (["apply", "unclear"].includes(j.eligibility) && (j.fit_score ?? 0) >= 55)).slice(0, 40);
  const today = new Date().toISOString().slice(0, 10);
  main().innerHTML = `<h1>Tracker</h1>
    <p class="sub">Drag a card to move it. Follow-up dates turn the card amber when due.
      ${saved.length > savedShown.length ? `Saved shows your ${savedShown.length} strongest of ${saved.length}; the rest are on the Jobs screen.` : ""}</p>
    <div class="board">${COLUMNS.map(([name, sts]) => {
      const items = sts.includes("new") ? savedShown : jobs.filter((j) => sts.includes(j.status));
      return `<div class="col"><div class="col-h">${name}<span class="faint">${sts.includes("new") ? saved.length : items.length}</span></div>
        <div class="col-b" data-status="${sts[0]}">${items.map((j) => `
          <div class="kcard ${j.follow_up_date && j.follow_up_date <= today && ["applied", "contacted", "interviewing"].includes(j.status) ? "due" : ""}"
               draggable="true" data-id="${j.id}">
            <div class="row" style="justify-content:space-between"><span class="t-title">${esc(j.title)}</span>${scoreBadge(j.fit_score)}</div>
            <div class="t-co">${esc(j.company)}</div>
            <div class="small faint">${esc(SCOPE_LABEL[j.scope] || j.scope)}${j.status === "queued" ? " · queued" : ""}${(j.status === "new" && (j.fit_score ?? 0) >= 55 && (j.fit_score ?? 0) < 70) ? " · recommend tailor" : ""}${j.follow_up_date ? ` · follow up ${esc(j.follow_up_date)}` : ""}</div>
          </div>`).join("")}</div></div>`;
    }).join("")}</div>`;
  $$(".kcard").forEach((c) => {
    c.ondragstart = (e) => e.dataTransfer.setData("text/plain", c.dataset.id);
    c.onclick = () => openJob(+c.dataset.id);
  });
  $$(".col-b").forEach((col) => {
    col.ondragover = (e) => { e.preventDefault(); col.classList.add("drop"); };
    col.ondragleave = () => col.classList.remove("drop");
    col.ondrop = async (e) => {
      e.preventDefault(); col.classList.remove("drop");
      const id = e.dataTransfer.getData("text/plain");
      const body = { status: col.dataset.status };
      if (["applied", "contacted"].includes(body.status))
        body.follow_up_date = new Date(Date.now() + 5 * 864e5).toISOString().slice(0, 10);
      await api(`/jobs/${id}`, { method: "PATCH", body });
      toast(`Moved to ${STATUS_LABEL[body.status]}`);
      viewTracker(); refreshSide();
    };
  });
}

// ------------------------------------------------------------ answers
const ansFilter = { status: "", q: "" };

async function viewAnswers() {
  main().innerHTML = `<h1>Answer bank</h1>
    <p class="sub">What Claude uses to fill application forms. Nothing marked “needs your answer” is ever submitted as-is.</p>
    <div class="bar">
      <input type="search" id="a-q" placeholder="Search questions and answers" value="${esc(ansFilter.q)}">
      <select id="a-status"><option value="">All answers</option><option value="needs_review">Needs your answer or check</option><option value="approved">Approved</option></select>
      <span class="grow"></span><button id="a-new">Add an answer</button>
    </div>
    <div id="a-list"></div>`;
  $("#a-status").value = ansFilter.status;
  $("#a-status").onchange = (e) => { ansFilter.status = e.target.value; loadAnswers(); };
  let t; $("#a-q").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { ansFilter.q = e.target.value; loadAnswers(); }, 250); };
  $("#a-new").onclick = async () => {
    const q = prompt("Question as forms ask it:");
    if (!q) return;
    await api("/answers", { method: "POST", body: { question: q, category: "Other", status: "needs_review" } });
    loadAnswers();
  };
  await loadAnswers();
}

async function loadAnswers() {
  const p = new URLSearchParams(Object.entries(ansFilter).filter(([, v]) => v));
  const list = await api("/answers?" + p);
  const groups = {};
  list.forEach((a) => (groups[a.category] ||= []).push(a));
  $("#a-list").innerHTML = Object.keys(groups).length ? Object.entries(groups).map(([cat, items]) => `
    <h2>${esc(cat)}</h2>
    <div class="card">${items.map((a) => `
      <div class="pad" style="border-bottom:1px solid var(--line)" data-id="${a.id}">
        <div class="row" style="justify-content:space-between">
          <b>${esc(a.question)}</b>
          <span>${a.status === "approved" ? `<span class="tag apply">Approved</span>` : `<span class="tag unclear">${a.answer ? "Check this" : "Needs your answer"}</span>`}
            <span class="tag">${esc({ cv: "From CV", jobcopilot: "From JobCopilot", questionnaire: "Questionnaire", drafted: "Drafted by Claude", you: "Yours" }[a.source] || a.source)}</span></span>
        </div>
        ${a.notes ? `<div class="small muted" style="margin:4px 0">${esc(a.notes)}</div>` : ""}
        <textarea rows="2" style="margin-top:6px">${esc(a.answer)}</textarea>
        <div class="row" style="margin-top:6px">
          <button class="small primary" data-act="approve">${a.status === "approved" ? "Save" : "Save and approve"}</button>
          ${a.status === "approved" ? `<button class="small" data-act="unapprove">Mark for review</button>` : ""}
          <button class="small danger" data-act="delete">Delete</button>
        </div>
      </div>`).join("")}</div>`).join("")
    : `<div class="card empty"><b>No answers match</b></div>`;
  $$("#a-list [data-id]").forEach((box) => {
    const id = box.dataset.id;
    $("[data-act=approve]", box).onclick = async () => {
      const answer = $("textarea", box).value.trim();
      if (!answer) { toast("Write an answer first"); return; }
      await api(`/answers/${id}`, { method: "PUT", body: { answer, status: "approved" } });
      toast("Saved"); loadAnswers(); refreshSide();
    };
    const un = $("[data-act=unapprove]", box);
    if (un) un.onclick = async () => { await api(`/answers/${id}`, { method: "PUT", body: { status: "needs_review" } }); loadAnswers(); refreshSide(); };
    $("[data-act=delete]", box).onclick = async () => {
      if (!confirm("Delete this answer?")) return;
      await api(`/answers/${id}`, { method: "DELETE" }); loadAnswers(); refreshSide();
    };
  });
}

// ------------------------------------------------------------ searches
const SOURCES = {
  linkedin: "LinkedIn", bayt: "Bayt", gulftalent: "GulfTalent", naukrigulf: "NaukriGulf", indeed: "Indeed",
  wellfound: "Wellfound", myjobmag: "MyJobMag", jobslin: "Jobslin",
  workable: "Workable", smartrecruiters: "SmartRecruiters", remote_boards: "Remote job boards", watchlist: "Employer watchlist",
};
const MODES = [["onsite", "On-site"], ["hybrid", "Hybrid"], ["remote", "Remote"]];
const COUNTRIES = ["Anywhere", "Qatar", "United Arab Emirates", "Saudi Arabia", "Bahrain", "Kuwait", "Oman", "Egypt", "Jordan",
  "United Kingdom", "Ireland", "Germany", "Netherlands", "France", "Spain", "Portugal", "Poland", "Sweden", "Switzerland",
  "United States", "Canada", "Australia", "New Zealand", "Singapore", "India", "Pakistan", "Nigeria", "Kenya", "South Africa"];
let SETTINGS = {};

async function viewSearches() {
  const [searches, watch, settings] = await Promise.all([api("/searches"), api("/watchlist"), api("/settings")]);
  SETTINGS = settings;
  main().innerHTML = `<h1>Searches</h1>
    <p class="sub">What each run looks for: job titles, where, and which boards. Changes apply from the next run.</p>
    <datalist id="countries">${COUNTRIES.map((c) => `<option value="${c}">`).join("")}</datalist>
    <div id="s-list">${searches.length ? searches.map(searchCard).join("") : `<div class="card empty"><b>No searches yet</b>Add one with the job titles you want and where you can work.</div>`}</div>
    <button id="s-new" class="primary" style="margin-top:12px">Add a search</button>
    <h2>Employer watchlist</h2>
    <p class="sub">Career pages checked directly on each run. Claude finds the page for any employer without a link.</p>
    <div class="card"><table><thead><tr><th>On</th><th>Employer</th><th class="hide-sm">Sector</th><th>Careers page</th><th></th></tr></thead>
    <tbody>${watch.map((w) => `<tr data-id="${w.id}">
      <td><input type="checkbox" data-f="enabled" ${w.enabled ? "checked" : ""} aria-label="Enabled"></td>
      <td><input type="text" data-f="company" value="${esc(w.company)}"></td>
      <td class="hide-sm"><input type="text" data-f="sector" value="${esc(w.sector)}" style="width:100%"></td>
      <td><input type="url" data-f="careers_url" value="${esc(w.careers_url)}" placeholder="Found on the next run" style="width:100%"></td>
      <td><button class="small danger" data-del>Remove</button></td></tr>`).join("")}</tbody></table>
      <div class="pad"><button id="w-new">Add an employer</button></div></div>`;
  searches.forEach((s) => bindSearch($(`.search[data-id="${s.id}"]`), s));
  $("#s-new").onclick = async () => {
    await api("/searches", { method: "POST", body: { name: "New search", keywords: [], sources: ["linkedin", "indeed"],
      locations: [], enabled: 1 } });
    viewSearches();
  };
  $$("tr[data-id]").forEach((tr) => {
    const id = tr.dataset.id;
    $$("[data-f]", tr).forEach((inp) => inp.onchange = async () => {
      const v = inp.type === "checkbox" ? (inp.checked ? 1 : 0) : inp.value.trim();
      await api(`/watchlist/${id}`, { method: "PUT", body: { [inp.dataset.f]: v } }); toast("Saved");
    });
    $("[data-del]", tr).onclick = async () => { if (confirm("Remove this employer?")) { await api(`/watchlist/${id}`, { method: "DELETE" }); viewSearches(); } };
  });
  $("#w-new").onclick = async () => {
    const c = prompt("Employer name:"); if (!c) return;
    await api("/watchlist", { method: "POST", body: { company: c, sector: "", notes: "Added by you" } });
    viewSearches();
  };
}

function locRow(l, i) {
  return `<div class="loc" data-i="${i}">
    <input type="text" list="countries" data-lf="country" value="${esc(l.country)}" placeholder="Country or Anywhere" aria-label="Country">
    <div class="row">${MODES.map(([k, v]) => `<label class="toggle small"><input type="checkbox" data-mode="${k}" ${(l.modes || []).includes(k) ? "checked" : ""}> ${v}</label>`).join("")}</div>
    <label class="small muted">Priority <select data-lf="priority">${[1, 2, 3, 4, 5].map((p) => `<option ${+l.priority === p ? "selected" : ""}>${p}</option>`).join("")}</select></label>
    <span></span>
    <button class="small" data-rmloc aria-label="Remove location">Remove</button>
  </div>`;
}

function searchCard(s) {
  const presets = Object.keys(SETTINGS.location_presets || {});
  return `<div class="card pad search" data-id="${s.id}" style="margin-bottom:12px">
    <div class="row" style="justify-content:space-between">
      <div class="row"><label class="toggle"><input type="checkbox" data-f="enabled" ${s.enabled ? "checked" : ""}> On</label>
        <input type="text" data-f="name" value="${esc(s.name)}" style="font-weight:600;min-width:260px" aria-label="Search name"></div>
      <div class="row"><button class="small danger" data-del>Delete</button></div>
    </div>
    ${s.notes ? `<div class="small muted" style="margin:6px 0">${esc(s.notes)}</div>` : ""}
    <div class="field" style="margin-top:12px"><label>${s.title_group === "sweep" ? "Search terms" : "Job titles"}</label>
      <div class="chips">${(s.keywords || []).map((k, i) => `<span class="chip">${esc(k)}<button data-rm="${i}" aria-label="Remove ${esc(k)}">×</button></span>`).join("")}
        <input type="text" data-add placeholder="Type a title and press Enter" style="min-width:220px"></div></div>
    <div class="field"><label>Where, and how you'll work there</label>
      <div class="card" style="padding:4px 12px">${(s.locations || []).map(locRow).join("") || `<div class="muted small" style="padding:8px 0">No locations yet: add one below.</div>`}</div>
      <div class="row" style="margin-top:6px"><button class="small" data-addloc>Add a location</button>
        ${presets.length ? `<select data-preset><option value="">Add a preset…</option>${presets.map((p) => `<option>${esc(p)}</option>`).join("")}</select>` : ""}</div>
      <span class="hint">Priority 1 ranks highest. “Anywhere” means remote roles open worldwide. On-site or hybrid roles in countries where you can't work are marked “eligibility unclear”.</span></div>
    <div class="field"><label>Job boards</label><div class="row">${Object.entries(SOURCES).map(([k, v]) =>
      `<label class="toggle small"><input type="checkbox" data-src="${k}" ${(s.sources || []).includes(k) ? "checked" : ""}> ${v}</label>`).join("")}</div></div>
  </div>`;
}

function bindSearch(card, s) {
  const id = s.id;
  const save = async (body, reload) => { await api(`/searches/${id}`, { method: "PUT", body }); toast("Saved"); if (reload) viewSearches(); };
  s.locations = s.locations || [];
  $("[data-f=enabled]", card).onchange = (e) => save({ enabled: e.target.checked ? 1 : 0 });
  $("[data-f=name]", card).onchange = (e) => save({ name: e.target.value });
  $$("[data-src]", card).forEach((c) => c.onchange = () =>
    save({ sources: $$("[data-src]", card).filter((x) => x.checked).map((x) => x.dataset.src) }));
  $$("[data-rm]", card).forEach((b) => b.onclick = () => { s.keywords.splice(+b.dataset.rm, 1); save({ keywords: s.keywords }, true); });
  $("[data-add]", card).onkeydown = (e) => {
    if (e.key !== "Enter" || !e.target.value.trim()) return;
    s.keywords.push(e.target.value.trim()); save({ keywords: s.keywords }, true);
  };
  $$(".loc", card).forEach((row) => {
    const i = +row.dataset.i;
    const sync = () => {
      s.locations[i] = { country: $("[data-lf=country]", row).value.trim(),
        modes: $$("[data-mode]", row).filter((x) => x.checked).map((x) => x.dataset.mode),
        priority: +$("[data-lf=priority]", row).value };
      save({ locations: s.locations });
    };
    $$("input, select", row).forEach((el) => el.onchange = sync);
    $("[data-rmloc]", row).onclick = () => { s.locations.splice(i, 1); save({ locations: s.locations }, true); };
  });
  $("[data-addloc]", card).onclick = () => { s.locations.push({ country: "", modes: ["remote"], priority: 2 }); save({ locations: s.locations }, true); };
  const pre = $("[data-preset]", card);
  if (pre) pre.onchange = () => {
    const add = (SETTINGS.location_presets || {})[pre.value] || [];
    const have = new Set(s.locations.map((l) => l.country.toLowerCase()));
    add.forEach((l) => { if (!have.has(l.country.toLowerCase())) s.locations.push(l); });
    save({ locations: s.locations }, true);
  };
  $("[data-del]", card).onclick = async () => { if (confirm(`Delete “${s.name}”?`)) { await api(`/searches/${id}`, { method: "DELETE" }); viewSearches(); } };
}

// ------------------------------------------------------------ master CVs
async function viewMasters() {
  const [list, searches] = await Promise.all([api("/masters?include_archived=true"), api("/searches")]);
  MASTERS = list.filter((m) => m.status !== "archived");
  const groups = searches.map((s) => s.name);
  const st = { ready: ["apply", "Ready"], waiting_import: ["unclear", "Waiting for import"], archived: ["", "Archived"] };
  main().innerHTML = `<h1>Master CVs</h1>
    <p class="sub">The CVs every application is tailored from. Tailoring only reorders and rephrases what's in them, so keep them complete and true.</p>
    <div class="card pad" style="margin-bottom:16px">
      <div class="row"><b>Add a master CV</b><span class="grow"></span></div>
      <div class="row" style="margin-top:8px"><input type="text" id="m-label" placeholder="Name, e.g. Security Engineering – Gulf" style="min-width:280px">
        <input type="file" id="m-file" accept=".docx,.doc,.pdf,.md,.txt"><button class="primary" id="m-up">Upload</button></div>
      <div class="hint small faint" style="margin-top:6px">Word or PDF. Claude turns it into a structured master on the next run (or when you ask it to), then it shows as Ready.</div>
    </div>
    <datalist id="countries">${COUNTRIES.map((c) => `<option value="${c}">`).join("")}</datalist>
    ${list.map((m) => `<div class="card mcard ${m.status}" data-id="${m.id}">
      <div class="row" style="justify-content:space-between">
        <div class="row"><input type="text" data-f="label" value="${esc(m.label)}" style="font-weight:600;min-width:260px" aria-label="Name" ${m.status === "archived" ? "disabled" : ""}>
          <span class="tag ${st[m.status][0]}">${st[m.status][1]}</span>${m.is_fallback ? `<span class="tag status">Fallback</span>` : ""}</div>
        <div class="row">
          ${m.editor_url ? `<a class="btn small" href="${esc(m.editor_url)}" target="_blank" rel="noopener">Open in editor ↗</a>` : ""}
          ${m.status !== "archived" ? `<label class="btn small">Replace…<input type="file" data-replace hidden accept=".docx,.doc,.pdf,.md,.txt"></label>
            ${m.is_fallback ? "" : `<button class="small" data-fallback>Make fallback</button>`}
            <button class="small danger" data-archive>Archive</button>` : `<button class="small" data-restore>Restore</button>`}
        </div>
      </div>
      <div class="small faint" style="margin:6px 0">${esc(m.file_path)}${m.file_exists ? "" : " · file missing"}${m.replaces_id ? ` · replaces #${m.replaces_id}` : ""}</div>
      ${m.status === "archived" ? "" : `<div class="grid2" style="margin-top:8px">
        <div class="field"><label>Use for these searches</label><div class="row">${groups.map((g) =>
          `<label class="toggle small"><input type="checkbox" data-group="${esc(g)}" ${(m.title_groups || []).includes(g) ? "checked" : ""}> ${esc(g)}</label>`).join("") || `<span class="muted small">Create searches first.</span>`}</div></div>
        <div class="field"><label>…and these locations</label>
          <input type="text" data-f="locs" list="countries" value="${esc((m.locations || []).map((l) => l.country).join(", "))}" placeholder="e.g. Qatar, United Arab Emirates, Anywhere">
          <span class="hint">Comma separated. Leave empty for any location.</span></div>
      </div>`}
    </div>`).join("") || `<div class="card empty"><b>No master CVs yet</b>Upload your CV above to get started.</div>`}`;
  $("#m-up").onclick = async () => {
    const f = $("#m-file").files[0];
    if (!f) { toast("Choose a file first"); return; }
    const fd = new FormData(); fd.append("file", f); fd.append("label", $("#m-label").value);
    const r = await fetch("/api/masters", { method: "POST", body: fd });
    if (!r.ok) { toast((await r.json()).detail || "Upload failed"); return; }
    toast("Uploaded. Claude imports it on the next run"); viewMasters(); refreshSide();
  };
  $$(".mcard").forEach((card) => {
    const id = card.dataset.id;
    const m = list.find((x) => x.id === +id);
    const put = async (body, reload) => { await api(`/masters/${id}`, { method: "PUT", body }); toast("Saved"); if (reload) viewMasters(); };
    const lab = $("[data-f=label]", card); if (lab) lab.onchange = () => put({ label: lab.value });
    $$("[data-group]", card).forEach((c) => c.onchange = () => put({ title_groups: $$("[data-group]", card).filter((x) => x.checked).map((x) => x.dataset.group) }));
    const locs = $("[data-f=locs]", card);
    if (locs) locs.onchange = () => {
      const old = Object.fromEntries((m.locations || []).map((l) => [l.country.toLowerCase(), l]));
      put({ locations: locs.value.split(",").map((x) => x.trim()).filter(Boolean).map((c) =>
        old[c.toLowerCase()] || { country: c, modes: c === "Anywhere" ? ["remote"] : ["onsite", "hybrid", "remote"], priority: 2 }) });
    };
    const fb = $("[data-fallback]", card); if (fb) fb.onclick = () => put({ is_fallback: 1 }, true);
    const ar = $("[data-archive]", card); if (ar) ar.onclick = () => { if (confirm("Archive this master? It stays in backups and can be restored.")) put({ status: "archived", is_fallback: 0 }, true); };
    const re = $("[data-restore]", card); if (re) re.onclick = () => put({ status: m.rm_resume_id ? "ready" : "waiting_import" }, true);
    const rp = $("[data-replace]", card);
    if (rp) rp.onchange = async () => {
      const fd = new FormData(); fd.append("file", rp.files[0]);
      const r = await fetch(`/api/masters/${id}/replace`, { method: "POST", body: fd });
      if (!r.ok) { toast((await r.json()).detail || "Upload failed"); return; }
      toast("New version uploaded. The old one is archived once Claude imports this"); viewMasters();
    };
  });
}

// ------------------------------------------------------------ get started
async function viewStart() {
  const s = await api("/setup");
  const left = s.steps.filter((x) => !x.done).length;
  main().innerHTML = `<h1>Get started</h1>
    <p class="sub">${left ? `${left} step${left > 1 ? "s" : ""} left before your first run.` : "All set. Use Run now in the bar above whenever you want new jobs."}</p>
    <div class="steps">${s.steps.map((x, i) => `<a class="card step ${x.done ? "done" : ""}" href="${x.href}" style="text-decoration:none;color:inherit">
      <span class="tick">${x.done ? "✓" : i + 1}</span><span class="label">${esc(x.label)}</span></a>`).join("")}</div>
    <h2>Where your data lives</h2>
    <p class="muted">${esc(s.data_folder)}<br><span class="small">Master CVs, applications, the database and backups. Change it in the <code>.env</code> file next to the <code>jc</code> script.</span></p>`;
}

// ------------------------------------------------------------ settings
async function viewSettings() {
  const [s, runs, backups] = await Promise.all([api("/settings"), api("/runs"), api("/backups")]);
  SETTINGS = s;
  const num = (k, attrs = "") => `<input type="number" data-s="${k}" value="${s[k] ?? ""}" ${attrs}>`;
  const list = (k) => `<input type="text" data-s="${k}" data-list value="${esc((s[k] || []).join(", "))}">`;
  const chk = (k, label) => `<label class="toggle"><input type="checkbox" data-s="${k}" data-bool ${s[k] ? "checked" : ""}> ${label}</label>`;
  const templates = ["swiss-single", "clean", "latex", "modern", "vivid-single", "swiss-two-column", "modern-two-column", "vivid", "modern-deedy", "deedy"];
  main().innerHTML = `<h1>Settings and runs</h1>
    <p class="sub">Claude reads these at the start of every run.</p>
    <div class="grid2">
      <div class="card pad">
        <h2 style="margin-top:0">You</h2>
        <div class="field"><label>Your name, as used in file names</label><input type="text" data-s="profile_name" value="${esc(s.profile_name)}" placeholder="e.g. Alex Morgan"></div>
        <div class="field"><label>Countries where you can legally work</label>${list("work_authorization")}
          <span class="hint">Comma separated. On-site and hybrid roles elsewhere are marked “eligibility unclear”.</span></div>
        <div class="field"><label>Languages you can work in</label>${list("languages")}</div>
      </div>
      <div class="card pad">
        <h2 style="margin-top:0">Pace and filters</h2>
        <div class="field"><label>Tailored applications per day</label>${num("daily_cap", 'min="1" max="60"')}
          <span class="hint">Jobs you queue by hand don't count toward this.</span></div>
        <div class="field"><label>Minimum fit score to tailor automatically</label>${num("fit_threshold", 'min="0" max="100"')}</div>
        <div class="field"><label>First run looks back (days)</label>${num("first_run_lookback_days", 'min="1" max="30"')}</div>
        <div class="field"><label>Minimum Gulf salary when stated (QAR per month)</label>${num("gulf_min_salary_qar_month", 'step="500" placeholder="No floor"')}</div>
        <div class="field"><label>Minimum remote salary when stated (USD per year)</label>${num("remote_min_salary_usd_year", 'step="1000" placeholder="No floor"')}</div>
      </div>
    </div>
    <h2>Tailoring</h2>
    <div class="grid2">
      <div class="card pad">
        <div class="field"><label>CV layout</label><select data-s="cv_template">${templates.map((t) => `<option ${t === s.cv_template ? "selected" : ""}>${t}</option>`).join("")}</select>
          <span class="hint">Single-column layouts read best in applicant tracking systems.</span></div>
        <div class="field"><label>Font size (1 small to 5 large)</label>${num("cv_font_size", 'min="1" max="5"')}</div>
        <div class="field"><label>Paper</label><select data-s="page_size">${["A4", "LETTER"].map((p) => `<option ${p === s.page_size ? "selected" : ""}>${p}</option>`).join("")}</select></div>
        <div class="field"><label>Page target</label>${num("page_target", 'min="1" max="4"')}
          <span class="hint">Tailoring keeps every bullet in your master, so a long master stays long. Shorten the master to hit this.</span></div>
        <div class="field"><label>Never mention</label>${list("never_mention")}<span class="hint">Words or facts a CV, letter or message must leave out. Comma separated.</span></div>
      </div>
      <div class="card pad">
        <div class="field">${chk("cover_letter_enabled", "Write a cover letter for each job")}</div>
        <div class="field"><label>Cover letter length (words)</label>${num("cover_letter_words", 'min="80" max="500" step="10"')}</div>
        <div class="field"><label>Tone</label><select data-s="cover_letter_tone">${["direct", "warm", "formal"].map((t) => `<option ${t === s.cover_letter_tone ? "selected" : ""}>${t}</option>`).join("")}</select></div>
        <div class="field"><label>Sentence for jobs where you can work locally</label>
          <textarea rows="2" data-sent="local_roles" placeholder="e.g. I live in Dubai and hold a valid UAE residence visa.">${esc(s.standard_sentences.local_roles)}</textarea></div>
        <div class="field"><label>Sentence for remote jobs elsewhere</label>
          <textarea rows="2" data-sent="remote_roles" placeholder="e.g. I am based in Dubai (GMT+4) and work remotely as a contractor.">${esc(s.standard_sentences.remote_roles)}</textarea></div>
        <div class="field">${chk("outreach_enabled", "Draft a message to the hiring manager")}</div>
        <div class="field"><label>Message length (words)</label>${num("outreach_words", 'min="30" max="200" step="10"')}</div>
      </div>
    </div>
    <h2>Runs</h2>
    <div class="card pad">
      <div class="field">${chk("schedule_enabled", "Also run automatically at these times (while this computer is on)")}</div>
      <div class="field"><label>Run times</label><input type="text" data-s="run_times" data-list value="${esc((s.run_times || []).join(", "))}"><span class="hint">24-hour, comma separated, your computer's time.</span></div>
    </div>
    <div class="card" style="margin-top:12px">${runs.length ? `<table><thead><tr><th>Started</th><th>Kind</th><th>Status</th><th>Found</th><th>New</th><th>Skipped</th><th>Tailored</th></tr></thead><tbody>
      ${runs.map((r) => `<tr class="click" data-run="${r.id}"><td>${fmtDate(r.started_at)}</td><td>${esc(r.kind)}</td><td>${esc(r.status)}</td>
        ${["found", "new", "skipped", "tailored"].map((k) => `<td class="num">${(r.stats || {})[k] ?? ""}</td>`).join("")}</tr>
        <tr hidden data-log="${r.id}"><td colspan="7"><pre class="log">${esc(r.log || "No log")}</pre></td></tr>`).join("")}
    </tbody></table>` : `<div class="empty"><b>No runs yet</b>Press Run now in the bar above.</div>`}</div>
    <h2>Clear job pipeline</h2>
    <div class="card pad">
      <p style="margin-top:0">Removes every job (saved, tailored, applied), run history, and application folders. Keeps master CVs, searches, watchlist, answer bank and settings.</p>
      <div class="row"><button class="danger" id="b-clear-pipeline">Clear jobs and applications…</button></div>
    </div>
    <h2>Backup and restore</h2>
    <div class="card pad">
      <p style="margin-top:0">One file with everything: jobs, answers, settings, master CVs, applications and Resume Matcher's data. Use it to move to another computer.</p>
      <div class="row"><button class="primary" id="b-make">Back up now</button><span class="small faint">Saved in ${esc(backups.folder)}</span></div>
      ${backups.backups.length ? `<table style="margin-top:12px"><thead><tr><th>Backup</th><th class="hide-sm">Contents</th><th>Size</th><th></th></tr></thead><tbody>
        ${backups.backups.map((b) => `<tr><td>${esc(b.name)}</td><td class="hide-sm small muted">${b.manifest.counts ? `${b.manifest.counts.jobs} jobs, ${b.manifest.counts.masters} masters, ${b.manifest.files} files` : ""}</td>
          <td class="num small">${(b.bytes / 1048576).toFixed(1)} MB</td>
          <td><a class="btn small" href="/api/backups/${encodeURIComponent(b.name)}">Download</a> <button class="small danger" data-restore="${esc(b.name)}">Restore</button></td></tr>`).join("")}
      </tbody></table>` : ""}
      <div class="row" style="margin-top:12px"><label class="btn">Restore from a file…<input type="file" id="b-file" accept=".zip" hidden></label>
        <span class="small faint">Replaces what's here now. Your current database is kept as a copy first.</span></div>
      <div id="b-msg" class="small" style="margin-top:8px"></div>
    </div>`;
  $$("[data-s]").forEach((inp) => inp.onchange = async () => {
    let v = inp.value.trim();
    if (inp.dataset.bool !== undefined) v = inp.checked;
    else if (inp.dataset.list !== undefined) v = v.split(",").map((x) => x.trim()).filter(Boolean);
    else if (inp.type === "number") v = v === "" ? null : Number(v);
    await api("/settings", { method: "PUT", body: { [inp.dataset.s]: v } }); toast("Saved"); refreshSide(); pollRun();
  });
  $$("[data-sent]").forEach((t) => t.onchange = async () => {
    const sent = { ...s.standard_sentences, [t.dataset.sent]: t.value.trim() };
    s.standard_sentences = sent;
    await api("/settings", { method: "PUT", body: { standard_sentences: sent } }); toast("Saved");
  });
  $$("[data-run]").forEach((tr) => tr.onclick = () => { const l = $(`[data-log="${tr.dataset.run}"]`); l.hidden = !l.hidden; });
  $("#b-clear-pipeline").onclick = async () => {
    if (!confirm("Clear all jobs, tailored/applied applications, and run history?\n\nMasters, searches and answers stay.")) return;
    if (!confirm("Last check: this cannot be undone unless you have a backup.")) return;
    try {
      const r = await api("/pipeline/clear", { method: "POST", body: { confirm: "clear", wipe_folders: true } });
      toast(`Cleared ${r.jobs_deleted} jobs, ${r.runs_deleted} runs, ${r.folders_deleted} folders`);
      refreshSide();
      viewSettings();
    } catch { /* toasted */ }
  };
  $("#b-make").onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Backing up…";
    try { const b = await api("/backups", { method: "POST" }); toast(`Saved ${b.name}`); } finally { viewSettings(); }
  };
  $$("[data-restore]").forEach((b) => b.onclick = () => restoreBackup(b.dataset.restore));
  $("#b-file").onchange = async (e) => {
    const fd = new FormData(); fd.append("file", e.target.files[0]);
    const r = await fetch("/api/backups/upload", { method: "POST", body: fd });
    const j = await r.json();
    if (!r.ok) { toast(j.detail || "Upload failed"); return; }
    restoreBackup(j.name);
  };
}

async function restoreBackup(name) {
  if (!confirm(`Restore ${name}? This replaces the jobs, answers, settings and CVs here now. A copy of the current database is kept first.`)) return;
  const msg = $("#b-msg");
  try {
    const r = await helper("/restore", { name });
    if (!r.ok) throw new Error(r.error);
    msg.textContent = "Restoring… the dashboard restarts in about a minute.";
  } catch (e) {
    msg.innerHTML = `The helper isn't running, so restore from Terminal instead, in the job-copilot folder:<br><code>./jc restore "${esc(name)}"</code> (the file is in your backups folder).`;
  }
}

// ------------------------------------------------------------ run bar
let HELPER_URL = "http://127.0.0.1:3299";
let runTimer;
async function helper(path, body) {
  const r = await fetch(HELPER_URL + path, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}

async function pollRun() {
  clearTimeout(runTimer);
  const bar = $("#runbar");
  const sum = await api("/summary").catch(() => ({}));
  if (sum.helper_url) HELPER_URL = sum.helper_url;
  let h = null;
  try { h = await helper("/status"); } catch {}
  const last = sum.last_run;
  const hours = last ? (Date.now() - new Date(last.started_at).getTime()) / 36e5 : Infinity;
  bar.className = "runbar";
  if (h && h.restore && !h.restore.done && !h.restore.error) {
    bar.classList.add("live");
    bar.innerHTML = `<span class="dot"></span><b>Restoring a backup</b><span>${esc(h.restore.messages.slice(-1)[0] || "")}</span>`;
    runTimer = setTimeout(pollRun, 3000); return;
  }
  // Live progress from Claude Code process OR a Cursor/MCP run recorded in the dashboard.
  if ((h && h.running) || sum.current_run) {
    bar.classList.add("live");
    const step = sum.current_run && sum.current_run.step;
    const viaCursor = !(h && h.running) && sum.current_run;
    bar.innerHTML = `<span class="dot"></span><b>Run in progress</b><span>${esc(step || (viaCursor ? "Cursor is running…" : "Starting…"))}</span>
      <span class="faint">started ${ago((h && h.started) || (sum.current_run && sum.current_run.started_at))}</span>
      <span class="grow"></span>${h && h.running ? `<button class="small" id="run-stop">Stop</button>` : ""}`;
    const stop = $("#run-stop");
    if (stop) stop.onclick = async () => { if (confirm("Stop this run? Anything already saved stays.")) { await helper("/stop", {}); pollRun(); } };
    runTimer = setTimeout(pollRun, 5000);
    return;
  }
  if (h && h.cursor_pending) {
    bar.classList.add("nudge");
    bar.innerHTML = `<span class="dot"></span><b>Waiting for Cursor</b>
      <span>In Cursor chat, say: <b>Run the Job Copilot now</b></span>
      <span class="grow"></span><button class="small" id="run-cancel">Cancel</button>`;
    $("#run-cancel").onclick = async () => { await helper("/stop", {}); pollRun(); };
    runTimer = setTimeout(pollRun, 5000);
    return;
  }
  const sched = h && h.schedule && h.schedule.enabled ? ` · scheduled ${h.schedule.times.join(" and ")}` : "";
  const failed = h && h.last_exit && h.last_exit !== 0 ? ` · last run stopped early (see Settings → Runs)` : "";
  const lookbackChips = `
    <span class="small muted">Search:</span>
    <span class="lookback" id="lookback-chips">
      ${[[2, "2 days"], [7, "Week"], [30, "Month"]].map(([d, label]) =>
        `<button type="button" class="chip-btn" data-days="${d}">${label}</button>`).join("")}
    </span>`;
  if (!h) {
    bar.innerHTML = `<span class="dot"></span><span>${last ? `Last run ${ago(last.started_at)}` : "No runs yet"}.</span>
      <span class="grow"></span><span class="small">Run now needs the helper: start Job Copilot with <b>Start Job Copilot</b> or <code>./jc start</code>.</span>`;
  } else {
    const via = h.claude_installed ? "" : " · via Cursor";
    if (hours > 12) bar.classList.add("nudge");
    bar.innerHTML = `<span class="dot"></span><span>${last ? `Last run ${ago(last.started_at)}` : "No runs yet"}${sched}${failed}${via}</span>
      ${lookbackChips}
      ${hours > 12 ? `<b>${last ? "It's been a while: run now?" : "Ready for your first run?"}</b>` : ""}
      <span class="grow"></span><button class="primary small" id="run-now">Run now</button>`;
    wireLookbackChips();
    $("#run-now").onclick = async () => {
      const r = await helper("/run", { kind: "manual" });
      if (!r.ok) { toast(r.error, true); return; }
      if (r.mode === "cursor") {
        try { await navigator.clipboard.writeText(r.prompt || "Run the Job Copilot now"); } catch {}
        toast("Ask Cursor in chat: Run the Job Copilot now (prompt copied)");
      } else {
        toast("Run started");
      }
      pollRun();
    };
  }
  runTimer = setTimeout(pollRun, 30000);
}

async function wireLookbackChips() {
  let current = 7;
  try {
    const s = await api("/settings");
    current = Number(s.run_lookback_days || s.first_run_lookback_days || 7);
  } catch {}
  $$("#lookback-chips .chip-btn").forEach((btn) => {
    const d = Number(btn.dataset.days);
    btn.classList.toggle("on", d === current);
    btn.onclick = async () => {
      try {
        await api("/settings", { method: "PUT", body: { run_lookback_days: d, first_run_lookback_days: d } });
        $$("#lookback-chips .chip-btn").forEach((b) => b.classList.toggle("on", Number(b.dataset.days) === d));
        toast(`Search lookback: ${d === 2 ? "2 days" : d === 7 ? "past week" : "past month"}`);
      } catch { /* toasted */ }
    };
  });
}

// ------------------------------------------------------------ boot
(async () => {
  MASTERS = await api("/masters").catch(() => []);
  route();
  pollRun();
})();

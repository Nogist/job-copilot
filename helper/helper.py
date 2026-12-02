"""Job Copilot helper: runs on your computer (not in Docker) so the dashboard can start Claude.

Listens on 127.0.0.1 only. The dashboard page calls it to:
  - start a background Claude Code run ("Run now") and stop it
  - run the optional twice-daily schedule
  - restore a backup (needs Docker on this computer)

Standard library only. Started and stopped by ./jc start / ./jc stop.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
sys.path.insert(0, str(REPO))
from copilot import backup as bk  # noqa: E402  (stdlib-only module)


def load_env() -> dict:
    env = {}
    f = REPO / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env()
DATA = Path(ENV.get("JC_DATA_DIR") or REPO.parent).expanduser()
JC_PORT = int(ENV.get("JC_PORT", 3200))
PORT = int(ENV.get("HELPER_PORT", 3299))
LOGS = DATA / "copilot-data" / "logs"
ALLOWED_ORIGINS = {f"http://localhost:{JC_PORT}", f"http://127.0.0.1:{JC_PORT}"}

# Tools a background run may use without asking. Everything else (shell, file edits) is denied.
ALLOWED_TOOLS = ["ToolSearch", "mcp__job-copilot", "mcp__resume-matcher", "mcp__claude_ai_apify", "mcp__claude_ai_Firecrawl"]
PROMPT = (
    "Run the Job Copilot now (run kind: {kind}). Call get_run_context and follow its playbook "
    "exactly. Search every enabled source since `since` (honor run_lookback_days). For Wellfound, "
    "paginate role pages (/role/… and /role/r/…) — do not stop at a few hits. Tailor with Resume "
    "Matcher **agent mode** (get_resume master → add_job → rewrite resume_data for the JD → "
    "tailor_and_verify → export PDF → save_tailoring). Do NOT use Anthropic /improve unless the "
    "owner asks. Never submit applications. Finish with finish_run."
)
CURSOR_PROMPT = (
    "Run the Job Copilot now (run kind: {kind}). Use job-copilot, resume-matcher, Apify and "
    "Firecrawl MCP tools. Call get_run_context and follow its playbook. Search all enabled sources "
    "since `since` (run_lookback_days). Paginate Wellfound role indexes. Tailor via Resume Matcher "
    "agent mode (master rewrite + tailor_and_verify) matching high-quality RM UI tailors — not a "
    "thin keyword paste, not Anthropic /improve unless asked. Never submit. Finish with finish_run."
)

state = {"proc": None, "kind": None, "started": None, "log": None, "last_exit": None,
         "last_finished": None, "restore": None, "last_sched": None, "cursor_pending": None}
lock = threading.Lock()
CURSOR_REQ = (DATA / "copilot-data" / "cursor-run-request.json")


def claude_bin() -> str | None:
    home = Path.home()
    for c in (shutil.which("claude"), str(home / ".local/bin/claude"), str(home / ".local/bin/claude.exe"),
              "/usr/local/bin/claude", "/opt/homebrew/bin/claude"):
        if c and Path(c).exists():
            return c
    return None


def _write_cursor_request(kind: str) -> dict:
    """Queue a run for Cursor when Claude Code isn't installed."""
    req = {
        "kind": kind,
        "requested_at": datetime.now().isoformat(timespec="seconds"),
        "prompt": CURSOR_PROMPT.format(kind=kind),
    }
    CURSOR_REQ.parent.mkdir(parents=True, exist_ok=True)
    CURSOR_REQ.write_text(json.dumps(req, indent=2), encoding="utf-8")
    state["cursor_pending"] = req
    state.update(kind=kind, started=req["requested_at"], log=None, proc=None)
    return {"ok": True, "mode": "cursor", "prompt": req["prompt"]}


def clear_cursor_pending() -> None:
    state["cursor_pending"] = None
    try:
        CURSOR_REQ.unlink(missing_ok=True)
    except TypeError:
        if CURSOR_REQ.exists():
            CURSOR_REQ.unlink()


def start_run(kind: str) -> dict:
    with lock:
        if state["proc"] and state["proc"].poll() is None:
            return {"ok": False, "error": "A run is already in progress."}
        exe = claude_bin()
        if not exe:
            return _write_cursor_request(kind)
        clear_cursor_pending()
        LOGS.mkdir(parents=True, exist_ok=True)
        log = LOGS / f"run-{datetime.now():%Y%m%d-%H%M%S}.log"
        cmd = [exe, "-p", PROMPT.format(kind=kind), "--allowedTools", *ALLOWED_TOOLS,
               "--disallowedTools", "Bash", "Edit", "Write", "NotebookEdit"]
        fh = log.open("w", encoding="utf-8")
        fh.write(f"$ claude -p ... (kind={kind}) started {datetime.now():%Y-%m-%d %H:%M}\n\n")
        fh.flush()
        # Own process group, so Stop ends Claude and everything it started.
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
                 if WINDOWS else {"start_new_session": True})
        state.update(proc=subprocess.Popen(cmd, cwd=REPO, stdout=fh, stderr=subprocess.STDOUT,
                                           stdin=subprocess.DEVNULL, **group),
                     kind=kind, started=datetime.now().isoformat(timespec="seconds"), log=str(log))
        threading.Thread(target=_wait, args=(state["proc"], fh), daemon=True).start()
        return {"ok": True, "mode": "claude", "log": log.name}


def _wait(proc, fh) -> None:
    code = proc.wait()
    fh.close()
    with lock:
        state.update(last_exit=code, last_finished=datetime.now().isoformat(timespec="seconds"))


def stop_run() -> dict:
    with lock:
        if state.get("cursor_pending") and (not state["proc"] or state["proc"].poll() is not None):
            clear_cursor_pending()
            return {"ok": True, "mode": "cursor"}
        p = state["proc"]
        if not p or p.poll() is not None:
            return {"ok": False, "error": "No run in progress."}
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(p.pid, signal.SIGTERM)
        return {"ok": True}


def tail(path: str | None, n: int = 25) -> str:
    if not path or not Path(path).exists():
        return ""
    return "\n".join(Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-n:])


def dashboard_settings() -> dict:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{JC_PORT}/api/settings", timeout=5) as r:
            return json.load(r)
    except Exception:
        return {}


def scheduler() -> None:
    while True:
        time.sleep(30)
        s = dashboard_settings()
        if not s.get("schedule_enabled"):
            continue
        hm = datetime.now().strftime("%H:%M")
        key = datetime.now().strftime("%Y-%m-%d ") + hm
        if hm in (s.get("run_times") or []) and state["last_sched"] != key:
            state["last_sched"] = key
            start_run("scheduled")


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=REPO, check=True, capture_output=True,
                   **({"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}))


def do_restore(name: str) -> None:
    msgs = state["restore"]["messages"]
    try:
        z = DATA / "copilot-data" / "backups" / Path(name).name
        msgs.append("Stopping Job Copilot and Resume Matcher…")
        compose("stop")
        bk.restore(z, DATA, rm_volume=ENV.get("RM_VOLUME", "resume-data"), log=msgs.append)
        msgs.append("Starting again…")
        compose("up", "-d")
        msgs.append("Restore finished. Reload the page.")
        state["restore"]["done"] = True
    except Exception as e:  # noqa: BLE001
        msgs.append(f"Restore failed: {e}")
        state["restore"]["error"] = str(e)
        try:
            compose("up", "-d")
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        origin = self.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or origin in ALLOWED_ORIGINS

    def do_OPTIONS(self):  # noqa: N802
        self._send(204 if self._allowed() else 403, {})

    def do_GET(self):  # noqa: N802
        if not self._allowed():
            return self._send(403, {"error": "forbidden"})
        if self.path == "/status":
            p = state["proc"]
            running = bool(p and p.poll() is None)
            s = dashboard_settings()
            # Drop a stale Cursor request once the dashboard has an active MCP run.
            pending = state.get("cursor_pending")
            if pending:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{JC_PORT}/api/summary", timeout=2) as r:
                        summary = json.load(r)
                    if summary.get("current_run"):
                        clear_cursor_pending()
                        pending = None
                except Exception:
                    pass
            elif CURSOR_REQ.exists() and not pending:
                try:
                    pending = json.loads(CURSOR_REQ.read_text(encoding="utf-8"))
                    state["cursor_pending"] = pending
                except Exception:
                    pending = None
            return self._send(200, {
                "running": running, "kind": state["kind"], "started": state["started"],
                "last_exit": state["last_exit"], "last_finished": state["last_finished"],
                "log_tail": tail(state["log"]), "claude_installed": bool(claude_bin()),
                "cursor_pending": pending,
                "schedule": {"enabled": bool(s.get("schedule_enabled")), "times": s.get("run_times", [])},
                "restore": state["restore"]})
        self._send(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if not self._allowed():
            return self._send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        if self.path == "/run":
            return self._send(200, start_run(body.get("kind", "manual")))
        if self.path == "/stop":
            return self._send(200, stop_run())
        if self.path == "/restore":
            if state["proc"] and state["proc"].poll() is None:
                return self._send(200, {"ok": False, "error": "Stop the run in progress first."})
            state["restore"] = {"name": body.get("name"), "messages": [], "done": False, "error": None}
            threading.Thread(target=do_restore, args=(body.get("name", ""),), daemon=True).start()
            return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def log_message(self, *args):  # keep the terminal quiet
        pass


def main() -> None:
    threading.Thread(target=scheduler, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Job Copilot helper on http://127.0.0.1:{PORT} (data: {DATA})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

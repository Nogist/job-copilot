"""Call a job-copilot MCP tool via docker exec (Cursor workaround when MCP isn't loaded)."""
from __future__ import annotations

import json
import subprocess
import sys

DOCKER = r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"


def call(tool: str, args: dict | None = None) -> object:
    payload = json.dumps(args or {})
    # Run call.py inside the container where JC_DATA_DIR=/data is set.
    cmd = [
        DOCKER, "exec", "-i", "job-copilot",
        "python", "-m", "copilot.call", tool, payload,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"call {tool} failed ({r.returncode}): {r.stderr or r.stdout}")
    out = r.stdout.strip()
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


if __name__ == "__main__":
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(call(tool, args), indent=2, ensure_ascii=False, default=str))

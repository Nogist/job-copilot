"""Backup and restore. Standard library only, so the host helper can run it outside Docker.

A backup is one zip:
    manifest.json
    copilot/copilot.db           the dashboard database
    files/masters/... etc.       every master CV file, at its path inside the data folder
    files/applications/...       tailored CVs, cover letters, answers
    resume-matcher/resume_matcher.db   Resume Matcher's database (structured and tailored CVs)
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

FORMAT = 1
RM_DB = "resume_matcher.db"


def _sqlite_copy(src: Path, dest: Path) -> None:
    """Consistent copy of a live SQLite database (WAL included)."""
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True) if not src.with_suffix(src.suffix + "-wal").exists() \
        else sqlite3.connect(src)
    d = sqlite3.connect(dest)
    with d:
        s.backup(d)
    s.close()
    d.close()


def make_backup(data_root: Path, rm_data: Path | None, out_dir: Path) -> Path:
    data_root, out_dir = Path(data_root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    out = out_dir / f"job-copilot-backup-{stamp}.zip"
    db_path = data_root / "copilot-data" / "copilot.db"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        _sqlite_copy(db_path, tmp / "copilot.db")
        con = sqlite3.connect(tmp / "copilot.db")
        master_files = [r[0] for r in con.execute("SELECT file_path FROM masters")]
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("jobs", "masters", "searches", "answers", "runs")}
        con.close()
        rm_included = False
        if rm_data and (Path(rm_data) / RM_DB).exists():
            _sqlite_copy(Path(rm_data) / RM_DB, tmp / RM_DB)
            rm_included = True
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp / "copilot.db", "copilot/copilot.db")
            if rm_included:
                z.write(tmp / RM_DB, f"resume-matcher/{RM_DB}")
            added = set()
            for rel in master_files:
                p = data_root / rel
                if p.is_file() and rel not in added:
                    z.write(p, f"files/{rel}")
                    added.add(rel)
            for folder in ("masters", "applications"):
                base = data_root / folder
                for p in sorted(base.rglob("*")) if base.exists() else []:
                    rel = p.relative_to(data_root).as_posix()
                    if p.is_file() and rel not in added and p.name != ".DS_Store":
                        z.write(p, f"files/{rel}")
                        added.add(rel)
            z.writestr("manifest.json", json.dumps({
                "format": FORMAT, "created": datetime.now().isoformat(timespec="seconds"),
                "counts": counts, "files": len(added), "resume_matcher": rm_included}, indent=2))
    return out


def read_manifest(zip_path: Path) -> dict:
    with zipfile.ZipFile(zip_path) as z:
        return json.loads(z.read("manifest.json"))


def restore(zip_path: Path, data_root: Path, rm_volume: str = "resume-data",
            rm_image: str = "ghcr.io/srbhr/resume-matcher:1.4.0", log=print) -> dict:
    """Restore into data_root and the Resume Matcher volume. Stop both containers first."""
    zip_path, data_root = Path(zip_path), Path(data_root)
    manifest = read_manifest(zip_path)
    if manifest.get("format") != FORMAT:
        raise ValueError(f"Unsupported backup format: {manifest.get('format')}")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(zip_path) as z:
        tmp = Path(tmp)
        z.extractall(tmp)
        dest_db = data_root / "copilot-data" / "copilot.db"
        dest_db.parent.mkdir(parents=True, exist_ok=True)
        if dest_db.exists():
            keep = dest_db.with_name(f"copilot.before-restore-{datetime.now():%Y%m%d-%H%M%S}.db")
            shutil.copy2(dest_db, keep)
            log(f"Previous database kept as {keep.name}")
        for extra in ("-wal", "-shm"):
            Path(str(dest_db) + extra).unlink(missing_ok=True)
        shutil.copy2(tmp / "copilot" / "copilot.db", dest_db)
        log("Restored the dashboard database")
        files = tmp / "files"
        n = 0
        for p in files.rglob("*") if files.exists() else []:
            if p.is_file():
                target = data_root / p.relative_to(files)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, target)
                n += 1
        log(f"Restored {n} files (master CVs and applications)")
        rm_db = tmp / "resume-matcher" / RM_DB
        if rm_db.exists():
            # Piped in through stdin, so no folder has to be shared with Docker (Colima only shares $HOME).
            cmd = ["docker", "run", "--rm", "-i", "--user", "root", "--entrypoint", "sh",
                   "-v", f"{rm_volume}:/rm", rm_image, "-c",
                   f"rm -f /rm/{RM_DB} /rm/{RM_DB}-wal /rm/{RM_DB}-shm && cat > /rm/{RM_DB} "
                   f"&& chown $(stat -c %u:%g /rm) /rm/{RM_DB}"]
            with rm_db.open("rb") as fh:
                r = subprocess.run(cmd, stdin=fh, capture_output=True,
                                   **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
            if r.returncode:
                raise RuntimeError(f"Couldn't restore Resume Matcher's data: {r.stderr.decode()[-300:]}")
            log("Restored Resume Matcher's data")
    return manifest

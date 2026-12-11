"""Recent files tile — macOS, via Spotlight.

daily-hub read %APPDATA%/Microsoft/Windows/Recent and resolved .lnk shortcuts.
The macOS equivalent is Spotlight: mdfind can answer "documents I touched
recently" directly, which is both simpler and faster than walking directories.

On "shared with me": files other people shared in OneDrive or SharePoint only
exist in the cloud until they're synced locally, so Spotlight can't see them.
Covering those needs Graph Files.Read on an account whose tenant will consent —
worth adding for your personal Microsoft account, blocked on the work tenants
for the same consent reason as Teams.
"""

import asyncio
import logging
import os
import subprocess
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import load_accounts, save_accounts

router = APIRouter(prefix="/api/files", tags=["files"])
logger = logging.getLogger("hub")

_DOC_EXTS = {
    ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf", ".pages",
    ".numbers", ".key", ".md", ".txt", ".csv", ".rtf",
}

# Spotlight indexes plenty we never want in a "recent work" list.
_EXCLUDE_PARTS = (
    "/library/", "/.", "/node_modules/", "/caches/", "/application support/",
    "/containers/", "/.git/", "/venv/", "/site-packages/", "/dist/", "/build/",
)

_BADGE = {
    ".docx": ("W", "#2b579a"), ".doc": ("W", "#2b579a"),
    ".xlsx": ("X", "#217346"), ".xls": ("X", "#217346"),
    ".pptx": ("P", "#d24726"), ".ppt": ("P", "#d24726"),
    ".pdf": ("PDF", "#b30b00"), ".pages": ("Pg", "#ff9500"),
    ".numbers": ("Nm", "#34c759"), ".key": ("Ky", "#ffcc00"),
    ".md": ("MD", "#6b7280"), ".txt": ("TXT", "#6b7280"),
    ".csv": ("CSV", "#217346"), ".rtf": ("RTF", "#6b7280"),
}


def _spotlight(days: int = 21) -> list[str]:
    home = os.path.expanduser("~")
    query = f"kMDItemContentModificationDate >= $time.today(-{days})"
    try:
        result = subprocess.run(
            ["mdfind", "-onlyin", home, query],
            capture_output=True, text=True, timeout=25,
        )
    except subprocess.TimeoutExpired:
        logger.warning("[files] mdfind timed out")
        return []
    except FileNotFoundError:
        raise HTTPException(status_code=501,
                            detail="mdfind not available — is this macOS?")
    if result.returncode != 0:
        return []
    return [p for p in (result.stdout or "").splitlines() if p]


def _file_prefs() -> dict:
    """Hidden files and folder exclusions live in accounts.json, so they're
    durable and survive clearing the browser."""
    prefs = load_accounts().get("files", {}) or {}
    prefs.setdefault("hidden", [])
    prefs.setdefault("exclude", [])
    return prefs


@router.get("/hidden")
async def hidden():
    prefs = _file_prefs()
    return {"hidden": prefs["hidden"], "exclude": prefs["exclude"]}


class PathRequest(BaseModel):
    path: str


@router.post("/hide")
async def hide(req: PathRequest):
    """Hide one file from the tile."""
    data = load_accounts()
    prefs = data.setdefault("files", {})
    hidden = prefs.setdefault("hidden", [])
    prefs.setdefault("exclude", [])
    if req.path not in hidden:
        hidden.append(req.path)
        save_accounts(data)
    return {"hidden": hidden}


@router.post("/unhide")
async def unhide(req: PathRequest):
    data = load_accounts()
    prefs = data.setdefault("files", {})
    prefs["hidden"] = [h for h in prefs.get("hidden", []) if h != req.path]
    prefs.setdefault("exclude", [])
    save_accounts(data)
    return {"hidden": prefs["hidden"]}


@router.post("/unhide-all")
async def unhide_all():
    data = load_accounts()
    prefs = data.setdefault("files", {})
    prefs["hidden"] = []
    prefs.setdefault("exclude", [])
    save_accounts(data)
    return {"hidden": []}


@router.post("/exclude")
async def exclude(req: PathRequest):
    """Exclude a whole folder (matched as a path fragment, case-insensitive).

    This is the one to use for a client project or anything personal — it keeps
    out everything under that path, including files created later.
    """
    data = load_accounts()
    prefs = data.setdefault("files", {})
    rules = prefs.setdefault("exclude", [])
    prefs.setdefault("hidden", [])
    fragment = req.path.strip()
    if fragment and fragment not in rules:
        rules.append(fragment)
        save_accounts(data)
    return {"exclude": rules}


@router.post("/unexclude")
async def unexclude(req: PathRequest):
    data = load_accounts()
    prefs = data.setdefault("files", {})
    prefs["exclude"] = [r for r in prefs.get("exclude", []) if r != req.path]
    prefs.setdefault("hidden", [])
    save_accounts(data)
    return {"exclude": prefs["exclude"]}


@router.get("/recent")
async def recent(limit: int = 20, days: int = 21):
    paths = await asyncio.to_thread(_spotlight, days)
    prefs = _file_prefs()
    hidden = set(prefs["hidden"])
    rules = [r.lower() for r in prefs["exclude"] if r.strip()]

    rows = []
    skipped = 0
    for path in paths:
        lower = path.lower()
        if any(part in lower for part in _EXCLUDE_PARTS):
            continue
        if path in hidden:
            skipped += 1
            continue
        if any(rule in lower for rule in rules):
            skipped += 1
            continue
        ext = os.path.splitext(lower)[1]
        if ext not in _DOC_EXTS:
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        badge, color = _BADGE.get(ext, ("?", "#6b7280"))
        rows.append({
            "path": path,
            "name": os.path.basename(path),
            "folder": os.path.basename(os.path.dirname(path)),
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "mtime": stat.st_mtime,
            "badge": badge,
            "color": color,
        })

    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return {"files": rows[:limit], "skipped": skipped}

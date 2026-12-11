"""Shortcuts tile backend — macOS.

Replaces daily-hub's PowerShell equivalents:
  os.startfile(path)                      ->  open(1)
  System.Windows.Forms.OpenFileDialog     ->  osascript "choose file"
  wt.exe new-tab                          ->  open -a Terminal
"""

import asyncio
import logging
import os
import re
import subprocess

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/launcher", tags=["launcher"])
logger = logging.getLogger("hub")

_URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.I)

# AppleScript for a native file picker, scoped to apps and documents.
_CHOOSE_FILE = '''
set theFile to choose file with prompt "Pick an app or file to add as a shortcut" ¬
    of type {"app", "sh", "command", "txt", "pdf", "docx", "xlsx", "pptx"} ¬
    without invisibles
POSIX path of theFile
'''


@router.post("/browse")
async def browse():
    """Show a native Open dialog and return the chosen POSIX path."""
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["osascript", "-e", _CHOOSE_FILE],
            capture_output=True, text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="the dialog timed out")
    except FileNotFoundError:
        raise HTTPException(status_code=501,
                            detail="osascript not available — is this macOS?")

    if result.returncode != 0:
        # User cancelling the dialog is a -128, not an error worth surfacing.
        if "-128" in (result.stderr or ""):
            return {"cancelled": True}
        raise HTTPException(status_code=502, detail=(result.stderr or "").strip())

    path = (result.stdout or "").strip()
    if not path:
        return {"cancelled": True}
    return {"path": path, "label": os.path.basename(path.rstrip("/")).removesuffix(".app")}


class PathRequest(BaseModel):
    path: str


@router.post("/open")
async def open_path(req: PathRequest):
    """Open an app, file, folder, or URL with its default handler."""
    path = req.path.strip()
    if not path:
        raise HTTPException(status_code=400, detail="path is required")

    if _URL_RE.match(path):
        args = ["open", path]
    else:
        expanded = os.path.expanduser(path)
        if not os.path.exists(expanded):
            raise HTTPException(status_code=404, detail=f"not found: {path}")
        args = ["open", expanded]

    try:
        result = await asyncio.to_thread(
            subprocess.run, args, capture_output=True, text=True, timeout=20
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="open timed out")
    except FileNotFoundError:
        raise HTTPException(status_code=501, detail="`open` not available — is this macOS?")

    if result.returncode != 0:
        raise HTTPException(status_code=502, detail=(result.stderr or "").strip())
    return {"ok": True}


@router.post("/reveal")
async def reveal(req: PathRequest):
    """Reveal a file in Finder (daily-hub's 'reveal in Explorer')."""
    expanded = os.path.expanduser(req.path.strip())
    if not os.path.exists(expanded):
        raise HTTPException(status_code=404, detail="not found")
    try:
        await asyncio.to_thread(
            subprocess.run, ["open", "-R", expanded],
            capture_output=True, text=True, timeout=20,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}

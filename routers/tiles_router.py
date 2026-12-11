"""Tile catalog + account management."""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agents import registry
from agents.mail_agent import all_snapshots
from config import load_accounts, save_accounts

router = APIRouter(prefix="/api/tiles", tags=["tiles"])
logger = logging.getLogger("hub")


@router.get("/catalog")
async def get_catalog():
    """Every tile instance the front end can place, plus live health per mailbox."""
    snaps = all_snapshots()
    tiles = registry.catalog()
    for t in tiles:
        if t["type"] == "mail":
            s = snaps.get(t["config"]["account_id"], {})
            t["status"] = {"ok": s.get("ok", False),
                           "detail": s.get("detail", "not polled yet"),
                           "unread": s.get("unread", 0)}
    return {"tiles": tiles}


class ShortcutRequest(BaseModel):
    label: str
    path: str
    icon: str = ""


@router.get("/shortcuts")
async def get_shortcuts():
    return {"shortcuts": load_accounts().get("shortcuts", [])}


@router.post("/shortcuts")
async def add_shortcut(req: ShortcutRequest):
    if not req.path.strip():
        raise HTTPException(status_code=400, detail="path is required")
    data = load_accounts()
    shortcuts = data.setdefault("shortcuts", [])
    if any(s.get("path") == req.path for s in shortcuts):
        raise HTTPException(status_code=409, detail="that shortcut is already there")
    shortcuts.append({"label": req.label or req.path.rstrip("/").split("/")[-1],
                      "path": req.path, "icon": req.icon})
    save_accounts(data)
    return {"shortcuts": shortcuts}


@router.delete("/shortcuts")
async def remove_shortcut(path: str):
    data = load_accounts()
    shortcuts = data.setdefault("shortcuts", [])
    data["shortcuts"] = [s for s in shortcuts if s.get("path") != path]
    save_accounts(data)
    return {"shortcuts": data["shortcuts"]}

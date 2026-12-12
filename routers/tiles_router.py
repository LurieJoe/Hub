"""Tile catalog + account management."""

import logging
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agents import mail_agent, registry
from agents.mail_agent import all_snapshots
from config import load_accounts, save_accounts
from credentials import KEYCHAIN_SERVICE, store_secret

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


# --- mail accounts -------------------------------------------------------
# These exist so adding a mailbox never means hand-editing accounts.json.


def _slug(text: str) -> str:
    """A safe account id. Ids end up in URL paths and Keychain entries, so keep
    them to lowercase words and dashes rather than whatever the label says."""
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return base or "mailbox"


class NewMailAccount(BaseModel):
    label: str
    address: str
    provider: str = "imap"
    # IMAP
    imap_host: str = ""
    smtp_host: str = ""
    username: str = ""
    password: str = ""
    trash_folder: str = "Trash"
    # Graph
    client_id: str = ""
    tenant: str = "consumers"
    scopes: str = "full"
    accent: str = ""


@router.post("/accounts/mail")
async def add_mail_account(req: NewMailAccount):
    if not req.address.strip():
        raise HTTPException(status_code=400, detail="An email address is required")

    data = load_accounts()
    existing = {a.get("id") for a in data.get("mail", [])}

    account_id = _slug(req.label or req.address.split("@")[0])
    base, n = account_id, 2
    while account_id in existing:
        account_id = f"{base}-{n}"
        n += 1

    if req.provider == "imap":
        if not req.imap_host.strip():
            raise HTTPException(status_code=400, detail="An IMAP host is required")
        if not req.password:
            raise HTTPException(status_code=400,
                                detail="A password or app password is required")
        if not store_secret(account_id, req.password):
            raise HTTPException(
                status_code=500,
                detail="Could not write the password to your Keychain. Add it manually: "
                       f'security add-generic-password -s "{KEYCHAIN_SERVICE}" '
                       f'-a "{account_id}" -w')
        account = {
            "id": account_id,
            "label": req.label.strip() or req.address,
            "address": req.address.strip(),
            "provider": "imap",
            "imap_host": req.imap_host.strip(),
            "imap_port": 993,
            "smtp_host": req.smtp_host.strip() or req.imap_host.replace("imap", "smtp"),
            "smtp_port": 587,
            "username": req.username.strip() or req.address.strip(),
            "secret_ref": account_id,
            "trash_folder": req.trash_folder or "Trash",
            "ai_mode": "off",
        }
    elif req.provider == "graph":
        client_id = req.client_id.strip()
        if not client_id:
            raise HTTPException(status_code=400,
                                detail="An Azure application (client) ID is required")
        if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", client_id):
            raise HTTPException(
                status_code=400,
                detail="That doesn't look like a client ID. It's a GUID from your "
                       "Azure app registration (like 11111111-2222-3333-4444-"
                       "555555555555), not a domain name. The domain goes in Tenant.")
        account = {
            "id": account_id,
            "label": req.label.strip() or req.address,
            "address": req.address.strip(),
            "provider": "graph",
            "tenant": req.tenant.strip() or "consumers",
            "client_id": client_id,
            "scopes": req.scopes if req.scopes in {"full", "read_only"} else "full",
            "ai_mode": "off",
        }
    else:
        raise HTTPException(status_code=400, detail=f"Unknown provider '{req.provider}'")

    if req.accent:
        account["accent"] = req.accent

    data.setdefault("mail", []).append(account)
    save_accounts(data)
    registry.invalidate_providers()
    mail_agent.add_account(account_id)

    logger.info("[accounts] added mail account %s (%s)", account_id, req.provider)
    return {"account_id": account_id, "instance_id": f"mail:{account_id}",
            "label": account["label"], "provider": account["provider"]}


@router.delete("/accounts/mail/{account_id}")
async def remove_mail_account(account_id: str):
    """Forget an account. The Keychain entry is left alone — removing a password
    should be a deliberate act, and `security delete-generic-password` does it."""
    data = load_accounts()
    before = len(data.get("mail", []))
    data["mail"] = [a for a in data.get("mail", []) if a.get("id") != account_id]
    if len(data["mail"]) == before:
        raise HTTPException(status_code=404, detail=f"No mail account '{account_id}'")

    save_accounts(data)
    registry.invalidate_providers()
    mail_agent.remove_account(account_id)
    return {"ok": True, "instance_id": f"mail:{account_id}"}

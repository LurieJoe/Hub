"""Per-account mail operations. Account id is always in the path, so the same
endpoints serve every mailbox tile."""

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agents import mail_agent, registry
from agents.ai_drafts import set_ai_mode

router = APIRouter(prefix="/api/mail", tags=["mail"])
logger = logging.getLogger("hub")


def _provider(account_id: str):
    try:
        return registry.get_provider(account_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{account_id}/folders")
async def folders(account_id: str):
    """Selectable folders for the account. Cached briefly — folder lists are
    stable and an IMAP LIST on every tile interaction is wasteful."""
    provider = _provider(account_id)
    if "folders" not in getattr(provider, "capabilities", set()):
        return {"folders": []}
    try:
        items = await asyncio.to_thread(_cached_folders, account_id, provider)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"folders": items}


_folder_cache: dict[str, tuple[float, list[dict]]] = {}
_FOLDER_TTL = 300


def _cached_folders(account_id: str, provider) -> list[dict]:
    hit = _folder_cache.get(account_id)
    if hit and (time.time() - hit[0]) < _FOLDER_TTL:
        return hit[1]
    items = provider.list_folders()
    _folder_cache[account_id] = (time.time(), items)
    return items


@router.get("/{account_id}/messages")
async def messages(account_id: str, folder: str | None = None):
    if folder:
        # A non-default folder isn't on the poll loop, so read it directly.
        provider = _provider(account_id)
        try:
            msgs = await asyncio.to_thread(
                provider.list_messages, 25, False, folder)
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))
        return {"messages": [m.to_dict() for m in msgs],
                "unread": sum(1 for m in msgs if m.unread),
                "ok": True, "detail": "connected", "folder": folder}
    return mail_agent.snapshot(account_id)


@router.post("/{account_id}/refresh")
async def refresh(account_id: str):
    _provider(account_id)
    return await mail_agent.refresh(account_id)


@router.get("/{account_id}/messages/{message_id}/content")
async def content(account_id: str, message_id: str, folder: str | None = None):
    """What the reader shows: sanitized HTML when there is any, plus text."""
    provider = _provider(account_id)
    try:
        return await asyncio.to_thread(provider.get_content, message_id, folder)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/{account_id}/messages/{message_id}/body")
async def body(account_id: str, message_id: str, folder: str | None = None):
    provider = _provider(account_id)
    try:
        text = await asyncio.to_thread(provider.get_body, message_id, folder)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"body": text}


@router.post("/{account_id}/messages/{message_id}/read")
async def mark_read(account_id: str, message_id: str, folder: str | None = None):
    provider = _provider(account_id)
    try:
        await asyncio.to_thread(provider.mark_read, message_id, folder)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    await mail_agent.refresh(account_id)
    return {"ok": True}


class MoveRequest(BaseModel):
    destination: str
    folder: str | None = None


@router.post("/{account_id}/messages/{message_id}/move")
async def move(account_id: str, message_id: str, req: MoveRequest):
    provider = _provider(account_id)
    if not req.destination:
        raise HTTPException(status_code=400, detail="destination is required")
    try:
        await asyncio.to_thread(provider.move, message_id, req.destination, req.folder)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    await mail_agent.refresh(account_id)
    return {"ok": True}


@router.delete("/{account_id}/messages/{message_id}")
async def delete(account_id: str, message_id: str, folder: str | None = None):
    provider = _provider(account_id)
    try:
        await asyncio.to_thread(provider.delete, message_id, folder)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    await mail_agent.refresh(account_id)
    return {"ok": True}


class SendRequest(BaseModel):
    to: list[str]
    subject: str = ""
    body: str
    in_reply_to: str | None = None


@router.post("/{account_id}/send")
async def send(account_id: str, req: SendRequest):
    provider = _provider(account_id)
    if not req.to:
        raise HTTPException(status_code=400, detail="at least one recipient is required")
    try:
        await asyncio.to_thread(provider.send, req.to, req.subject,
                                req.body, req.in_reply_to)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


class AiModeRequest(BaseModel):
    mode: str


@router.post("/{account_id}/ai-mode")
async def ai_mode(account_id: str, req: AiModeRequest):
    """off | draft | approval. There is no auto-send rung by design."""
    try:
        mode = set_ai_mode(account_id, req.mode)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    registry.invalidate_providers()
    return {"account_id": account_id, "ai_mode": mode}


@router.get("/{account_id}/signin")
async def signin(account_id: str):
    """Start a Graph device-code sign-in. IMAP accounts don't need this."""
    provider = _provider(account_id)
    if not hasattr(provider, "begin_device_flow"):
        raise HTTPException(status_code=400,
                            detail="this account uses IMAP — no sign-in needed")
    try:
        flow = await asyncio.to_thread(provider.begin_device_flow)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    asyncio.create_task(asyncio.to_thread(provider.complete_device_flow))
    return flow


@router.get("/{account_id}/status")
async def status(account_id: str):
    provider = _provider(account_id)
    ok, detail = await asyncio.to_thread(provider.check)
    return {"account_id": account_id, "ok": ok, "detail": detail}

"""AI draft review queue. The send endpoint here is the only path that sends an
AI-written reply, and it requires an explicit approved draft id."""

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agents import ai_drafts, mail_agent, registry

router = APIRouter(prefix="/api/drafts", tags=["drafts"])
logger = logging.getLogger("hub")


@router.get("")
async def list_drafts(pending_only: bool = True):
    return {"drafts": ai_drafts.list_drafts(pending_only=pending_only)}


class EditRequest(BaseModel):
    body: str


@router.patch("/{draft_id}")
async def edit_draft(draft_id: str, req: EditRequest):
    """Edit a draft before approving it — the common case, since AI gets tone
    right more often than it gets facts right."""
    draft = ai_drafts.update_draft(draft_id, body=req.body, edited=True)
    if not draft:
        raise HTTPException(status_code=404, detail="no such draft")
    return draft


@router.post("/{draft_id}/send")
async def send_draft(draft_id: str):
    draft = ai_drafts.get_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="no such draft")
    if draft.get("status") == "sent":
        raise HTTPException(status_code=409, detail="that draft was already sent")

    try:
        provider = registry.get_provider(draft["account_id"])
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    subject = draft.get("subject", "")
    if subject and not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    try:
        await asyncio.to_thread(
            provider.send, draft["to"], subject, draft["body"], draft["message_id"],
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"send failed: {e}")

    ai_drafts.update_draft(draft_id, status="sent")
    await mail_agent.refresh(draft["account_id"])
    logger.info("[drafts] sent %s for %s", draft_id, draft["account_id"])
    return {"ok": True, "draft_id": draft_id}


@router.post("/{draft_id}/discard")
async def discard_draft(draft_id: str):
    draft = ai_drafts.update_draft(draft_id, status="discarded")
    if not draft:
        raise HTTPException(status_code=404, detail="no such draft")
    return {"ok": True}

"""AI reply drafting, with an approval gate that nothing bypasses.

daily-hub's channel_autoreply had a four-rung trust ladder (off / dry-run /
approval / auto). That shape is kept, minus the top rung:

    off       — no AI involvement at all (the default for every account)
    draft     — write a draft, log it, don't queue it for sending
    approval  — write a draft and queue it; you review and click send

There is deliberately no "auto" rung. The send path requires a draft id that a
human approved through /api/drafts/{id}/send; no code path sends on its own. If
you later want unattended replies, that's a change you make on purpose, not a
config flag that was sitting there.

Drafting shells out to a CLI (the `claude` command by default, set by AI_CMD) so
there's no API key to manage and no per-message cost.
"""

import asyncio
import json
import logging
import shutil
import subprocess
import uuid
from datetime import datetime, timezone

from agents import bus
from config import STATE_DIR, load_accounts, settings
from providers.base import Message

logger = logging.getLogger("hub")

DRAFTS_FILE = STATE_DIR / "drafts.json"

_PROMPT = """You are drafting a reply on behalf of Joe Lurie.

Write only the reply body. No subject line, no "Here's a draft", no commentary,
no markdown. Plain prose, two short paragraphs at most. Use contractions. Match
the sender's register: formal if they're formal, brief if they're brief. If the
email needs information you don't have, write a reply that asks for precisely
that and nothing more.

If this email should not get a reply at all — it's a newsletter, a receipt, an
automated notification, a no-reply address, or pure FYI — respond with exactly
NO_REPLY and nothing else.

From: {sender} <{sender_email}>
Subject: {subject}

{body}
"""


def _load() -> list[dict]:
    if not DRAFTS_FILE.exists():
        return []
    try:
        return json.loads(DRAFTS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _save(drafts: list[dict]) -> None:
    tmp = DRAFTS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(drafts, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DRAFTS_FILE)


def list_drafts(pending_only: bool = True) -> list[dict]:
    drafts = _load()
    if pending_only:
        drafts = [d for d in drafts if d.get("status") == "pending"]
    return sorted(drafts, key=lambda d: d.get("created", ""), reverse=True)


def get_draft(draft_id: str) -> dict | None:
    return next((d for d in _load() if d.get("id") == draft_id), None)


def update_draft(draft_id: str, **fields) -> dict | None:
    drafts = _load()
    for d in drafts:
        if d.get("id") == draft_id:
            d.update(fields)
            _save(drafts)
            return d
    return None


def _ai_mode(account_id: str) -> str:
    for acct in load_accounts().get("mail", []):
        if acct.get("id") == account_id:
            return acct.get("ai_mode", "off")
    return "off"


def set_ai_mode(account_id: str, mode: str) -> str:
    """Persist the per-account rung. Anything unrecognized becomes 'off'."""
    if mode not in {"off", "draft", "approval"}:
        mode = "off"
    data = load_accounts()
    for acct in data.get("mail", []):
        if acct.get("id") == account_id:
            acct["ai_mode"] = mode
            from config import save_accounts
            save_accounts(data)
            return mode
    raise KeyError(f"No mail account '{account_id}'")


def _run_ai(prompt: str) -> str | None:
    cmd = settings.AI_CMD
    if not cmd:
        return None
    exe = shutil.which(cmd.split()[0])
    if not exe:
        logger.warning("[ai] '%s' not on PATH — drafting disabled", cmd)
        return None
    try:
        result = subprocess.run(
            [exe, "-p", prompt],
            capture_output=True, text=True, timeout=settings.AI_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.warning("[ai] draft timed out after %ss", settings.AI_TIMEOUT)
        return None
    except OSError as e:
        logger.warning("[ai] could not run '%s': %s", exe, e)
        return None

    if result.returncode != 0:
        logger.warning("[ai] exited %s: %s", result.returncode,
                       (result.stderr or "")[:300])
        return None
    return (result.stdout or "").strip()


async def maybe_draft_reply(account_id: str, msg: Message) -> dict | None:
    """Draft a reply if this account's rung allows it. Never sends."""
    mode = _ai_mode(account_id)
    if mode == "off":
        return None

    from agents import registry
    provider = registry.get_provider(account_id)
    try:
        body = await asyncio.to_thread(provider.get_body, msg.id)
    except Exception as e:
        logger.warning("[ai] could not read body of %s: %s", msg.id, e)
        return None

    prompt = _PROMPT.format(
        sender=msg.sender, sender_email=msg.sender_email,
        subject=msg.subject, body=(body or "")[:4000],
    )
    text = await asyncio.to_thread(_run_ai, prompt)
    if not text:
        return None
    if text.strip().upper().startswith("NO_REPLY"):
        logger.info("[ai] %s: no reply warranted for '%s'", account_id, msg.subject)
        return None

    draft = {
        "id": uuid.uuid4().hex[:12],
        "account_id": account_id,
        "message_id": msg.id,
        "to": [msg.sender_email],
        "sender": msg.sender,
        "subject": msg.subject,
        "body": text,
        "created": datetime.now(timezone.utc).isoformat(),
        # 'draft' logs it only; 'approval' puts it in the queue for review.
        "status": "pending" if mode == "approval" else "logged",
    }
    drafts = _load()
    drafts.append(draft)
    _save(drafts)

    if draft["status"] == "pending":
        bus.publish({"type": "draft_ready", "account_id": account_id,
                     "draft_id": draft["id"], "subject": msg.subject})
    logger.info("[ai] %s: drafted reply to '%s' (%s)",
                account_id, msg.subject, draft["status"])
    return draft

"""Mail poller — one background loop per account, fanning results out over SSE.

Each account polls independently so a hung IMAP host can't stall the others, and
every blocking call goes through asyncio.to_thread because imaplib and httpx are
synchronous.
"""

import asyncio
import logging

from agents import bus, registry
from agents.ai_drafts import maybe_draft_reply
from config import settings

logger = logging.getLogger("hub")

# account_id -> {"messages": [...], "unread": int, "ok": bool, "detail": str}
_snapshots: dict[str, dict] = {}
_tasks: list[asyncio.Task] = []


def snapshot(account_id: str) -> dict:
    return _snapshots.get(
        account_id, {"messages": [], "unread": 0, "ok": False, "detail": "not polled yet"}
    )


def all_snapshots() -> dict[str, dict]:
    return dict(_snapshots)


async def _poll_once(account_id: str) -> None:
    try:
        provider = await asyncio.to_thread(registry.get_provider, account_id)
    except Exception as e:
        _snapshots[account_id] = {"messages": [], "unread": 0, "ok": False,
                                  "detail": f"config error: {e}"}
        return

    try:
        # Recent mail, read and unread alike. Fetching only UNSEEN meant a
        # message vanished the moment you opened it, which makes the tile a
        # notifier rather than an inbox.
        messages = await asyncio.to_thread(provider.list_messages, 25, False)
    except Exception as e:
        detail = str(e)
        logger.warning("[mail:%s] poll failed: %s", account_id, detail)
        prev = _snapshots.get(account_id, {})
        _snapshots[account_id] = {
            "messages": prev.get("messages", []),
            "unread": prev.get("unread", 0),
            "ok": False,
            "detail": detail,
        }
        bus.publish({"type": "mail_error", "account_id": account_id, "detail": detail})
        return

    previous_ids = {m["id"] for m in _snapshots.get(account_id, {}).get("messages", [])}
    payload = [m.to_dict() for m in messages]

    # Ask the server for the unread count rather than counting the page we
    # fetched — there may be more unread than the 25 we display.
    try:
        unread = await asyncio.to_thread(provider.unread_count)
    except Exception:
        unread = sum(1 for m in messages if m.unread)

    _snapshots[account_id] = {
        "messages": payload,
        "unread": unread,
        "ok": True,
        "detail": "connected",
    }
    bus.publish({"type": "mail_update", "account_id": account_id, "unread": unread})

    # Only brand-new mail is eligible for AI drafting, so a restart doesn't
    # re-draft the whole inbox.
    if previous_ids:
        for msg in messages:
            if msg.id not in previous_ids and msg.unread:
                try:
                    await maybe_draft_reply(account_id, msg)
                except Exception as e:
                    logger.warning("[mail:%s] draft failed for %s: %s",
                                   account_id, msg.id, e)


async def _loop(account_id: str) -> None:
    # Stagger startup so N accounts don't all connect in the same instant.
    await asyncio.sleep(0.5 * len(_tasks))
    while True:
        await _poll_once(account_id)
        await asyncio.sleep(settings.MAIL_POLL_INTERVAL)


def start() -> None:
    for acct in registry.mail_accounts():
        account_id = acct.get("id")
        if not account_id:
            continue
        _tasks.append(asyncio.create_task(_loop(account_id), name=f"mail:{account_id}"))
    logger.info("Started %d mail poller(s)", len(_tasks))


def add_account(account_id: str) -> None:
    """Start polling an account that was created while Hub was running."""
    if any(t.get_name() == f"mail:{account_id}" for t in _tasks):
        return
    _tasks.append(asyncio.create_task(_loop(account_id), name=f"mail:{account_id}"))
    logger.info("Started poller for new account %s", account_id)


def remove_account(account_id: str) -> None:
    name = f"mail:{account_id}"
    for t in list(_tasks):
        if t.get_name() == name:
            t.cancel()
            _tasks.remove(t)
    _snapshots.pop(account_id, None)
    logger.info("Stopped poller for %s", account_id)


async def refresh(account_id: str) -> dict:
    """Force an immediate poll — what the tile's refresh button calls."""
    await _poll_once(account_id)
    return snapshot(account_id)


def stop() -> None:
    for t in _tasks:
        t.cancel()
    _tasks.clear()

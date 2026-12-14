"""Tile registry — the piece daily-hub didn't have.

daily-hub hardcoded one tile per type: a literal HARDCODED_TILES map, tiles
baked into index.html by gs-id, and bespoke branches for the addable ones. That
works until you want five mailboxes and three Teams profiles, at which point
every tile needs to be an *instance* of a type rather than a singleton.

So a tile here is {type, instance_id, label, config}. The catalog is built from
accounts.json at request time, which means adding a mailbox is an edit to a JSON
file, not a code change.
"""

import logging

from config import load_accounts
from providers.imap_provider import ImapProvider
from providers.graph_provider import GraphProvider

logger = logging.getLogger("hub")

_PROVIDERS = {"imap": ImapProvider, "graph": GraphProvider}

# Provider instances are cached so the Graph ones keep their in-memory token.
_provider_cache: dict[str, object] = {}


def mail_accounts() -> list[dict]:
    return load_accounts().get("mail", [])


def get_provider(account_id: str):
    """Return (and memoize) the provider backing one mail tile instance."""
    if account_id in _provider_cache:
        return _provider_cache[account_id]

    for acct in mail_accounts():
        if acct.get("id") != account_id:
            continue
        kind = acct.get("provider", "imap")
        cls = _PROVIDERS.get(kind)
        if cls is None:
            raise ValueError(f"Unknown provider '{kind}' for account '{account_id}'")
        provider = cls(acct)
        _provider_cache[account_id] = provider
        return provider

    raise KeyError(f"No mail account '{account_id}' in accounts.json")


def invalidate_providers() -> None:
    _provider_cache.clear()


def catalog() -> list[dict]:
    """Every tile instance available to the front end, in default layout order."""
    data = load_accounts()
    tiles: list[dict] = []

    for acct in data.get("mail", []):
        tiles.append({
            "type": "mail",
            "instance_id": f"mail:{acct['id']}",
            "label": acct.get("label") or acct.get("address", acct["id"]),
            "config": {
                "account_id": acct["id"],
                "address": acct.get("address", ""),
                "provider": acct.get("provider", "imap"),
                "ai_mode": acct.get("ai_mode", "off"),
                "accent": acct.get("accent", ""),
            },
            "default": {"w": 3, "h": 4},
        })

    tiles.append({
        "type": "shortcuts", "instance_id": "shortcuts", "label": "Shortcuts",
        "config": {}, "default": {"w": 2, "h": 3},
    })
    tiles.append({
        "type": "files", "instance_id": "files", "label": "Recent Files",
        "config": {}, "default": {"w": 3, "h": 3},
    })
    tiles.append({
        "type": "calendar", "instance_id": "calendar", "label": "Calendar",
        "config": {}, "default": {"w": 3, "h": 4},
    })
    tiles.append({
        "type": "deadlines", "instance_id": "deadlines", "label": "Deadlines",
        # Two rows per domain (cert + registration) adds up fast, and the
        # urgent ones sort to the top — so show enough not to hide them.
        "config": {}, "default": {"w": 3, "h": 4},
    })
    tiles.append({
        "type": "reminders", "instance_id": "reminders", "label": "Reminders",
        "config": {}, "default": {"w": 3, "h": 3},
    })
    tiles.append({
        "type": "ports", "instance_id": "ports", "label": "Ports",
        "config": {}, "default": {"w": 3, "h": 4},
    })
    tiles.append({
        "type": "shopify", "instance_id": "shopify", "label": "Shopify Orders",
        "config": {}, "default": {"w": 4, "h": 4},
    })
    tiles.append({
        "type": "github", "instance_id": "github", "label": "GitHub",
        "config": {}, "default": {"w": 3, "h": 4},
    })
    tiles.append({
        "type": "drafts", "instance_id": "drafts", "label": "AI Drafts",
        "config": {}, "default": {"w": 3, "h": 3},
    })
    tiles.append({
        "type": "notes", "instance_id": "notes", "label": "Notes",
        "config": {}, "default": {"w": 2, "h": 3},
    })
    return tiles

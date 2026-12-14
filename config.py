"""Hub configuration.

Two layers:
  .env          — server + AI settings (non-secret)
  accounts.json — the tile instances: which mailboxes, which Teams profiles,
                  which shortcuts. Gitignored, because it's personal.

Mail passwords never live in either file. Each account names a `secret_ref`,
which is looked up in the macOS Keychain at runtime (see secrets.py).
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).parent
STATE_DIR = ROOT / "state"
STATE_DIR.mkdir(exist_ok=True)

ACCOUNTS_FILE = ROOT / "accounts.json"


class Settings:
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "5055"))
    MAIL_POLL_INTERVAL: int = int(os.getenv("MAIL_POLL_INTERVAL", "120"))
    AI_CMD: str = os.getenv("AI_CMD", "claude").strip()
    AI_TIMEOUT: int = int(os.getenv("AI_TIMEOUT", "90"))


settings = Settings()


def load_accounts() -> dict:
    """Read accounts.json. Returns the default skeleton if it doesn't exist yet."""
    if not ACCOUNTS_FILE.exists():
        return {"mail": [], "shortcuts": [],
            "files": {"hidden": [], "exclude": []},
            "calendar": {"days": 3, "exclude": [],
                         "sources": [{"id": "macos", "type": "macos",
                                      "label": "Mac"}]},
            "deadlines": {"items": [], "domains": []},
            "reminders": {"items": []},
            "shopify": []}
    try:
        with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"mail": [], "shortcuts": [],
            "files": {"hidden": [], "exclude": []},
            "calendar": {"days": 3, "exclude": [],
                         "sources": [{"id": "macos", "type": "macos",
                                      "label": "Mac"}]},
            "deadlines": {"items": [], "domains": []},
            "reminders": {"items": []},
            "shopify": []}
    data.setdefault("mail", [])
    data.setdefault("shortcuts", [])
    data.setdefault("files", {"hidden": [], "exclude": []})
    data.setdefault("calendar", {"days": 3, "exclude": [],
                                 "sources": [{"id": "macos",
                                              "type": "macos",
                                              "label": "Mac"}]})
    # Two different jobs: deadlines are fixed dates that go overdue (a
    # certificate, a filing); reminders repeat and roll forward.
    data.setdefault("deadlines", {"items": [], "domains": []})
    data.setdefault("reminders", {"items": []})
    data.setdefault("shopify", [])
    return data


def save_accounts(data: dict) -> None:
    tmp = ACCOUNTS_FILE.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    tmp.replace(ACCOUNTS_FILE)

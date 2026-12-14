"""Mail provider interface.

Every mail tile instance is backed by one provider. The tile's REST contract is
identical whatever the provider is, so the front end never branches on account
type — which is what makes "one more mailbox" a config change instead of code.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass
class Message:
    id: str                      # provider-stable id (IMAP UID, Graph message id)
    account_id: str
    sender: str = ""
    sender_email: str = ""
    subject: str = ""
    snippet: str = ""
    received: datetime | None = None
    unread: bool = True
    has_attachments: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["received"] = self.received.isoformat() if self.received else None
        return d


class MailProvider:
    """Subclasses implement whichever operations their backend supports."""

    #: operations the UI should offer for this provider
    capabilities: set[str] = set()

    def __init__(self, account: dict):
        self.account = account
        self.account_id = account["id"]
        self.label = account.get("label", account["id"])

    # --- folders ---
    def list_folders(self) -> list[dict]:
        """Selectable folders. Each carries an opaque `raw` id to send back,
        a `display` path, a `leaf` name, and a `depth` for indentation."""
        raise NotImplementedError

    # --- read ---
    def list_messages(self, limit: int = 25, unread_only: bool = True,
                      folder: str | None = None) -> list[Message]:
        raise NotImplementedError

    def get_body(self, message_id: str, folder: str | None = None) -> str:
        raise NotImplementedError

    def get_content(self, message_id: str, folder: str | None = None) -> dict:
        """{text, html, blocked_images} — HTML already sanitized."""
        return {"text": self.get_body(message_id, folder),
                "html": "", "blocked_images": 0}

    def unread_count(self, folder: str | None = None) -> int:
        raise NotImplementedError

    # --- write ---
    def mark_read(self, message_id: str, folder: str | None = None) -> None:
        raise NotImplementedError

    def delete(self, message_id: str, folder: str | None = None) -> None:
        raise NotImplementedError

    def move(self, message_id: str, destination: str,
             folder: str | None = None) -> None:
        raise NotImplementedError

    def send(self, to: list[str], subject: str, body: str,
             in_reply_to: str | None = None) -> None:
        raise NotImplementedError

    # --- health ---
    def check(self) -> tuple[bool, str]:
        """Return (ok, human-readable detail) without raising."""
        try:
            self.unread_count()
            return True, "connected"
        except Exception as e:
            return False, str(e)

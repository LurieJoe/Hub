"""IMAP + SMTP mail provider — stdlib only, no app registration, no API keys.

Works for any mailbox that still speaks IMAP: IONOS, Fastmail, cPanel, Gmail
with an app password. Microsoft accounts with basic auth switched off use
graph_provider instead.

Two things worth knowing about the implementation:

  * Every operation targets messages by UID, never by sequence number. Sequence
    numbers renumber themselves whenever anything is expunged, so a delete or a
    move issued against a stale sequence number hits the wrong message. UIDs are
    stable for the life of the mailbox.

  * Folder names are passed around exactly as the server spelled them. IMAP
    encodes non-ASCII folder names in a modified UTF-7 (RFC 3501 §5.1.3); we
    decode it for display only and keep the raw form for anything we send back,
    so there's never a re-encoding step to get wrong.

Connections are opened per operation rather than pooled — IMAP sockets drop
silently when idle, and a stale-socket bug is worse than the reconnect cost at a
two-minute poll interval.
"""

import base64
import email
import email.utils
import imaplib
import logging
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.message import EmailMessage

from providers import mail_html
from providers.base import MailProvider, Message
from credentials import get_secret

logger = logging.getLogger("hub")

_MAX_FETCH = 60

# (\HasNoChildren) "." INBOX.Clients
_LIST_RE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?P<delim>"[^"]*"|NIL)\s+(?P<name>.*)$')

# Folders that are their own thing rather than somewhere you'd file mail.
_SPECIAL = {"\\Noselect", "\\NonExistent"}


def _decode_mutf7(name: str) -> str:
    """IMAP modified UTF-7 → str. Plain ASCII names pass straight through."""
    if "&" not in name:
        return name
    out, i = [], 0
    while i < len(name):
        ch = name[i]
        if ch != "&":
            out.append(ch)
            i += 1
            continue
        end = name.find("-", i)
        if end == -1:
            out.append(name[i:])
            break
        chunk = name[i + 1:end]
        if chunk == "":
            out.append("&")                       # "&-" is a literal ampersand
        else:
            b64 = chunk.replace(",", "/")
            b64 += "=" * ((4 - len(b64) % 4) % 4)
            try:
                out.append(base64.b64decode(b64).decode("utf-16-be"))
            except Exception:
                out.append(name[i:end + 1])        # leave it alone if it won't decode
        i = end + 1
    return "".join(out)


def _decode(raw: str | None) -> str:
    """Decode RFC 2047 encoded headers ("=?utf-8?B?...?=") into plain text."""
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except Exception:
        return raw


def _strip_html(html: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"'))
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _body_text(msg: email.message.Message) -> str:
    """Best-effort plain text from a parsed message."""
    if msg.is_multipart():
        html_fallback = ""
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if "attachment" in str(part.get("Content-Disposition") or "").lower():
                continue
            try:
                payload = part.get_payload(decode=True) or b""
                decoded = payload.decode(part.get_content_charset() or "utf-8",
                                         errors="replace")
            except Exception:
                continue
            if part.get_content_type() == "text/plain":
                return decoded
            if part.get_content_type() == "text/html" and not html_fallback:
                html_fallback = decoded
        return _strip_html(html_fallback) if html_fallback else ""

    try:
        payload = msg.get_payload(decode=True) or b""
        decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    except Exception:
        return ""
    return _strip_html(decoded) if msg.get_content_type() == "text/html" else decoded


class ImapProvider(MailProvider):
    capabilities = {"read", "mark_read", "delete", "send", "reply", "folders", "move"}

    def __init__(self, account: dict):
        super().__init__(account)
        self.host = account["imap_host"]
        self.port = int(account.get("imap_port", 993))
        self.username = account.get("username") or account["address"]
        self.address = account["address"]
        self.secret_ref = account.get("secret_ref", account["id"])
        self.mailbox = account.get("mailbox", "INBOX")
        self.smtp_host = account.get("smtp_host", self.host.replace("imap", "smtp"))
        self.smtp_port = int(account.get("smtp_port", 587))
        self.trash_folder = account.get("trash_folder", "Trash")

    # --- connections ---

    def _password(self) -> str:
        pw = get_secret(self.secret_ref)
        if not pw:
            raise RuntimeError(
                f"No password found for '{self.secret_ref}'. Run setup.sh, or add it with: "
                f'security add-generic-password -s "hub-mail" -a "{self.secret_ref}" -w'
            )
        return pw

    def _imap(self) -> imaplib.IMAP4_SSL:
        conn = imaplib.IMAP4_SSL(self.host, self.port,
                                 ssl_context=ssl.create_default_context())
        conn.login(self.username, self._password())
        return conn

    @staticmethod
    def _close(conn: imaplib.IMAP4_SSL | None) -> None:
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass
        try:
            conn.logout()
        except Exception:
            pass

    @staticmethod
    def _quote(folder: str) -> str:
        """Quote a mailbox name for a command, escaping embedded quotes."""
        return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'

    # --- folders ---

    def list_folders(self) -> list[dict]:
        """Every selectable folder, with its nesting depth for display."""
        conn = None
        try:
            conn = self._imap()
            typ, data = conn.list()
            if typ != "OK" or not data:
                return []

            folders = []
            for raw_line in data:
                if raw_line is None:
                    continue
                line = (raw_line.decode("utf-8", errors="replace")
                        if isinstance(raw_line, bytes) else str(raw_line))
                m = _LIST_RE.match(line.strip())
                if not m:
                    continue

                flags = m.group("flags").split()
                if any(f in _SPECIAL for f in flags):
                    continue

                delim = m.group("delim").strip('"')
                name = m.group("name").strip()
                if name.startswith('"') and name.endswith('"'):
                    name = name[1:-1]
                if not name:
                    continue

                display = _decode_mutf7(name)
                depth = display.count(delim) if delim and delim != "NIL" else 0
                leaf = display.rsplit(delim, 1)[-1] if delim and delim != "NIL" else display

                folders.append({
                    "raw": name,          # exactly what the server said — send this back
                    "display": display,
                    "leaf": leaf,
                    "depth": depth,
                    "is_inbox": name.upper() == "INBOX",
                })

            folders.sort(key=lambda f: (not f["is_inbox"], f["display"].lower()))
            return folders
        finally:
            self._close(conn)

    # --- read ---

    def unread_count(self, folder: str | None = None) -> int:
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox), readonly=True)
            typ, data = conn.uid("SEARCH", None, "UNSEEN")
            if typ != "OK" or not data or not data[0]:
                return 0
            return len(data[0].split())
        finally:
            self._close(conn)

    def list_messages(self, limit: int = 25, unread_only: bool = True,
                      folder: str | None = None) -> list[Message]:
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox), readonly=True)
            typ, data = conn.uid("SEARCH", None, "UNSEEN" if unread_only else "ALL")
            if typ != "OK" or not data or not data[0]:
                return []

            uids = data[0].split()
            uids = uids[-min(limit, _MAX_FETCH):]
            uids.reverse()                                   # newest first

            out: list[Message] = []
            for uid in uids:
                typ, fetched = conn.uid("FETCH", uid, "(RFC822.HEADER FLAGS)")
                if typ != "OK" or not fetched or not isinstance(fetched[0], tuple):
                    continue

                raw_header = fetched[0][1]
                blob = b" ".join(
                    part if isinstance(part, bytes) else part[0]
                    for part in fetched if part
                ).decode("utf-8", errors="replace")

                parsed = email.message_from_bytes(raw_header)
                name, addr = email.utils.parseaddr(parsed.get("From", ""))

                received = None
                if parsed.get("Date"):
                    try:
                        received = email.utils.parsedate_to_datetime(parsed["Date"])
                        if received.tzinfo is None:
                            received = received.replace(tzinfo=timezone.utc)
                    except (TypeError, ValueError):
                        received = None

                out.append(Message(
                    id=uid.decode(),                          # UID, stable
                    account_id=self.account_id,
                    sender=_decode(name) or addr,
                    sender_email=addr,
                    subject=_decode(parsed.get("Subject")) or "(no subject)",
                    snippet="",
                    received=received,
                    unread="\\Seen" not in blob,
                    has_attachments=False,
                ))
            return out
        finally:
            self._close(conn)

    def _fetch_raw(self, message_id: str, folder: str | None = None):
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox), readonly=True)
            typ, data = conn.uid("FETCH", message_id.encode(), "(RFC822)")
            if typ != "OK" or not data or not isinstance(data[0], tuple):
                return None
            return email.message_from_bytes(data[0][1])
        finally:
            self._close(conn)

    def get_body(self, message_id: str, folder: str | None = None) -> str:
        """Plain text — what the AI drafter reads."""
        msg = self._fetch_raw(message_id, folder)
        return _body_text(msg) if msg else ""

    def get_content(self, message_id: str, folder: str | None = None) -> dict:
        """Both representations, for the reader. HTML is sanitized and has its
        remote images parked (see mail_html)."""
        msg = self._fetch_raw(message_id, folder)
        if msg is None:
            return {"text": "", "html": "", "blocked_images": 0}
        content = mail_html.from_message(msg)
        if not content["text"]:
            content["text"] = _body_text(msg)
        return content

    def get_raw(self, message_id: str, folder: str | None = None):
        return self._fetch_raw(message_id, folder)

    # --- write ---

    def mark_read(self, message_id: str, folder: str | None = None) -> None:
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox))
            conn.uid("STORE", message_id.encode(), "+FLAGS", "(\\Seen)")
        finally:
            self._close(conn)

    def _relocate(self, conn: imaplib.IMAP4_SSL, message_id: str,
                  destination: str) -> bool:
        """UID MOVE where the server supports it, else COPY + \\Deleted + EXPUNGE."""
        uid = message_id.encode()
        try:
            typ, _ = conn.uid("MOVE", uid, self._quote(destination))
            if typ == "OK":
                return True
        except Exception:
            pass                                   # server lacks MOVE; fall through

        try:
            typ, _ = conn.uid("COPY", uid, self._quote(destination))
        except Exception as e:
            logger.warning("[%s] copy to '%s' failed: %s", self.account_id, destination, e)
            return False
        if typ != "OK":
            return False

        conn.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
        conn.expunge()
        return True

    def move(self, message_id: str, destination: str,
             folder: str | None = None) -> None:
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox))
            if not self._relocate(conn, message_id, destination):
                raise RuntimeError(f"Could not move the message to '{destination}'")
            logger.info("[%s] moved %s → %s", self.account_id, message_id, destination)
        finally:
            self._close(conn)

    def delete(self, message_id: str, folder: str | None = None) -> None:
        """Move to Trash where there is one; otherwise flag \\Deleted."""
        conn = None
        try:
            conn = self._imap()
            conn.select(self._quote(folder or self.mailbox))
            if self._relocate(conn, message_id, self.trash_folder):
                return
            logger.warning("[%s] no Trash folder '%s' — flagging deleted instead",
                           self.account_id, self.trash_folder)
            conn.uid("STORE", message_id.encode(), "+FLAGS", "(\\Deleted)")
            conn.expunge()
        finally:
            self._close(conn)

    def send(self, to: list[str], subject: str, body: str,
             in_reply_to: str | None = None) -> None:
        msg = EmailMessage()
        msg["From"] = self.address
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject

        if in_reply_to:
            # Thread properly: reply to the original's Message-ID, not its UID.
            original = self._fetch_raw(in_reply_to)
            if original is not None:
                orig_id = original.get("Message-ID")
                if orig_id:
                    msg["In-Reply-To"] = orig_id
                    refs = original.get("References", "")
                    msg["References"] = f"{refs} {orig_id}".strip()
                if not subject:
                    subj = _decode(original.get("Subject")) or ""
                    msg.replace_header("Subject",
                                       subj if subj.lower().startswith("re:")
                                       else f"Re: {subj}")
                if not to or to == ["-"]:
                    _, addr = email.utils.parseaddr(original.get("From", ""))
                    if addr:
                        msg.replace_header("To", addr)

        msg.set_content(body)

        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(self.username, self._password())
            smtp.send_message(msg)
        logger.info("[%s] sent mail to %s", self.account_id, msg["To"])

"""Microsoft Graph mail provider — for mailboxes that have basic auth switched off.

Scope situation, which is the whole reason this file is separate from IMAP:

  * A personal Microsoft account (live.com, outlook.com) can consent to
    Mail.Read / Mail.Send itself. Register a free app in Azure with
    "Personal Microsoft accounts only" and you're done.

  * A work tenant (Qualcomm, Elev8) is a maybe. Mail scopes are not
    admin-restricted the way Teams chat scopes are, so user consent may well
    succeed — but a tenant that has disabled user consent for apps will show
    "Need admin approval" anyway. check() reports which one you got, so test it
    before building anything on top.

Auth uses the device-code flow: Hub prints a URL and a code, you sign in once in
a browser, and the refresh token is cached. No client secret, no redirect URI.
"""

import logging
from datetime import datetime

import httpx
import msal

from config import STATE_DIR
from providers.base import MailProvider, Message

logger = logging.getLogger("hub")

GRAPH = "https://graph.microsoft.com/v1.0"

# Mail.ReadWrite is a high-impact permission and is blocked from end-user
# consent under Microsoft's recommended user-consent policy, so on a work tenant
# you don't administer it usually needs an admin to approve it. Mail.Read is far
# more likely to go through on user consent alone, so an account can ask for the
# read-only set instead and still get a working tile — just without send,
# mark-read, move, or delete.
SCOPE_SETS = {
    "full": ["Mail.ReadWrite", "Mail.Send", "User.Read"],
    "read_only": ["Mail.Read", "User.Read"],
}
SCOPES = SCOPE_SETS["full"]


class GraphProvider(MailProvider):
    capabilities = {"read", "mark_read", "delete", "send", "reply", "folders", "move"}

    def __init__(self, account: dict):
        super().__init__(account)
        self.client_id = account["client_id"]
        # "consumers" for a personal account, the tenant id (or "organizations")
        # for a work account.
        self.authority = (
            f"https://login.microsoftonline.com/{account.get('tenant', 'consumers')}"
        )
        self.address = account.get("address", "")
        self._cache_file = STATE_DIR / f"token-{self.account_id}.json"
        self._app: msal.PublicClientApplication | None = None
        self._pending_flow: dict | None = None

        self.scope_set = account.get("scopes", "full")
        if self.scope_set not in SCOPE_SETS:
            self.scope_set = "full"
        self.scopes = SCOPE_SETS[self.scope_set]
        if self.scope_set == "read_only":
            # Advertise only what the token can actually do, so the tile doesn't
            # offer buttons that will 403.
            self.capabilities = {"read", "folders"}

    # --- auth ---

    def _msal_app(self) -> msal.PublicClientApplication:
        if self._app is not None:
            return self._app
        cache = msal.SerializableTokenCache()
        if self._cache_file.exists():
            try:
                cache.deserialize(self._cache_file.read_text(encoding="utf-8"))
            except OSError:
                pass
        self._app = msal.PublicClientApplication(
            self.client_id, authority=self.authority, token_cache=cache
        )
        return self._app

    def _persist_cache(self) -> None:
        app = self._app
        if app is None:
            return
        cache = app.token_cache
        if getattr(cache, "has_state_changed", False):
            try:
                self._cache_file.write_text(cache.serialize(), encoding="utf-8")
                self._cache_file.chmod(0o600)
            except OSError as e:
                logger.warning("[%s] could not persist token cache: %s",
                               self.account_id, e)

    def token(self) -> str | None:
        """Silently acquire a token. Returns None when sign-in is still needed."""
        app = self._msal_app()
        accounts = app.get_accounts()
        if accounts:
            result = app.acquire_token_silent(self.scopes, account=accounts[0])
            self._persist_cache()
            if result and "access_token" in result:
                return result["access_token"]
        return None

    def begin_device_flow(self) -> dict:
        """Start interactive sign-in. Returns the code and URL to show the user."""
        app = self._msal_app()
        flow = app.initiate_device_flow(scopes=self.scopes)
        if "user_code" not in flow:
            raise RuntimeError(
                f"Could not start sign-in: {flow.get('error_description', flow)}"
            )
        self._pending_flow = flow
        return {
            "verification_uri": flow.get("verification_uri"),
            "user_code": flow.get("user_code"),
            "expires_in": flow.get("expires_in"),
        }

    def complete_device_flow(self) -> tuple[bool, str]:
        """Block until the pending sign-in finishes. Call after begin_device_flow."""
        if not self._pending_flow:
            return False, "no sign-in in progress"
        app = self._msal_app()
        result = app.acquire_token_by_device_flow(self._pending_flow)
        self._pending_flow = None
        self._persist_cache()
        if "access_token" in result:
            return True, "signed in"
        detail = result.get("error_description") or result.get("error") or "unknown error"
        lowered = detail.lower()
        if "consent" in lowered or "AADSTS65001" in detail or "admin" in lowered:
            if self.scope_set == "full":
                detail += (" — Mail.ReadWrite is high-impact and is blocked from "
                           "end-user consent under Microsoft's recommended policy. "
                           "Try this account again with read-only scopes, or ask the "
                           "tenant's admin to grant consent for the app.")
            else:
                detail += (" — even read-only consent is blocked in this tenant. "
                           "Only an administrator can approve the app.")
        return False, detail

    def _headers(self) -> dict:
        tok = self.token()
        if not tok:
            raise RuntimeError(f"'{self.account_id}' is not signed in yet")
        return {"Authorization": f"Bearer {tok}"}

    # --- folders ---

    def list_folders(self) -> list[dict]:
        """Mail folders, walked one level of children deep.

        Graph exposes children through a separate childFolders call rather than
        a flat list, so nesting costs a request per parent. One level covers the
        way people actually file mail without turning this into a crawl.
        """
        headers = self._headers()
        params = {"$top": "100", "$select": "id,displayName,childFolderCount"}
        out: list[dict] = []

        with httpx.Client(timeout=30) as c:
            r = c.get(f"{GRAPH}/me/mailFolders", headers=headers, params=params)
            r.raise_for_status()
            tops = r.json().get("value", [])

            for f in tops:
                out.append({
                    "raw": f["id"],
                    "display": f.get("displayName", ""),
                    "leaf": f.get("displayName", ""),
                    "depth": 0,
                    "is_inbox": f.get("displayName", "").lower() == "inbox",
                })
                if not f.get("childFolderCount"):
                    continue
                try:
                    cr = c.get(f"{GRAPH}/me/mailFolders/{f['id']}/childFolders",
                               headers=headers, params=params)
                    cr.raise_for_status()
                except httpx.HTTPError:
                    continue
                for child in cr.json().get("value", []):
                    out.append({
                        "raw": child["id"],
                        "display": f"{f.get('displayName','')}/{child.get('displayName','')}",
                        "leaf": child.get("displayName", ""),
                        "depth": 1,
                        "is_inbox": False,
                    })

        out.sort(key=lambda f: (not f["is_inbox"], f["display"].lower()))
        return out

    # --- read ---

    def unread_count(self, folder: str | None = None) -> int:
        target = folder or "inbox"
        with httpx.Client(timeout=30) as c:
            r = c.get(f"{GRAPH}/me/mailFolders/{target}", headers=self._headers())
            r.raise_for_status()
            return int(r.json().get("unreadItemCount", 0))

    def list_messages(self, limit: int = 25, unread_only: bool = True,
                      folder: str | None = None) -> list[Message]:
        params = {
            "$top": str(min(limit, 50)),
            "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview,hasAttachments",
            "$orderby": "receivedDateTime desc",
        }
        if unread_only:
            params["$filter"] = "isRead eq false"

        with httpx.Client(timeout=30) as c:
            r = c.get(f"{GRAPH}/me/mailFolders/{folder or 'inbox'}/messages",
                      headers=self._headers(), params=params)
            r.raise_for_status()
            items = r.json().get("value", [])

        out: list[Message] = []
        for m in items:
            frm = (m.get("from") or {}).get("emailAddress") or {}
            received = None
            if m.get("receivedDateTime"):
                try:
                    received = datetime.fromisoformat(
                        m["receivedDateTime"].replace("Z", "+00:00")
                    )
                except ValueError:
                    received = None
            out.append(Message(
                id=m["id"],
                account_id=self.account_id,
                sender=frm.get("name") or frm.get("address", ""),
                sender_email=frm.get("address", ""),
                subject=m.get("subject") or "(no subject)",
                snippet=(m.get("bodyPreview") or "")[:200],
                received=received,
                unread=not m.get("isRead", False),
                has_attachments=bool(m.get("hasAttachments")),
            ))
        return out

    def _raw_body(self, message_id: str) -> dict:
        with httpx.Client(timeout=30) as c:
            r = c.get(f"{GRAPH}/me/messages/{message_id}",
                      headers=self._headers(), params={"$select": "body"})
            r.raise_for_status()
            return r.json().get("body") or {}

    def get_body(self, message_id: str, folder: str | None = None) -> str:
        body = self._raw_body(message_id)
        content = body.get("content", "")
        if body.get("contentType") == "html":
            from providers.imap_provider import _strip_html
            return _strip_html(content)
        return content

    def get_content(self, message_id: str, folder: str | None = None) -> dict:
        from providers import mail_html
        from providers.imap_provider import _strip_html

        body = self._raw_body(message_id)
        content = body.get("content", "")
        if body.get("contentType") == "html":
            safe, blocked = mail_html.sanitize(content)
            return {"text": _strip_html(content), "html": safe,
                    "blocked_images": blocked}
        return {"text": content, "html": "", "blocked_images": 0}

    # --- write ---

    def mark_read(self, message_id: str, folder: str | None = None) -> None:
        with httpx.Client(timeout=30) as c:
            r = c.patch(f"{GRAPH}/me/messages/{message_id}",
                        headers=self._headers(), json={"isRead": True})
            r.raise_for_status()

    def delete(self, message_id: str, folder: str | None = None) -> None:
        self.move(message_id, "deleteditems")

    def move(self, message_id: str, destination: str,
             folder: str | None = None) -> None:
        with httpx.Client(timeout=30) as c:
            r = c.post(f"{GRAPH}/me/messages/{message_id}/move",
                       headers=self._headers(),
                       json={"destinationId": destination})
            r.raise_for_status()

    def send(self, to: list[str], subject: str, body: str,
             in_reply_to: str | None = None) -> None:
        headers = self._headers()
        with httpx.Client(timeout=30) as c:
            if in_reply_to:
                # Graph's reply endpoint keeps the thread intact for us.
                r = c.post(f"{GRAPH}/me/messages/{in_reply_to}/reply",
                           headers=headers, json={"comment": body})
                r.raise_for_status()
                return
            payload = {
                "message": {
                    "subject": subject,
                    "body": {"contentType": "Text", "content": body},
                    "toRecipients": [{"emailAddress": {"address": a}} for a in to],
                }
            }
            r = c.post(f"{GRAPH}/me/sendMail", headers=headers, json=payload)
            r.raise_for_status()

    # --- health ---

    def check(self) -> tuple[bool, str]:
        if not self.token():
            return False, "not signed in — open the tile and click Sign in"
        try:
            self.unread_count()
            return True, "connected"
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 403:
                return False, ("403 from Graph — the token lacks Mail scopes. "
                               "Likely a tenant consent policy.")
            return False, f"HTTP {e.response.status_code}"
        except Exception as e:
            return False, str(e)

"""Deadlines and renewals.

Three sources, one sorted list:

  * dated items you type in (LLC annual report, insurance, a filing)
  * TLS certificate expiry, read straight off the live handshake
  * domain registration expiry via RDAP

RDAP rather than WHOIS: WHOIS is unparseable free text that differs per
registrar, while RDAP is the IETF replacement and returns JSON with typed
events. No key, no rate-limit dance, and `expiration` means the same thing for
every TLD that supports it.
"""

import asyncio
import logging
import socket
import ssl
from datetime import date, datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import load_accounts, save_accounts

router = APIRouter(prefix="/api/deadlines", tags=["deadlines"])
logger = logging.getLogger("hub")

RDAP = "https://rdap.org/domain/{domain}"

# A registration date is stable for months, so a long cache is right — but only
# for answers. Caching a timeout for six hours means a blip pins the row to an
# error until tomorrow, and the refresh button appears broken.
_CACHE_TTL = 6 * 3600
_ERROR_TTL = 120
_cache: dict[str, tuple[float, dict]] = {}


def _prefs() -> dict:
    p = load_accounts().get("deadlines", {}) or {}
    p.setdefault("items", [])
    p.setdefault("domains", [])
    return p


def _days_until(when: date) -> int:
    return (when - date.today()).days


def _urgency(days: int | None) -> str:
    if days is None:
        return "unknown"
    if days < 0:
        return "overdue"
    if days <= 14:
        return "urgent"
    if days <= 45:
        return "soon"
    return "ok"


# --- certificates --------------------------------------------------------

def _cert_expiry(host: str, port: int = 443, timeout: float = 8.0) -> tuple[date | None, str]:
    """Expiry date from the live TLS handshake."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
    except ssl.SSLCertVerificationError as e:
        return None, f"certificate problem: {e.verify_message or e}"
    except (socket.gaierror, socket.timeout, TimeoutError):
        return None, "host unreachable"
    except OSError as e:
        return None, str(e)

    raw = (cert or {}).get("notAfter")
    if not raw:
        return None, "no expiry in certificate"
    try:
        # e.g. 'Mar  9 12:00:00 2027 GMT'. strptime won't attach a timezone from
        # %Z, so say it explicitly and convert, same as the RDAP path.
        parsed = datetime.strptime(raw, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=timezone.utc)
        return _local_date(parsed), ""
    except ValueError:
        return None, f"unreadable expiry: {raw}"


# --- domain registration -------------------------------------------------

def _local_date(moment: datetime) -> date:
    """The calendar date this instant falls on *here*.

    Registries publish expiry in assorted offsets — one may say
    2027-01-14T23:59:59-05:00 where another says 2027-01-15T04:59:59Z for the
    same instant. Taking .date() off whatever arrived yields a one-day
    disagreement between two registrars about the same moment. Converting to
    local time first makes them agree, and makes the date match what the
    registrar's own page shows you.
    """
    if moment.tzinfo is None:
        return moment.date()
    return moment.astimezone().date()


def _parse_rdap_expiry(payload: dict) -> date | None:
    for event in payload.get("events", []) or []:
        if event.get("eventAction") != "expiration":
            continue
        raw = event.get("eventDate")
        if not raw:
            continue
        try:
            return _local_date(datetime.fromisoformat(raw.replace("Z", "+00:00")))
        except (ValueError, TypeError):
            try:
                return datetime.strptime(raw[:10], "%Y-%m-%d").date()
            except (ValueError, TypeError):
                return None
    return None


async def _rdap_once(domain: str) -> tuple[date | None, str]:
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        r = await c.get(RDAP.format(domain=domain),
                        headers={"Accept": "application/rdap+json"})
    if r.status_code == 404:
        return None, "not registered"
    if r.status_code != 200:
        return None, f"RDAP returned {r.status_code}"
    expires = _parse_rdap_expiry(r.json())
    return expires, "" if expires else "no expiry published"


async def _domain_expiry(domain: str, force: bool = False) -> tuple[date | None, str]:
    now = datetime.now(timezone.utc).timestamp()
    hit = _cache.get(domain)
    if hit and not force:
        age = now - hit[0]
        ttl = _ERROR_TTL if hit[1].get("error") else _CACHE_TTL
        if age < ttl:
            return hit[1].get("expires"), hit[1].get("error", "")

    result: tuple[date | None, str] = (None, "")
    # rdap.org fans out to each registry, and a slow registry shows up as a
    # timeout rather than an answer. One retry turns most of those into data.
    for attempt in (1, 2):
        try:
            result = await _rdap_once(domain)
            break
        except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.PoolTimeout):
            if attempt == 2:
                result = (None, "timed out — will retry")
            else:
                await asyncio.sleep(1.5)
        except Exception as e:
            result = (None, f"lookup failed: {type(e).__name__}")
            break

    _cache[domain] = (now, {"expires": result[0], "error": result[1]})
    return result


# --- the list ------------------------------------------------------------

@router.get("")
async def deadlines(refresh: bool = False):
    prefs = _prefs()
    if refresh:
        _cache.clear()
    rows: list[dict] = []

    for item in prefs["items"]:
        raw = item.get("date", "")
        try:
            when = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        days = _days_until(when)
        rows.append({
            "kind": "item",
            "label": item.get("label", "(untitled)"),
            "note": item.get("note", ""),
            "date": when.isoformat(),
            "days": days,
            "urgency": _urgency(days),
            "key": item.get("label", ""),
        })

    domains = [d for d in prefs["domains"] if d.strip()]
    if domains:
        cert_results = await asyncio.gather(
            *[asyncio.to_thread(_cert_expiry, d) for d in domains])
        reg_results = await asyncio.gather(
            *[_domain_expiry(d, force=refresh) for d in domains])

        for domain, (cert_date, cert_err), (reg_date, reg_err) in zip(
                domains, cert_results, reg_results):
            # Nothing resolves and nothing is registered: almost always a typo,
            # which is a far more useful thing to say than two separate errors.
            if (cert_date is None and reg_date is None
                    and "unreachable" in cert_err and "not registered" in reg_err):
                cert_err = reg_err = "no such domain — check the spelling"

            cert_days = _days_until(cert_date) if cert_date else None
            rows.append({
                "kind": "cert",
                "label": f"{domain} — TLS certificate",
                "note": cert_err or "",
                "date": cert_date.isoformat() if cert_date else None,
                "days": cert_days,
                "urgency": _urgency(cert_days),
                "key": domain,
            })
            reg_days = _days_until(reg_date) if reg_date else None
            rows.append({
                "kind": "domain",
                "label": f"{domain} — registration",
                "note": reg_err or "",
                "date": reg_date.isoformat() if reg_date else None,
                "days": reg_days,
                "urgency": _urgency(reg_days),
                "key": domain,
            })

    # Soonest first; anything we couldn't date goes last rather than pretending
    # to be urgent.
    rows.sort(key=lambda r: (r["days"] is None, r["days"] if r["days"] is not None else 0))
    return {"deadlines": rows}


class ItemRequest(BaseModel):
    label: str
    date: str
    note: str = ""


@router.post("/items")
async def add_item(req: ItemRequest):
    try:
        datetime.strptime(req.date[:10], "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Date must be YYYY-MM-DD")
    if not req.label.strip():
        raise HTTPException(status_code=400, detail="Give it a label")

    data = load_accounts()
    prefs = data.setdefault("deadlines", {})
    prefs.setdefault("domains", [])
    items = prefs.setdefault("items", [])
    items.append({"label": req.label.strip(), "date": req.date[:10],
                  "note": req.note.strip()})
    save_accounts(data)
    return {"items": items}


class LabelRequest(BaseModel):
    label: str


@router.post("/items/remove")
async def remove_item(req: LabelRequest):
    data = load_accounts()
    prefs = data.setdefault("deadlines", {})
    prefs.setdefault("domains", [])
    prefs["items"] = [i for i in prefs.get("items", [])
                      if i.get("label") != req.label]
    save_accounts(data)
    return {"items": prefs["items"]}


class DomainRequest(BaseModel):
    domain: str


@router.post("/domains")
async def add_domain(req: DomainRequest):
    domain = req.domain.strip().lower().removeprefix("http://").removeprefix("https://")
    domain = domain.split("/")[0]
    if "." not in domain:
        raise HTTPException(status_code=400, detail="That doesn't look like a domain")

    data = load_accounts()
    prefs = data.setdefault("deadlines", {})
    prefs.setdefault("items", [])
    domains = prefs.setdefault("domains", [])
    if domain not in domains:
        domains.append(domain)
        save_accounts(data)
    return {"domains": domains}


@router.post("/domains/remove")
async def remove_domain(req: DomainRequest):
    data = load_accounts()
    prefs = data.setdefault("deadlines", {})
    prefs.setdefault("items", [])
    prefs["domains"] = [d for d in prefs.get("domains", [])
                        if d != req.domain.strip().lower()]
    save_accounts(data)
    _cache.pop(req.domain.strip().lower(), None)
    return {"domains": prefs["domains"]}

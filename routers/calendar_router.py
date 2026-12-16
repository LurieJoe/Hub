"""Calendar tile backend — every configured source, merged into one list.

Sources are read concurrently and cached briefly: a CalDAV round trip costs
real time, and the tile re-renders on a timer to keep "starts in 12 min"
honest, which shouldn't mean hammering the server.

One slow or broken source never hides the others. Each reports its own status,
and the tile shows those alongside the events it did get.
"""

import asyncio
import logging
import re
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import load_accounts, save_accounts
from credentials import KEYCHAIN_SERVICE, store_secret
from providers import calendar_sources

router = APIRouter(prefix="/api/calendar", tags=["calendar"])
logger = logging.getLogger("hub")

_CACHE_TTL = 120
_cache: dict[str, tuple[float, list[dict]]] = {}

DEFAULT_SOURCES = [{"id": "macos", "type": "macos", "label": "Mac"}]


def _prefs() -> dict:
    prefs = load_accounts().get("calendar", {}) or {}
    prefs.setdefault("days", 3)
    prefs.setdefault("exclude", [])
    if not prefs.get("sources"):
        # Anyone upgrading from the single-source version gets the Mac source.
        prefs["sources"] = [dict(s) for s in DEFAULT_SOURCES]
    return prefs


def _slug(text: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return base or "calendar"


def _read_source(cfg: dict, days: int) -> tuple[list[dict], str]:
    """Events for one source, with its cache. Returns (events, error)."""
    key = f"{cfg.get('id')}:{days}"
    hit = _cache.get(key)
    if hit and (time.time() - hit[0]) < _CACHE_TTL:
        return hit[1], ""

    try:
        source = calendar_sources.build(cfg)
        events = source.events(days)
    except calendar_sources.SourceError as e:
        return [], str(e)
    except Exception as e:
        logger.warning("[calendar:%s] %s", cfg.get("id"), e)
        return [], str(e)

    _cache[key] = (time.time(), events)
    return events, ""


@router.get("/events")
async def events(days: int | None = None, refresh: bool = False):
    prefs = _prefs()
    span = days or int(prefs.get("days", 3))
    configured = [s for s in prefs["sources"] if s.get("enabled", True)]

    if refresh:
        _cache.clear()

    results = await asyncio.gather(
        *[asyncio.to_thread(_read_source, cfg, span) for cfg in configured])

    # Hiding a calendar is applied here, after the per-source caches, so it
    # takes effect immediately and works the same for every source type —
    # each source only knows about its own config, not this preference.
    hidden = {e.lower() for e in prefs.get("exclude", [])}

    merged: list[dict] = []
    status = []
    for cfg, (items, error) in zip(configured, results):
        kept = [e for e in items if (e.get("calendar") or "").lower() not in hidden]
        merged.extend(kept)
        status.append({
            "id": cfg.get("id"),
            "label": cfg.get("label", cfg.get("id")),
            "type": cfg.get("type"),
            "ok": not error,
            "detail": error or (
                f"{len(kept)} event(s)" if len(kept) == len(items)
                else f"{len(kept)} event(s), {len(items) - len(kept)} hidden"),
            "count": len(kept),
        })

    merged.sort(key=lambda e: (e["day"], not e["all_day"], e["start"]))
    legend = _assign_distinct_colors(merged)

    return {"events": merged, "days": span,
            "sources": status, "legend": legend}


def _assign_distinct_colors(events: list[dict]) -> list[dict]:
    """Make sure no two calendars share a color, and name them unambiguously.

    Color-coding only works if the colors differ. Two calendars can easily
    collide — a server-published color can match one we assigned, two accounts
    can both call a calendar green, and the same person often uses one color
    scheme in several places. So keep each calendar's own color where it's
    unique and move the later claimant to a free palette entry.

    Names collide too: "Lurie Labs" on the Mac and "Lurie Labs" on IONOS are
    different calendars. Where a name appears under more than one source, the
    legend qualifies it with the source.
    """
    order: list[str] = []
    info: dict[str, dict] = {}
    for ev in events:
        key = f"{ev.get('source_id','')}|{ev.get('calendar','')}"
        if key not in info:
            order.append(key)
            info[key] = {
                "source": ev.get("source_label", ""),
                "calendar": ev.get("calendar", ""),
                "color": ev.get("color", ""),
            }

    taken: set[str] = set()
    for key in order:
        color = (info[key]["color"] or "").lower()
        if color and color not in taken:
            taken.add(color)
            info[key]["color"] = color
            continue
        spare = next((c for c in calendar_sources.PALETTE if c.lower() not in taken),
                     None)
        if spare is None:
            # More calendars than palette entries: derive a shade that is at
            # least distinct from everything already used.
            spare = calendar_sources.palette_color(key + str(len(taken)))
        info[key]["color"] = spare.lower()
        taken.add(spare.lower())

    for ev in events:
        key = f"{ev.get('source_id','')}|{ev.get('calendar','')}"
        if key in info:
            ev["color"] = info[key]["color"]

    name_counts: dict[str, int] = {}
    for key in order:
        name_counts[info[key]["calendar"]] = name_counts.get(info[key]["calendar"], 0) + 1

    legend = []
    for key in order:
        entry = dict(info[key])
        if name_counts.get(entry["calendar"], 0) > 1 and entry["source"]:
            entry["display"] = f"{entry['source']} · {entry['calendar']}"
        else:
            entry["display"] = entry["calendar"] or entry["source"]
        legend.append(entry)
    return legend


@router.get("/sources")
async def sources():
    prefs = _prefs()
    out = []
    for cfg in prefs["sources"]:
        entry = {k: cfg.get(k) for k in
                 ("id", "type", "label", "url", "username", "color")}
        entry["enabled"] = cfg.get("enabled", True)
        out.append(entry)

    accounts = [{"id": a["id"], "label": a.get("label", a["id"]),
                 "address": a.get("address", ""),
                 "secret_ref": a.get("secret_ref", a["id"])}
                for a in load_accounts().get("mail", [])
                if a.get("provider") == "imap"]
    return {"sources": out, "mail_accounts": accounts}


class NewSource(BaseModel):
    label: str
    url: str
    # "caldav" needs credentials; "ics" is an anonymous published feed.
    type: str = "caldav"
    username: str = ""
    password: str = ""
    # Reuse an existing mail account's stored password instead of typing it again.
    link_account: str = ""
    color: str = ""


@router.post("/sources")
async def add_source(req: NewSource):
    kind = (req.type or "caldav").strip().lower()
    # Store feeds in the form they're actually fetched in, so the stored config
    # and the duplicate check never disagree about what a URL is.
    if kind == "ics":
        req.url = calendar_sources.IcsSource._normalize_url(req.url)
    if kind not in ("caldav", "ics"):
        raise HTTPException(status_code=400, detail=f"Unknown calendar type '{kind}'")
    if not req.url.strip():
        raise HTTPException(
            status_code=400,
            detail=("A published calendar link is required" if kind == "ics"
                    else "A CalDAV URL is required"))

    data = load_accounts()
    prefs = data.setdefault("calendar", {})
    prefs.setdefault("days", 3)
    prefs.setdefault("exclude", [])
    existing = prefs.setdefault("sources", [dict(s) for s in DEFAULT_SOURCES])

    # The same feed added twice shows every event twice, which reads as a bug
    # in the calendar rather than a double-add.
    def _same_feed(a: str, b: str) -> bool:
        def norm(u: str) -> str:
            u = calendar_sources.IcsSource._normalize_url(u or "")
            return u.rstrip("/").lower()
        return bool(a) and norm(a) == norm(b)

    clash = next((s for s in existing if _same_feed(s.get("url", ""), req.url)), None)
    if clash:
        raise HTTPException(
            status_code=409,
            detail=f"That calendar is already connected as "
                   f"'{clash.get('label', clash.get('id'))}'.")

    source_id = _slug(req.label or req.url)
    base, n = source_id, 2
    while any(s.get("id") == source_id for s in existing):
        source_id = f"{base}-{n}"
        n += 1

    username, secret_ref = "", ""
    if kind == "ics":
        # A published feed is anonymous: nothing to authenticate, nothing to
        # store. Skipping the credential path entirely is the point of it.
        pass
    elif req.link_account:
        username = req.username.strip()
        linked = next((a for a in data.get("mail", [])
                       if a.get("id") == req.link_account), None)
        if not linked:
            raise HTTPException(status_code=404,
                                detail=f"No mail account '{req.link_account}'")
        secret_ref = linked.get("secret_ref", linked["id"])
        username = username or linked.get("username") or linked.get("address", "")
    else:
        username = req.username.strip()
        if not req.password:
            raise HTTPException(
                status_code=400,
                detail="Enter a password, or link this to a mail account whose "
                       "password is already saved")
        secret_ref = source_id
        if not store_secret(secret_ref, req.password):
            raise HTTPException(
                status_code=500,
                detail="Could not write the password to your Keychain. Add it with: "
                       f'security add-generic-password -s "{KEYCHAIN_SERVICE}" '
                       f'-a "{secret_ref}" -w')

    cfg = {
        "id": source_id,
        "type": kind,
        "label": req.label.strip() or source_id,
        "url": req.url.strip(),
        "enabled": True,
    }
    if kind == "caldav":
        cfg["username"] = username
        cfg["secret_ref"] = secret_ref
    if req.color.strip():
        cfg["color"] = req.color.strip()

    # Prove it works before saving — a source that 401s is worse than none.
    ok, detail = await asyncio.to_thread(calendar_sources.build(cfg).check)
    if not ok:
        raise HTTPException(status_code=400, detail=f"Couldn't connect: {detail}")

    existing.append(cfg)
    save_accounts(data)
    _cache.clear()
    return {"id": source_id, "label": cfg["label"], "detail": detail}


class SourceRef(BaseModel):
    id: str


@router.post("/sources/remove")
async def remove_source(req: SourceRef):
    data = load_accounts()
    prefs = data.setdefault("calendar", {})
    prefs["sources"] = [s for s in prefs.get("sources", [])
                        if s.get("id") != req.id]
    save_accounts(data)
    _cache.clear()
    return {"sources": prefs["sources"]}


@router.get("/calendars")
async def calendars():
    """Every calendar across every source, and whether each is being shown.

    This is what answers "my account is connected, so why don't its events
    appear" — a source can be healthy while one of its calendars is switched
    off or simply empty for the window being shown.
    """
    prefs = _prefs()
    excluded = {e.lower() for e in prefs.get("exclude", [])}
    out, errors = [], []
    for cfg in prefs["sources"]:
        label = cfg.get("label", cfg.get("id"))
        if not cfg.get("enabled", True):
            continue
        try:
            source = calendar_sources.build(cfg)
            for cal in await asyncio.to_thread(source.calendars):
                out.append({**cal, "source": label,
                            "source_id": cfg.get("id"),
                            "shown": cal["title"].lower() not in excluded})
        except Exception as e:
            logger.debug("[calendar:%s] %s", cfg.get("id"), e)
            # A source that can't be read is the likeliest reason a calendar is
            # missing, so say so rather than returning a quietly short list.
            errors.append({"source": label, "error": str(e)})
    return {"calendars": out, "errors": errors,
            "days": prefs.get("days", 3)}


class CalendarPrefs(BaseModel):
    exclude: list[str] | None = None
    days: int | None = None


@router.post("/prefs")
async def set_prefs(req: CalendarPrefs):
    """Which calendars to show, and how far ahead to look."""
    data = load_accounts()
    prefs = data.setdefault("calendar", {})
    prefs.setdefault("sources", [dict(s) for s in DEFAULT_SOURCES])

    if req.exclude is not None:
        prefs["exclude"] = [e for e in req.exclude if e.strip()]
    if req.days is not None:
        # One day is the floor; beyond a few weeks the tile stops being a
        # dashboard and the feeds get slow.
        prefs["days"] = max(1, min(60, req.days))

    save_accounts(data)
    _cache.clear()
    return {"ok": True, "exclude": prefs.get("exclude", []),
            "days": prefs.get("days", 3)}

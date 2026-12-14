"""Calendar sources — the Mac's own calendars plus any number of CalDAV accounts.

A source is one place events come from. Two kinds exist today:

  macos   the Mac's local calendars, via EventKit (see macos_calendar.py)
  caldav  anything speaking CalDAV — IONOS webmail, Fastmail, Nextcloud, a
          self-hosted Radicale

There's deliberately no IONOS-specific code. IONOS publishes a *per-mailbox*
CalDAV address that you copy out of webmail rather than one fixed server URL, so
hardcoding a provider would buy nothing and would have to be redone for the next
one. A pasted URL plus credentials covers IONOS and everything else.

Colour: a calendar's own colour is used when the source publishes one — EventKit
always does, and CalDAV servers often do via the Apple calendar-color property.
Otherwise a colour is assigned from a fixed palette by hashing the calendar's
identity, so it stays the same across restarts instead of shuffling every time
the list is re-read.
"""

import hashlib
import logging
from datetime import date, datetime, time, timedelta, timezone

from credentials import get_secret

logger = logging.getLogger("hub")

try:
    import caldav
    from caldav.elements import ical as caldav_ical
    CALDAV_AVAILABLE = True
    CALDAV_IMPORT_ERROR = ""
except Exception as e:
    CALDAV_AVAILABLE = False
    CALDAV_IMPORT_ERROR = str(e)

# Distinguishable at a glance, and readable on both the light and dark themes.
PALETTE = [
    "#1a73e8", "#217346", "#d93025", "#8430ce", "#e8710a",
    "#0b8043", "#c5221f", "#3f51b5", "#0097a7", "#a52714",
]


def palette_color(key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).digest()
    return PALETTE[digest[0] % len(PALETTE)]


def normalize_color(raw: str | None, fallback_key: str) -> str:
    """CalDAV colours arrive as #rrggbb or #rrggbbaa; drop any alpha."""
    if not raw:
        return palette_color(fallback_key)
    value = str(raw).strip()
    if value.startswith("#") and len(value) in (7, 9):
        return value[:7].lower()
    if value.startswith("#") and len(value) == 4:          # #abc
        r, g, b = value[1], value[2], value[3]
        return f"#{r}{r}{g}{g}{b}{b}".lower()
    return palette_color(fallback_key)


class SourceError(RuntimeError):
    """Carries a message meant for the tile, not a stack trace."""


# --- macOS ---------------------------------------------------------------

class MacOSSource:
    kind = "macos"

    def __init__(self, cfg: dict):
        self.id = cfg.get("id", "macos")
        self.label = cfg.get("label", "Mac")
        self.exclude = cfg.get("exclude", [])
        self.override = cfg.get("color", "")

    def events(self, days: int) -> list[dict]:
        from providers import macos_calendar
        try:
            raw = macos_calendar.events(days, self.exclude)
        except macos_calendar.CalendarUnavailable as e:
            raise SourceError(str(e))
        for ev in raw:
            ev["source_id"] = self.id
            ev["source_label"] = self.label
            if self.override:
                ev["color"] = self.override
            elif not ev.get("color"):
                ev["color"] = palette_color(f"{self.id}:{ev.get('calendar','')}")
        return raw

    def calendars(self) -> list[dict]:
        from providers import macos_calendar
        try:
            cals = macos_calendar.list_calendars()
        except macos_calendar.CalendarUnavailable as e:
            raise SourceError(str(e))
        return [{"title": c["title"],
                 "color": self.override or c["color"]
                          or palette_color(f"{self.id}:{c['title']}")}
                for c in cals]


# --- CalDAV --------------------------------------------------------------

class CalDavSource:
    kind = "caldav"

    def __init__(self, cfg: dict):
        self.id = cfg["id"]
        self.label = cfg.get("label", self.id)
        self.url = cfg["url"]
        self.username = cfg.get("username", "")
        self.secret_ref = cfg.get("secret_ref", self.id)
        self.override = cfg.get("color", "")
        self.exclude = {e.lower() for e in cfg.get("exclude", [])}

    def _password(self) -> str:
        pw = get_secret(self.secret_ref)
        if not pw:
            raise SourceError(
                f"No password stored for '{self.secret_ref}'. Add it with: "
                f'security add-generic-password -s "hub-mail" '
                f'-a "{self.secret_ref}" -w')
        return pw

    def _client(self):
        if not CALDAV_AVAILABLE:
            raise SourceError(
                "The caldav library isn't installed. Run ./setup.sh again. "
                f"[{CALDAV_IMPORT_ERROR[:100]}]")
        return caldav.DAVClient(url=self.url, username=self.username,
                                password=self._password(), timeout=20)

    def _calendars(self, client):
        """Whatever the URL points at: a principal, a calendar home, or one
        calendar collection. Try discovery, fall back to treating it as one."""
        try:
            principal = client.principal()
            found = principal.calendars()
            if found:
                return found
        except Exception as e:
            logger.debug("[cal:%s] discovery failed (%s); trying direct", self.id, e)
        try:
            return [caldav.Calendar(client=client, url=self.url)]
        except Exception as e:
            raise SourceError(f"Couldn't open that CalDAV URL: {e}")

    @staticmethod
    def _cal_name(cal, fallback: str) -> str:
        try:
            name = cal.get_display_name()
            if name:
                return str(name)
        except Exception:
            pass
        try:
            return str(cal.name) or fallback
        except Exception:
            return fallback

    def _cal_color(self, cal, name: str) -> str:
        if self.override:
            return self.override
        try:
            props = cal.get_properties([caldav_ical.CalendarColor()])
            for value in props.values():
                if value:
                    return normalize_color(value, f"{self.id}:{name}")
        except Exception:
            pass
        return palette_color(f"{self.id}:{name}")

    def events(self, days: int) -> list[dict]:
        start_local = datetime.now().astimezone().replace(
            hour=0, minute=0, second=0, microsecond=0)
        end_local = start_local + timedelta(days=max(1, days))

        try:
            client = self._client()
            calendars = self._calendars(client)
        except SourceError:
            raise
        except Exception as e:
            raise SourceError(f"Couldn't reach the calendar server: {e}")

        out: list[dict] = []
        attempted = 0
        failures: list[str] = []

        for index, cal in enumerate(calendars):
            name = self._cal_name(cal, f"Calendar {index + 1}")
            if name.lower() in self.exclude:
                continue
            attempted += 1
            color = self._cal_color(cal, name)

            try:
                # expand=True asks the server to flatten recurring events into
                # individual instances, which is far more reliable than trying
                # to interpret RRULE/EXDATE ourselves.
                results = cal.search(start=start_local, end=end_local,
                                     event=True, expand=True)
            except Exception as e:
                logger.warning("[cal:%s] search failed on %s: %s", self.id, name, e)
                failures.append(f"{name}: {e}")
                continue

            for item in results:
                parsed = self._to_event(item, name, color)
                if parsed:
                    out.append(parsed)

        # If every calendar failed, say so. Reporting "connected, 0 events" for
        # what is actually a bad password is the worst of both worlds — the tile
        # looks fine and quietly shows you nothing.
        if attempted and len(failures) == attempted:
            first = failures[0]
            if "unauthorized" in first.lower() or "authorization" in first.lower():
                raise SourceError(
                    "The server rejected those credentials. Check the username "
                    "and the saved password for this calendar.")
            raise SourceError(f"Every calendar failed to load — {first[:160]}")

        return out

    def _to_event(self, item, cal_name: str, color: str) -> dict | None:
        try:
            component = item.icalendar_component
        except Exception:
            return None
        if component is None:
            return None

        start_raw = component.get("DTSTART")
        if start_raw is None:
            return None
        start_val = start_raw.dt
        end_raw = component.get("DTEND")
        end_val = end_raw.dt if end_raw is not None else None

        # A bare date (not datetime) means an all-day event.
        all_day = isinstance(start_val, date) and not isinstance(start_val, datetime)
        if all_day:
            start_dt = datetime.combine(start_val, time.min).astimezone()
            end_dt = (datetime.combine(end_val, time.min).astimezone()
                      if isinstance(end_val, date) else None)
        else:
            start_dt = start_val if start_val.tzinfo else start_val.replace(
                tzinfo=timezone.utc)
            start_dt = start_dt.astimezone()
            if isinstance(end_val, datetime):
                end_dt = (end_val if end_val.tzinfo else
                          end_val.replace(tzinfo=timezone.utc)).astimezone()
            else:
                end_dt = None

        organizer = component.get("ORGANIZER")
        if organizer is not None:
            organizer = str(organizer)
            # ORGANIZER is a CAL-ADDRESS, almost always mailto:someone@example.com
            if organizer.lower().startswith("mailto:"):
                organizer = organizer[7:]
        else:
            organizer = ""

        now = datetime.now(timezone.utc)
        return {
            "title": str(component.get("SUMMARY") or "(no title)"),
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat() if end_dt else None,
            "all_day": all_day,
            "location": str(component.get("LOCATION") or ""),
            # DESCRIPTION carries the invite body, including meeting links.
            "notes": str(component.get("DESCRIPTION") or ""),
            "url": str(component.get("URL") or ""),
            "organizer": organizer,
            "calendar": cal_name,
            "color": color,
            "day": start_dt.date().isoformat(),
            "past": (not all_day) and end_dt is not None and end_dt < now,
            "source_id": self.id,
            "source_label": self.label,
        }

    def calendars(self) -> list[dict]:
        client = self._client()
        out = []
        for index, cal in enumerate(self._calendars(client)):
            name = self._cal_name(cal, f"Calendar {index + 1}")
            out.append({"title": name, "color": self._cal_color(cal, name)})
        return out

    def check(self) -> tuple[bool, str]:
        try:
            cals = self.calendars()
            return True, f"{len(cals)} calendar(s)"
        except SourceError as e:
            return False, str(e)
        except Exception as e:
            return False, str(e)


# --- registry ------------------------------------------------------------

KINDS = {"macos": MacOSSource, "caldav": CalDavSource}


def build(cfg: dict):
    cls = KINDS.get(cfg.get("type"))
    if cls is None:
        raise SourceError(f"Unknown calendar source type '{cfg.get('type')}'")
    return cls(cfg)

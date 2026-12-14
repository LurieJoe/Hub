"""Read the Mac's own calendars through EventKit.

Why EventKit rather than scripting Calendar.app: AppleScript can read events,
but it's slow over a date range and it expands recurring events badly — and a
"today" view that drops your recurring standup is worse than no view at all.
EventKit is the API the system itself uses, it expands recurrence correctly, and
it answers in milliseconds.

Cost of that choice: pyobjc, and a one-time permission prompt. The prompt is
attributed to whatever launched Hub (Terminal, usually), so you grant it once
and it sticks.

Everything here is macOS-only and guarded, so the module imports fine on Linux
and the tile reports why it can't help rather than taking the server down.
"""

import logging
import threading
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("hub")

try:                                    # pragma: no cover - platform dependent
    from EventKit import EKEventStore, EKEntityTypeEvent
    from Foundation import NSDate
    EVENTKIT_AVAILABLE = True
    IMPORT_ERROR = ""
except Exception as e:                  # ImportError on Linux, others on odd setups
    EVENTKIT_AVAILABLE = False
    IMPORT_ERROR = str(e)

_store = None
_access_granted: bool | None = None
_access_detail = ""


class CalendarUnavailable(RuntimeError):
    """Raised with a message meant for the user, not a stack trace."""


def _request_access(store) -> tuple[bool, str]:
    """Ask for calendar access and wait for the answer.

    The EventKit call is completion-handler based, so block on an Event rather
    than spinning a run loop. macOS 14 renamed the method; try the new one first.
    """
    done = threading.Event()
    result = {"granted": False, "error": ""}

    def handler(granted, error):
        result["granted"] = bool(granted)
        if error is not None:
            result["error"] = str(error)
        done.set()

    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestAccessToEntityType_completion_(EKEntityTypeEvent, handler)

    if not done.wait(timeout=60):
        return False, ("No answer to the calendar permission prompt. Look for a "
                       "macOS dialog, or check System Settings → Privacy & "
                       "Security → Calendars.")
    return result["granted"], result["error"]


def _get_store():
    global _store, _access_granted, _access_detail

    if not EVENTKIT_AVAILABLE:
        raise CalendarUnavailable(
            "EventKit isn't available. On macOS: "
            "pip install pyobjc-framework-EventKit  (then restart Hub). "
            f"[{IMPORT_ERROR[:120]}]")

    if _store is None:
        _store = EKEventStore.alloc().init()

    if _access_granted is None:
        _access_granted, _access_detail = _request_access(_store)

    if not _access_granted:
        raise CalendarUnavailable(
            "Hub doesn't have permission to read your calendars. Grant it in "
            "System Settings → Privacy & Security → Calendars (look for Terminal "
            "or whatever you start Hub from), then restart Hub."
            + (f" [{_access_detail[:120]}]" if _access_detail else ""))

    return _store


def _to_dt(nsdate) -> datetime | None:
    if nsdate is None:
        return None
    try:
        return datetime.fromtimestamp(nsdate.timeIntervalSince1970(), tz=timezone.utc)
    except Exception:
        return None


def _colour(cal) -> str:
    """Calendar colour as #rrggbb, so tiles can match the Calendar app."""
    try:
        c = cal.color()
        if c is None:
            return ""
        rgb = c.colorUsingColorSpaceName_("NSCalibratedRGBColorSpace") or c
        r = int(round(rgb.redComponent() * 255))
        g = int(round(rgb.greenComponent() * 255))
        b = int(round(rgb.blueComponent() * 255))
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return ""


def list_calendars() -> list[dict]:
    store = _get_store()
    out = []
    for cal in store.calendarsForEntityType_(EKEntityTypeEvent) or []:
        try:
            out.append({"title": str(cal.title()), "color": _colour(cal)})
        except Exception:
            continue
    return sorted(out, key=lambda c: c["title"].lower())


def events(days: int = 3, exclude: list[str] | None = None) -> list[dict]:
    """Events from now until the end of the (days-1)th day after today."""
    store = _get_store()
    exclude_lower = {e.lower() for e in (exclude or [])}

    now = datetime.now().astimezone()
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start_of_today + timedelta(days=max(1, days))

    calendars = [c for c in (store.calendarsForEntityType_(EKEntityTypeEvent) or [])
                 if str(c.title()).lower() not in exclude_lower]
    if not calendars:
        return []

    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_(start_of_today.timestamp()),
        NSDate.dateWithTimeIntervalSince1970_(end.timestamp()),
        calendars,
    )

    out = []
    for ev in store.eventsMatchingPredicate_(predicate) or []:
        try:
            start = _to_dt(ev.startDate())
            finish = _to_dt(ev.endDate())
            if start is None:
                continue
            local_start = start.astimezone()
            all_day = bool(ev.isAllDay())
            # The invite body is where meeting links live, so it has to come
            # through for the reader to be able to offer a Join button.
            try:
                url = ev.URL()
                url = str(url.absoluteString()) if url is not None else ""
            except Exception:
                url = ""
            try:
                organizer = ev.organizer()
                organizer = str(organizer.name()) if organizer is not None else ""
            except Exception:
                organizer = ""

            out.append({
                "title": str(ev.title() or "(no title)"),
                "start": local_start.isoformat(),
                "end": finish.astimezone().isoformat() if finish else None,
                "all_day": all_day,
                "location": str(ev.location() or ""),
                "notes": str(ev.notes() or ""),
                "url": url,
                "organizer": organizer,
                "calendar": str(ev.calendar().title()) if ev.calendar() else "",
                "color": _colour(ev.calendar()) if ev.calendar() else "",
                "day": local_start.date().isoformat(),
                "past": (not all_day) and finish is not None and finish < datetime.now(timezone.utc),
            })
        except Exception:
            continue

    out.sort(key=lambda e: (e["day"], not e["all_day"], e["start"]))
    return out

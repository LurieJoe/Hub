"""Reminders — dated things that repeat.

Deliberately separate from deadlines, because the two behave differently in the
one way that matters: a deadline is a fixed date that goes overdue and stays
overdue until you deal with it, while a reminder rolls forward to its next
occurrence once the day passes. A certificate expiring is a deadline. Invoicing
on the 1st is a reminder.

So there are no certificates or domains here, and no permanent "47 days
overdue" either.
"""

import calendar
import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import load_accounts, save_accounts

router = APIRouter(prefix="/api/reminders", tags=["reminders"])
logger = logging.getLogger("hub")

RECURRENCES = {"none", "weekly", "monthly", "quarterly", "yearly"}


def _prefs() -> dict:
    p = load_accounts().get("reminders", {}) or {}
    p.setdefault("items", [])
    return p


def _days_until(when: date) -> int:
    return (when - date.today()).days


def _urgency(days: int | None) -> str:
    if days is None:
        return "unknown"
    if days < 0:
        return "overdue"
    if days <= 3:
        return "urgent"
    if days <= 10:
        return "soon"
    return "ok"


def _add_months(when: date, months: int) -> date:
    """Shift by whole months, clamping to the end of a short month.

    A reminder anchored on the 31st has no 31st to land on in February, and
    silently skipping those months would be worse than landing on the 28th.
    """
    month_index = when.month - 1 + months
    year = when.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(when.day, last_day))


def _next_occurrence(anchor: date, recurrence: str, today: date) -> date:
    """The first occurrence on or after today."""
    if recurrence not in RECURRENCES or recurrence == "none":
        return anchor
    if anchor >= today:
        return anchor

    if recurrence == "weekly":
        weeks = ((today - anchor).days + 6) // 7
        return anchor + timedelta(weeks=weeks)

    step = {"monthly": 1, "quarterly": 3, "yearly": 12}[recurrence]

    # Every candidate is measured from the anchor, never from the previous
    # candidate. Walking forward from a clamped date drifts: a reminder set for
    # the 31st would land on Feb 28 and then stay on the 28th for good, instead
    # of returning to the 31st in March.
    months = (today.year - anchor.year) * 12 + (today.month - anchor.month)
    n = max(0, months // step - 1)
    candidate = _add_months(anchor, n * step)
    guard = 0
    while candidate < today and guard < 800:
        n += 1
        candidate = _add_months(anchor, n * step)
        guard += 1
    return candidate


def _recurrence_label(recurrence: str) -> str:
    return {"weekly": "weekly", "monthly": "monthly",
            "quarterly": "quarterly", "yearly": "yearly"}.get(recurrence, "")


@router.get("")
async def reminders():
    prefs = _prefs()
    today = date.today()
    rows = []

    for item in prefs["items"]:
        raw = item.get("date", "")
        try:
            anchor = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        recurrence = item.get("recurrence", "none")
        if recurrence not in RECURRENCES:
            recurrence = "none"
        when = _next_occurrence(anchor, recurrence, today)
        days = _days_until(when)
        rows.append({
            "kind": "item",
            "label": item.get("label", "(untitled)"),
            "note": item.get("note", ""),
            "source": item.get("source", ""),
            "date": when.isoformat(),
            "anchor": anchor.isoformat(),
            "recurrence": recurrence,
            "recurrence_label": _recurrence_label(recurrence),
            "days": days,
            "urgency": _urgency(days),
            "key": item.get("label", ""),
        })

    rows.sort(key=lambda r: (r["days"] is None, r["days"] if r["days"] is not None else 0))
    return {"reminders": rows}


class ItemRequest(BaseModel):
    label: str
    date: str
    note: str = ""
    source: str = ""
    recurrence: str = "none"


@router.post("/items")
async def add_item(req: ItemRequest):
    try:
        datetime.strptime(req.date[:10], "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Date must be YYYY-MM-DD")
    if not req.label.strip():
        raise HTTPException(status_code=400, detail="Give it a label")

    data = load_accounts()
    prefs = data.setdefault("reminders", {})
    items = prefs.setdefault("items", [])
    items.append({
        "label": req.label.strip(),
        "date": req.date[:10],
        "note": req.note.strip(),
        "source": req.source.strip(),
        "recurrence": req.recurrence if req.recurrence in RECURRENCES else "none",
    })
    save_accounts(data)
    return {"items": items}


class LabelRequest(BaseModel):
    label: str


@router.post("/items/remove")
async def remove_item(req: LabelRequest):
    data = load_accounts()
    prefs = data.setdefault("reminders", {})
    prefs["items"] = [i for i in prefs.get("items", []) if i.get("label") != req.label]
    save_accounts(data)
    return {"items": prefs["items"]}

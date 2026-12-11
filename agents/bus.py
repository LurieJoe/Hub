"""Server-Sent Events pub/sub.

Ported from daily-hub's agents/base.py — the one piece of its agent layer that
was never Windows-specific.
"""

import asyncio
import logging

logger = logging.getLogger("hub")

_subscribers: set[asyncio.Queue] = set()


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def publish(event: dict) -> None:
    """Fan an event out to every live subscriber, dropping on backpressure."""
    dead = []
    for q in _subscribers:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            dead.append(q)
        except Exception:
            dead.append(q)
    for q in dead:
        _subscribers.discard(q)

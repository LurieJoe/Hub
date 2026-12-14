"""Ports — what's listening locally, and a way to stop it.

Dev servers outlive the terminal you started them in. You come back to a
`port already in use`, or a Vite server from three branches ago is still
answering on 5173, and tracking down which process that is means lsof
plus kill plus remembering the flags. This tile does that part.

Kills are deliberately narrow (see `_killable`): a dashboard button that can
stop any process on the machine is a worse tool than one that stops the dev
server you were looking for.
"""

import asyncio
import logging
import os
import re
import signal
import subprocess
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("hub")
router = APIRouter(prefix="/api/ports", tags=["ports"])

# Ports whose number alone says what's on them. Only a hint for the label —
# nothing is decided from this.
KNOWN = {
    3000: "React / Next", 3001: "React / Next", 4000: "dev server",
    4200: "Angular", 5000: "Flask / AirPlay", 5055: "Hub (this dashboard)",
    5173: "Vite", 5174: "Vite", 5432: "PostgreSQL", 6379: "Redis",
    8000: "Django / FastAPI", 8080: "dev server", 8081: "Metro / dev server",
    8888: "Jupyter", 9000: "dev server", 27017: "MongoDB",
}

# Anything at or below this is a system service. Hub won't stop those: they
# belong to launchd, which restarts them anyway, and a dashboard is the wrong
# place to be stopping the machine's own plumbing.
SYSTEM_PORT_MAX = 1024


class KillRequest(BaseModel):
    pid: int
    port: int


def _listeners() -> list[dict]:
    """Parse `lsof` field output into one row per listening socket.

    -F gives machine-readable output: process lines (p/c/L) then the file
    lines (n) under them, which is why state carries across iterations.
    """
    try:
        proc = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-F", "pcLn"],
            capture_output=True, text=True, timeout=15,
        )
    except FileNotFoundError:
        raise HTTPException(503, "lsof isn't available on this machine.")
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "lsof took too long to answer.")

    # lsof exits 1 when it merely skipped something it couldn't read, which is
    # normal as a non-root user. Only treat it as failure if nothing came back.
    if proc.returncode != 0 and not proc.stdout.strip():
        raise HTTPException(502, "Couldn't read the listening ports.")

    rows, pid, command, user = [], None, None, None
    seen = set()
    for line in proc.stdout.splitlines():
        if not line:
            continue
        tag, value = line[0], line[1:]
        if tag == "p":
            pid, command, user = int(value), None, None
        elif tag == "c":
            command = value
        elif tag == "L":
            user = value
        elif tag == "n" and pid is not None:
            # "127.0.0.1:5055", "*:8080", "[::1]:3000"
            m = re.match(r"^(.*):(\d+)$", value)
            if not m:
                continue
            host, port = m.group(1), int(m.group(2))
            key = (pid, port)
            if key in seen:
                continue          # same process on v4 and v6 — one row is enough
            seen.add(key)
            rows.append({
                "pid": pid, "port": port, "command": command or "?",
                "user": user or "", "host": host,
                # "*" means it's reachable from the network, not just this Mac.
                "exposed": host in ("*", "0.0.0.0", "[::]"),
                "hint": KNOWN.get(port, ""),
            })

    rows.sort(key=lambda r: r["port"])
    return rows


def _killable(row: dict) -> tuple[bool, str]:
    """Whether Hub will stop this one, and why not when it won't."""
    if row["port"] <= SYSTEM_PORT_MAX:
        return False, f"system port ({row['port']})"
    if row["pid"] == os.getpid():
        return False, "this is Hub itself"
    if row["pid"] <= 1:
        return False, "system process"
    # Owned by someone else means root or a daemon. Stopping it would need
    # privileges Hub doesn't have and shouldn't ask for.
    if row["user"] and row["user"] != str(os.getuid()):
        try:
            if row["user"] != os.getlogin():
                return False, f"owned by {row['user']}"
        except OSError:
            pass
    return True, ""


@router.get("")
async def list_ports():
    rows = await asyncio.to_thread(_listeners)
    for row in rows:
        ok, reason = _killable(row)
        row["can_kill"] = ok
        row["locked"] = reason
    return {"ports": rows, "checked_at": time.time()}


@router.post("/kill")
async def kill(req: KillRequest):
    """Stop a listener. TERM first, KILL only if it ignores that.

    The pid is re-read from lsof rather than trusted from the request: pids are
    recycled, and a stale tile could otherwise aim a kill at whatever process
    inherited the number since the list was drawn.
    """
    rows = await asyncio.to_thread(_listeners)
    match = next((r for r in rows
                  if r["pid"] == req.pid and r["port"] == req.port), None)
    if not match:
        raise HTTPException(
            409, "That process isn't listening on that port any more — "
                 "the list was out of date. Refreshed.")

    ok, reason = _killable(match)
    if not ok:
        raise HTTPException(403, f"Hub won't stop that one — {reason}.")

    name = f"{match['command']} on :{match['port']}"
    try:
        os.kill(req.pid, signal.SIGTERM)
    except ProcessLookupError:
        return {"ok": True, "stopped": name, "note": "already gone"}
    except PermissionError:
        raise HTTPException(403, f"Not allowed to stop {name}.")

    # Give it a moment to shut down cleanly before forcing it.
    for _ in range(20):
        await asyncio.sleep(0.1)
        try:
            os.kill(req.pid, 0)
        except ProcessLookupError:
            return {"ok": True, "stopped": name}
        except PermissionError:
            break

    try:
        os.kill(req.pid, signal.SIGKILL)
        await asyncio.sleep(0.2)
    except ProcessLookupError:
        pass
    except PermissionError:
        raise HTTPException(403, f"{name} ignored the stop signal.")

    return {"ok": True, "stopped": name, "note": "forced"}

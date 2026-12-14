"""Hub — a tiled personal dashboard for macOS.

Successor to daily-hub. The front end's layout engine and stylesheet came across;
everything behind it is new, because daily-hub's backend was Outlook COM,
agency.exe, and Copilot CLI — none of which exist off a Microsoft-managed Windows box.
"""

import asyncio
import json
import logging
import os
import signal
import subprocess
import time

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
from sse_starlette.sse import EventSourceResponse

from agents import bus, mail_agent, registry
from config import ROOT, settings
from routers import (
    calendar_router, deadlines_router, drafts_router, files_router,
    github_router, launcher_router, mail_router, ports_router,
    reminders_router, shopify_router, tiles_router,
)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("hub")


def _free_port() -> None:
    """Kill whatever is listening on our port, so a restart never hits EADDRINUSE.

    daily-hub did this with `netstat -ano` + taskkill. On macOS, lsof answers
    directly. Killing is asynchronous, so poll until the socket is actually free.
    """
    try:
        result = subprocess.run(
            ["lsof", "-ti", f"tcp:{settings.PORT}", "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        logger.warning("Could not check port %s: %s", settings.PORT, e)
        return

    pids = [int(p) for p in (result.stdout or "").split() if p.strip().isdigit()]
    pids = [p for p in pids if p != os.getpid()]
    if not pids:
        return

    for pid in pids:
        logger.info("Port %s held by PID %s — stopping it", settings.PORT, pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError) as e:
            logger.warning("Could not stop PID %s: %s", pid, e)

    for _ in range(20):  # up to ~2s
        time.sleep(0.1)
        try:
            check = subprocess.run(
                ["lsof", "-ti", f"tcp:{settings.PORT}", "-sTCP:LISTEN"],
                capture_output=True, text=True, timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return
        if not (check.stdout or "").strip():
            return
    logger.warning("Port %s still busy after 2s", settings.PORT)


@asynccontextmanager
async def lifespan(app: FastAPI):
    accounts = registry.mail_accounts()
    logger.info("Hub starting — %d mail account(s) configured", len(accounts))
    if not accounts:
        logger.info("No mail accounts yet. Run ./setup.sh to add one.")
    mail_agent.start()
    yield
    logger.info("Hub shutting down")
    mail_agent.stop()


app = FastAPI(title="Hub", version="0.1.0", lifespan=lifespan)

app.include_router(tiles_router.router)
app.include_router(mail_router.router)
app.include_router(drafts_router.router)
app.include_router(launcher_router.router)
app.include_router(files_router.router)
app.include_router(calendar_router.router)
app.include_router(deadlines_router.router)
app.include_router(reminders_router.router)
app.include_router(ports_router.router)
app.include_router(shopify_router.router)
app.include_router(github_router.router)


@app.get("/api/events")
async def events():
    """SSE stream. Tiles subscribe once and re-render on their own account's events."""
    queue = bus.subscribe()

    async def generator():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=25)
                    yield {"event": event.get("type", "update"),
                           "data": json.dumps(event)}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
        except asyncio.CancelledError:
            pass
        finally:
            bus.unsubscribe(queue)

    return EventSourceResponse(generator())


@app.get("/api/health")
async def health():
    return JSONResponse({
        "ok": True,
        "accounts": len(registry.mail_accounts()),
        "ai": settings.AI_CMD or "disabled",
    })


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


if __name__ == "__main__":
    import uvicorn

    _free_port()
    logger.info("Hub on http://%s:%s", settings.HOST, settings.PORT)
    uvicorn.run(app, host=settings.HOST, port=settings.PORT, log_level="info")

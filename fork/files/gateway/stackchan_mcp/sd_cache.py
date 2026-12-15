"""Bacon: the robot's microSD card, seen from the gateway.

Heavy things that come out the same every time (video frame files, face
sets) are stored on the card under their SHA-256, so a second play reads
the card instead of the network. This module keeps the gateway's copies
(`cache/sd/<hex>`), lets the robot download them (GET /sd_blob/<hex>) and
upload card files back (POST /sd_in/<kind>/<name>, into `cache/sd_in/`).

    STACKCHAN_SD_DIR   where blobs and uploads live (default cache/sd under
                       the gateway's working directory)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from aiohttp import web

logger = logging.getLogger(__name__)

ROOT = Path(os.getenv("STACKCHAN_SD_DIR", "cache/sd")).resolve()
BLOBS = ROOT / "blobs"
INBOX = ROOT / "in"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
KINDS = ("p", "s")  # photos, soul backups

_lock = asyncio.Lock()  # one card transfer at a time (the robot runs one job)
# An NFC poll (nfc_run, I2C) during a card download hung the robot until it restarted: the
# first download with polls every 0.7 s, against 6 of 6 fine without (14 Dec 2026). Until
# the firmware keeps them apart, the gateway refuses NFC polls during a transfer and a moment after.
_after_transfer = 0.0
TRANSFER_TAIL_S = 4.0


card_ops = 0        # "sd" tool calls (photo, list, delete...) on their way to the robot


def transfer_busy() -> bool:
    """Card work is running or has just ended: keep NFC polls off the robot."""
    return _lock.locked() or card_ops > 0 or time.monotonic() < _after_transfer


nfc_in_flight = 0   # nfc_run calls on their way to the robot (stdio_server counts them)


async def _nfc_clear(limit_s: float = 2.0) -> None:
    end = time.monotonic() + limit_s
    while nfc_in_flight > 0 and time.monotonic() < end:
        await asyncio.sleep(0.05)


def _transfer_done() -> None:
    global _after_transfer
    _after_transfer = time.monotonic() + TRANSFER_TAIL_S
_card: dict[str, Any] = {"mounted": None, "checked": 0.0}


def _token() -> str:
    return os.getenv("STACKCHAN_TOKEN", "")


def _authorized(request: web.Request) -> bool:
    token = _token()
    return bool(token) and hmac.compare_digest(request.headers.get("Authorization", "").encode(),
                                               f"Bearer {token}".encode())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def blob_path(key: str) -> Path:
    return BLOBS / key


def store_blob(path: Path) -> str:
    """Copy a file into the blob store; returns its SHA-256 hex."""
    key = sha256_file(path)
    BLOBS.mkdir(parents=True, exist_ok=True)
    dest = blob_path(key)
    if not dest.exists():
        tmp = dest.with_suffix(".tmp")
        shutil.copyfile(path, tmp)
        tmp.replace(dest)
    return key


# ---- talking to the robot ----------------------------------------------------

async def robot_sd(gateway: Any, timeout: float = 20, **args: Any) -> dict:
    """Call the robot's self.sd tool; returns its JSON reply (or {"ok": False, "error": ...})."""
    try:
        result, error = await asyncio.wait_for(gateway.esp32.call_tool("self.sd", args), timeout)
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}
    if error:
        return {"ok": False, "error": str(error.get("message", error))}
    text = ""
    for item in (result or {}).get("content", []) if isinstance(result, dict) else []:
        text += item.get("text", "")
    try:
        return json.loads(text)
    except Exception:
        return {"ok": False, "error": text[:200] or "empty reply"}


async def card_ready(gateway: Any) -> bool:
    """Whether the robot has a mounted card (asked at most once a minute)."""
    if time.monotonic() - _card["checked"] < 60 and _card["mounted"] is not None:
        return bool(_card["mounted"])
    status = await robot_sd(gateway, op="status", timeout=8)
    _card["mounted"] = bool(status.get("mounted"))
    _card["checked"] = time.monotonic()
    return _card["mounted"]


async def wait_idle(limit_s: float = 20) -> None:
    """Wait (up to limit_s) for a card copy in progress: a live video streamed
    over one starves both (4 Dec 2026: the stream was cut at once)."""
    end = time.monotonic() + limit_s
    while _lock.locked() and time.monotonic() < end:
        await asyncio.sleep(0.5)


async def _video_quiet(limit_s: float = 30) -> bool:
    """Wait (up to limit_s) for a live video to end. A card copy needs a task
    with internal-RAM stack, and mid-video there is none: a soul backup got
    task_create_failed with 171 bytes of internal RAM left (5 Dec 2026)."""
    from . import video

    def streaming() -> bool:  # a live stream is open (not a clip being readied for the card)
        p = video._current
        return p is not None and not p.done.is_set() and bool(p.started) and not getattr(p, "from_card", False)

    end = time.monotonic() + limit_s
    while streaming() and time.monotonic() < end:
        await asyncio.sleep(1.0)
    return not streaming()


def forget_card() -> None:
    _card["checked"] = 0.0


async def robot_has(gateway: Any, rel: str) -> bool:
    reply = await robot_sd(gateway, op="has", path=rel, timeout=8)
    return bool(reply.get("exists"))


async def _wait_job(gateway: Any, path: str, limit_s: float, landed: Path | None = None) -> dict:
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        await asyncio.sleep(1.0)
        if landed is not None and landed.exists():
            # The whole upload is here (handle_in renames it only when complete). The robot
            # restarted right after sending a kept photo and never said "done"; waiting on
            # it held the brain for two minutes (14 Dec 2026).
            return {"path": path, "state": "done"}
        job = await robot_sd(gateway, op="job", timeout=8)
        if job.get("path") == path and job.get("state") in ("done", "failed"):
            return job
    return {"state": "failed", "error": "timed out"}


async def push(gateway: Any, key: str, rel: str | None = None) -> bool:
    """Make sure the robot holds blob `key` as `rel` (default c/<key>). True when it does."""
    rel = rel or f"c/{key}"
    path = blob_path(key)
    if not path.exists() or not await card_ready(gateway):
        return False
    if not await _video_quiet():
        logger.info("sd: %s waits: a video is playing", rel)
        return False
    async with _lock:
        if await robot_has(gateway, rel):
            return True
        size = path.stat().st_size
        await _nfc_clear()
        url = f"{gateway.avatar_set_base_url}/sd_blob/{key}"
        for attempt in range(30):  # the robot may be busy with another transfer
            reply = await robot_sd(gateway, op="fetch", url=url, path=rel, size=size, sha256=key)
            if reply.get("ok") or reply.get("error") != "busy":
                break
            await asyncio.sleep(2)
        if not reply.get("ok"):
            logger.info("sd: fetch %s refused: %s", rel, reply.get("error"))
            return False
        try:
            job = await _wait_job(gateway, rel, limit_s=60 + size / 100_000)
        finally:
            _transfer_done()
        ok = job.get("state") == "done"
        logger.info("sd: %s %s (%d KB)%s", "stored" if ok else "could not store", rel, size // 1024,
                    "" if ok else f": {job.get('error')}")
        return ok


async def pull(gateway: Any, rel: str, kind: str, name: str, limit_s: float = 120) -> Path | None:
    """Have the robot upload card file `rel`; returns where it landed on this computer."""
    if kind not in KINDS or not NAME.match(name):
        return None
    if not await _video_quiet():
        logger.info("sd: %s waits: a video is playing", rel)
        return None
    dest = INBOX / kind / name
    async with _lock:
        dest.unlink(missing_ok=True)   # an old copy must not pass for this upload
        await _nfc_clear()
        url = f"{gateway.avatar_set_base_url}/sd_in/{kind}/{name}"
        reply = await robot_sd(gateway, op="upload", path=rel, url=url)
        if not reply.get("ok"):
            logger.info("sd: upload %s refused: %s", rel, reply.get("error"))
            return None
        try:
            job = await _wait_job(gateway, rel, limit_s, landed=dest)
        finally:
            _transfer_done()
    return dest if job.get("state") == "done" and dest.exists() else None


# ---- HTTP: the robot's side ----------------------------------------------------

async def handle_blob(request: web.Request) -> web.StreamResponse:
    if not _authorized(request):
        return web.Response(status=401, text="unauthorized")
    key = request.match_info.get("key", "")
    path = blob_path(key)
    if not HEX64.match(key) or not path.is_file():
        return web.Response(status=404, text="no such blob")
    return web.FileResponse(path, headers={"Content-Type": "application/octet-stream"})


async def handle_in(request: web.Request) -> web.Response:
    if not _authorized(request):
        return web.Response(status=401, text="unauthorized")
    kind, name = request.match_info.get("kind", ""), request.match_info.get("name", "")
    if kind not in KINDS or not NAME.match(name):
        return web.Response(status=400, text="bad name")
    folder = INBOX / kind
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / (name + ".part")
    size = 0
    with open(tmp, "wb") as f:
        async for chunk in request.content.iter_chunked(1 << 16):
            f.write(chunk)
            size += len(chunk)
    tmp.replace(folder / name)
    logger.info("sd: received %s/%s (%d KB)", kind, name, size // 1024)
    return web.Response(text="ok")


def add_routes(app: web.Application) -> None:
    app.router.add_get("/sd_blob/{key}", handle_blob)
    app.router.add_post("/sd_in/{kind}/{name}", handle_in)

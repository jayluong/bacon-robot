"""The robot's microSD card, from the brain's side.

- keep_photo     a photo kept on the card (p/<name>.jpg) and copied into photos/
- guard_burst    sentry mode: a quick burst of photos onto the card first
- sync_photos    copies any card photo that is not in photos/ yet
- soul           the profile folder (memory, reminders, voice enrolment,
                 personality, settings), packed, encrypted and kept on the
                 card as s/soul-<time>.bin, the newest SOUL_KEEP of them.
                 The key lives in the robot's own settings (and a copy in
                 state/soul.key here), never on the card, so a card on its
                 own is unreadable. A new brain restores from the robot:
                 python tools/soul.py restore

All of it goes through the gateway tools sd, sd_put and sd_get.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import io
import logging
import os
import secrets
import shutil
import tarfile
from pathlib import Path

import paths

log = logging.getLogger("bacon.sdcard")

PHOTOS = paths.PHOTOS_DIR
PROFILE = paths.PROFILE
SONGS = paths.PROFILE / "songs"   # sounds.SONGS_DIR
KEY_FILE = paths.STATE_DIR / "soul.key"
SOUL_KEEP = 10
MAGIC = b"LTSOUL1\n"
INBOX = Path(os.environ.get("STACKCHAN_SD_DIR", "cache/sd")).resolve() / "in"


async def _sd(call, mcp, **args) -> dict:
    try:
        return await call(mcp, "sd", **args)
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}


async def card_ok(call, mcp) -> bool:
    return bool((await _sd(call, mcp, op="status")).get("mounted"))


# ---- photos ------------------------------------------------------------------

async def keep_photo(call, mcp, label: str = "") -> str:
    """Capture onto the card and copy into photos/. Returns the local file ('' on failure)."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(c for c in label.lower().replace(" ", "-") if c.isalnum() or c == "-")[:30]
    name = f"keep-{stamp}" + (f"-{safe}" if safe else "")
    shot = await _sd(call, mcp, op="photo", name=name)
    if not shot.get("ok"):
        # No card (a new robot has none): keep an ordinary photo on the computer instead.
        log.info("keep photo: %s; keeping it on the computer", shot.get("error"))
    # The computer's copy is a second, ordinary photo taken straight after, not a download
    # from the card: downloads from the card restarted the robot (interrupt watchdog) about
    # one time in five on 14 Dec 2026, while saving to the card never did.
    photo = await call(mcp, "take_photo", question=label or "a photo to keep")
    src = Path(photo.get("image_path") or "")
    if not photo.get("image_path") or not src.is_file():
        return shot.get("path", "") if shot.get("ok") else ""
    PHOTOS.mkdir(parents=True, exist_ok=True)
    dest = PHOTOS / (f"card-{name}.jpg" if shot.get("ok") else f"{name}.jpg")
    shutil.copyfile(src, dest)
    return str(dest)


async def guard_burst(call, mcp, why: str, count: int = 3) -> list[str]:
    """Sentry: photos straight onto the card, before anything else happens."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    kept = []
    for i in range(count):
        shot = await _sd(call, mcp, op="photo", name=f"guard-{stamp}-{why}-{i + 1}")
        if shot.get("ok"):
            kept.append(shot["path"])
        await asyncio.sleep(0.3)
    log.info("guard: %d photo(s) on the card", len(kept))
    return kept


async def _bring_home(call, mcp, card_path: str) -> str:
    name = Path(card_path).name
    got = await call(mcp, "sd_get", path=card_path, kind="p", save_as=name)
    if not got.get("ok"):
        return ""
    PHOTOS.mkdir(parents=True, exist_ok=True)
    dest = PHOTOS / f"card-{name}"
    shutil.move(got["file"], dest)
    return str(dest)


async def sync_photos(call, mcp) -> int:
    """Copy card photos that are not in photos/ yet. Returns how many came over.
    Off unless BACON_SD_SYNC=1: card downloads restarted the robot (see keep_photo)."""
    if os.environ.get("BACON_SD_SYNC", "0") != "1":
        return 0
    listing = await _sd(call, mcp, op="list", path="p")
    if not listing.get("ok"):
        return 0
    have = {p.name for p in PHOTOS.glob("card-*")} if PHOTOS.exists() else set()
    moved = 0
    for entry in listing.get("entries", []):
        name = entry.get("name", "")
        if not name.endswith(".jpg") or f"card-{name}" in have:
            continue
        if await _bring_home(call, mcp, f"p/{name}"):
            moved += 1
    if moved:
        log.info("photos: %d copied from the card", moved)
    return moved


# ---- soul ----------------------------------------------------------------------

def _pack() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(PROFILE.rglob("*")):
            skip = path.name in ("soul.key", "soul.tmp", "soul.last") or "__pycache__" in path.parts
            if PHOTOS in path.parents:  # photos stay out: they go to the card as photos already
                skip = True
            if SONGS in path.parents:
                # Songs stay out too: 3.5 MB of them made every backup a minute-long
                # transfer that held up every other robot call (12 Dec 2026: a head
                # stroke answered 63 s late, two minutes after a brain restart).
                skip = True
            if path.is_file() and not skip:
                tar.add(path, arcname=str(path.relative_to(PROFILE)))
    return buf.getvalue()


def _encrypt(key: bytes, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def _decrypt(key: bytes, blob: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(MAGIC):
        raise ValueError("not a soul backup")
    nonce = blob[len(MAGIC):len(MAGIC) + 12]
    return AESGCM(key).decrypt(nonce, blob[len(MAGIC) + 12:], MAGIC)


async def soul_key(call, mcp, create: bool = True) -> bytes | None:
    """The backup key: the robot's copy wins; made once if neither side has one."""
    robot = (await _sd(call, mcp, op="soul_key_get")).get("value", "")
    local = KEY_FILE.read_text().strip() if KEY_FILE.exists() else ""
    key = robot or local
    if not key and create:
        key = secrets.token_hex(32)
    if not key:
        return None
    if robot != key:
        await _sd(call, mcp, op="soul_key_set", value=key)
    if local != key:
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEY_FILE.write_text(key)
        KEY_FILE.chmod(0o600)
    return bytes.fromhex(key)


async def soul_backup(call, mcp, force: bool = False) -> str:
    """Put an encrypted copy of the profile on the card. Returns its card path, or '' if unchanged/failed."""
    if not await card_ok(call, mcp):
        return ""
    packed = await asyncio.to_thread(_pack)
    digest = hashlib.sha256(packed).hexdigest()
    last = paths.STATE_DIR / "soul.last"
    if not force and last.exists() and last.read_text().strip() == digest:
        return ""
    key = await soul_key(call, mcp)
    blob = await asyncio.to_thread(_encrypt, key, packed)
    tmp = paths.STATE_DIR / "soul.tmp"
    tmp.write_bytes(blob)
    card_path = f"s/soul-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.bin"
    try:
        put = await call(mcp, "sd_put", file=str(tmp), path=card_path)
    finally:
        tmp.unlink(missing_ok=True)
    if not put.get("ok"):
        log.info("soul: backup failed: %s", put)
        return ""
    last.write_text(digest)
    listing = await _sd(call, mcp, op="list", path="s")
    souls = sorted(e["name"] for e in listing.get("entries", []) if e.get("name", "").startswith("soul-"))
    for old in souls[:-SOUL_KEEP]:
        await _sd(call, mcp, op="delete", path=f"s/{old}")
    log.info("soul: backed up to %s (%d KB)", card_path, len(blob) // 1024)
    return card_path


async def soul_list(call, mcp) -> list[str]:
    listing = await _sd(call, mcp, op="list", path="s")
    return sorted(e["name"] for e in listing.get("entries", []) if e.get("name", "").startswith("soul-"))


async def soul_restore(call, mcp, name: str = "", into: Path | None = None) -> Path:
    """Unpack a soul from the card (the newest unless named) into `into` (default: the profile)."""
    souls = await soul_list(call, mcp)
    if not souls:
        raise RuntimeError("no soul backups on the card")
    name = name or souls[-1]
    key = await soul_key(call, mcp, create=False)
    if key is None:
        raise RuntimeError("the robot has no soul key")
    got = await call(mcp, "sd_get", path=f"s/{name}", kind="s", save_as=name)
    if not got.get("ok"):
        raise RuntimeError(f"could not copy {name} from the card")
    packed = _decrypt(key, Path(got["file"]).read_bytes())
    Path(got["file"]).unlink(missing_ok=True)
    target = Path(into or PROFILE)
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as tar:
        tar.extractall(target, filter="data")
    return target

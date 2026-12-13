"""Bacon: play a video on the robot's screen.

The robot's firmware (StackChanBoard::RunVideo) opens one HTTP response from
this gateway and reads JPEG frames from it, each prefixed with its length as
a little-endian uint32, and draws them over the face. ffmpeg turns any file
or http(s) URL into those frames at the robot's size and pace. The sound, if
wanted, goes down the normal speech path at the same time.

Frames are sent newest-first: when the robot or the Wi-Fi falls behind, old
frames are dropped rather than queued, so the picture never lags the sound
by more than a frame or two.

Tunables: STACKCHAN_VIDEO_FPS (10), STACKCHAN_VIDEO_WIDTH (320, or 160 for
double-size pixels and a higher frame rate), STACKCHAN_VIDEO_QUALITY (ffmpeg
-q:v, 2 best to 31 worst, default 9), STACKCHAN_VIDEO_DELAY_MS (hold the
picture back to line up with the sound, default 250),
STACKCHAN_VIDEO_MAX_S (longest play, default 600).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import socket
import struct
import time
from pathlib import Path
from typing import Any

from aiohttp import web

from . import sd_cache

logger = logging.getLogger(__name__)

FPS = max(1, min(25, int(os.getenv("STACKCHAN_VIDEO_FPS", "10"))))
WIDTH = 160 if os.getenv("STACKCHAN_VIDEO_WIDTH", "320") == "160" else 320
QUALITY = max(2, min(31, int(os.getenv("STACKCHAN_VIDEO_QUALITY", "9"))))
DELAY_S = max(0, int(os.getenv("STACKCHAN_VIDEO_DELAY_MS", "250"))) / 1000.0
# Bacon: the robot keeps this much video in hand and shows each frame on
# its own clock, so a Wi-Fi stall shorter than it is never seen (0 = the old
# newest-frame-only stream). The sound starts this much later to match.
BUFFER_S = max(0, min(5000, int(os.getenv("STACKCHAN_VIDEO_BUFFER_MS", "2000")))) / 1000.0
# Only real videos get the buffer. Short clips (a slot spin, the eight ball)
# are timed by the brain, which says its line when the clip should be over;
# 2 s late, the next clip cut the spin's ending (5 Dec 2026).
BUFFER_MIN_S = float(os.getenv("STACKCHAN_VIDEO_BUFFER_MIN_S", "20"))
SHORT_BUFFER_S = float(os.getenv("STACKCHAN_VIDEO_SHORT_BUFFER_MS", "400")) / 1000.0  # what short clips get instead
MAX_S = max(1, int(os.getenv("STACKCHAN_VIDEO_MAX_S", "600")))
MAX_JPEG = 96 * 1024
# Bacon: clips this short go to the SD card first (a few seconds' copy);
# longer ones play live at once and are copied afterwards if small enough.
# 4 Dec 2026: at 120 s a downloaded YouTube clip spent a minute copying
# over weak Wi-Fi, nothing played, and the last picture stayed up.
CARD_FIRST_S = float(os.getenv("STACKCHAN_VIDEO_CARD_FIRST_S", "8"))
# Bacon: play videos from the robot's SD card (and copy them there after a
# live play). Off by default: measured 7 Dec 2026, card playback took the
# robot's internal RAM from 19 KB free to 1.2 KB (largest block under 1 KB)
# and showed 85% of frames, against 9.8 KB free and 97% for a live stream.
VIDEO_FROM_CARD = os.getenv("STACKCHAN_VIDEO_FROM_CARD", "0") == "1"
CARD_FIRST_MAX_BYTES = 1_000_000
CARD_MAX_BYTES = int(os.getenv("STACKCHAN_VIDEO_CARD_MAX_MB", "3")) * 1_000_000  # the firmware's kVideoMaxJpeg
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class _Play:
    def __init__(self, source: str, seconds: float, sound: bool, fps: int = 0, mic: bool = False,
                 loop: bool = False) -> None:
        self.id = secrets.token_hex(8)
        self.token = secrets.token_urlsafe(32)
        self.source = source
        self.seconds = seconds
        self.sound = sound
        self.still = source.lower().endswith(IMAGE_TYPES)
        self.fps = max(1, min(25, int(fps))) if fps else (2 if self.still else FPS)
        self.loop = loop  # play the clip again and again until `seconds` is up
        self.mic = mic  # leave the microphone open (cards and stills: little data, no sound)
        self.stop = asyncio.Event()
        self.done = asyncio.Event()
        self.started = 0.0
        self.sent = 0
        self.made = 0
        self.error = ""
        self.audio_task: asyncio.Task | None = None


_current: _Play | None = None


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg") or next(
        (p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if os.path.exists(p)), None)


def _valid_source(source: str) -> bool:
    return source.startswith(("http://", "https://")) or os.path.isfile(source)


def state() -> dict[str, Any]:
    p = _current
    if p is None or p.done.is_set():
        return {"playing": False}
    return {"playing": True, "source": p.source, "seconds": round(time.monotonic() - p.started, 1) if p.started else 0,
            "frames_sent": p.sent}


async def stop(gateway: Any = None) -> dict[str, Any]:
    """Stop the video that is playing, if any."""
    p = _current
    if p is None or p.done.is_set():
        return {"ok": True, "playing": False}
    p.stop.set()
    if gateway is not None:
        try:  # in case the stream is stuck: tell the robot directly
            await gateway.esp32.send_avatar_set_fetch(url="", token="", mode="video_stop",
                                                      checksum=f"video-stop:{p.id}", expected_size=0, timeout=3)
        except Exception:
            pass
    try:
        await asyncio.wait_for(p.done.wait(), timeout=5)
    except asyncio.TimeoutError:
        pass
    return {"ok": True, "playing": False, "frames_sent": p.sent}


async def release(gateway: Any) -> None:
    """Give the screen back to the face now (after a video played with hold)."""
    try:
        await gateway.esp32.send_avatar_set_fetch(url="", token="", mode="video_release",
                                                  checksum=f"video-release:{secrets.token_hex(4)}", expected_size=0, timeout=3)
    except Exception:
        pass


async def play(gateway: Any, source: str, seconds: float | None = None, sound: bool = True,
               fps: int = 0, mic: bool = False, loop: bool = False, hold: bool = False) -> dict[str, Any]:
    """Start a video on the robot. Returns once the robot has opened the stream.
    A picture file (png, jpg) is held on the screen for `seconds` (default 10)."""
    global _current
    if ffmpeg_path() is None:
        return {"ok": False, "error": "ffmpeg is not installed on this computer"}
    source = os.path.expanduser(str(source or "").strip())
    if not _valid_source(source):
        return {"ok": False, "error": f"not a file or an http(s) address: {source[:120]}"}
    await stop(gateway)
    still = source.lower().endswith(IMAGE_TYPES)
    p = _Play(source, min(float(seconds or (10 if still else MAX_S)), MAX_S), bool(sound) and not still, fps, bool(mic), bool(loop))
    _current = p
    # Bacon: a local clip the robot already holds on its SD card plays
    # from there; any other local clip is put on the card after this play.
    key = None
    if VIDEO_FROM_CARD and not source.startswith(("http://", "https://")):
        try:
            key = await asyncio.to_thread(_render_key, p)
            entry = _index().get(key)
            if await sd_cache.card_ready(gateway):
                if entry and not await sd_cache.robot_has(gateway, f"c/{entry['blob']}"):
                    entry = None  # the card lost it (cleared, swapped): put it back
                if entry is None and (p.still or p.loop or p.seconds <= CARD_FIRST_S):
                    # Short clips go to the card first and play from there: a
                    # few seconds' wait, then smooth (live streaming is the
                    # robot's tightest memory moment).
                    entry = await asyncio.wait_for(_prepare_on_card(gateway, p, key, CARD_FIRST_MAX_BYTES), timeout=20)
                if entry:
                    return await _play_from_card(gateway, p, entry, hold)
        except Exception as exc:
            logger.info("video: card check failed: %r", exc)
    await sd_cache.wait_idle(20)
    url = f"{gateway.avatar_set_base_url}/video/{p.id}"
    buf_s = BUFFER_S if p.seconds > BUFFER_MIN_S else min(BUFFER_S, SHORT_BUFFER_S)
    if buf_s and not p.loop and not p.still:
        url += f"?buf={int(buf_s * 1000)}&fps={p.fps}"
    for attempt in range(6):
        reply = await gateway.esp32.send_avatar_set_fetch(url=url, token=p.token, mode="video_hold" if hold else "video",
                                                          checksum=f"video:{p.id}:{attempt}", expected_size=0, timeout=10)
        if reply.get("ok") or reply.get("error") != "video_busy":
            break
        await asyncio.sleep(0.4)  # the robot is still putting the last video away
    if not reply.get("ok"):
        p.done.set()
        err = str(reply.get("error") or "the robot did not open the stream")
        if "unknown" in err or "mode" in err or err == "device_timeout":
            err += " (this needs the firmware build with video support)"
        return {"ok": False, "error": err}
    if key is not None:
        asyncio.create_task(_cache_later(gateway, p, key))
    return {"ok": True, "playing": True, "source": source, "fps": p.fps, "width": WIDTH, "sound": p.sound}


# ---- Bacon: clips on the robot's SD card ---------------------------------

_file_sha: dict[tuple, str] = {}


def _index_path():
    return sd_cache.ROOT / "video-index.json"


def _index() -> dict:
    try:
        return json.loads(_index_path().read_text())
    except Exception:
        return {}


def _index_put(key: str, entry: dict) -> None:
    data = _index()
    data[key] = entry
    _index_path().parent.mkdir(parents=True, exist_ok=True)
    tmp = _index_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(_index_path())


def _render_key(p: _Play) -> str:
    """Names one rendering of a clip: its bytes plus everything that changes the frames."""
    st = os.stat(p.source)
    ident = (p.source, st.st_size, st.st_mtime_ns)
    if ident not in _file_sha:
        _file_sha[ident] = sd_cache.sha256_file(Path(p.source))
    span = "full" if (p.loop or p.still) else f"{p.seconds:g}"
    raw = f"v1|{_file_sha[ident]}|{p.fps}|{WIDTH}|{QUALITY}|{span}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def _render_file(p: _Play, out: Path) -> int:
    """Write the clip's frames, length-prefixed as the robot reads them. Returns the frame count."""
    w, h = WIDTH, WIDTH * 3 // 4
    fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
    args = ["-i", p.source, "-an", "-vf", fit, "-frames:v", "1", "-q:v", "4"] if p.still else \
        [*(() if p.loop else ("-t", str(p.seconds))), "-i", p.source, "-an", "-vf", f"fps={p.fps},{fit}",
         "-q:v", str(QUALITY)]
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", *args,
        "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-f", "image2pipe", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    data, _ = await proc.communicate()
    frames = 0
    with open(out, "wb") as f:
        at = 0
        while True:
            start = data.find(b"\xff\xd8", at)
            end = data.find(b"\xff\xd9", start + 2) if start >= 0 else -1
            if end < 0:
                break
            jpeg = data[start:end + 2]
            at = end + 2
            if len(jpeg) <= MAX_JPEG:
                f.write(struct.pack("<I", len(jpeg)) + jpeg)
                frames += 1
    return frames


async def _prepare_on_card(gateway: Any, p: _Play, key: str, max_bytes: int = CARD_MAX_BYTES) -> dict | None:
    """Render the clip and store it on the robot's card. Returns its index entry, or None
    (also when the rendering is over max_bytes: too slow to copy over Wi-Fi)."""
    tmp = sd_cache.ROOT / f"render-{key[:16]}.tmp"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        frames = await _render_file(p, tmp)
        if frames == 0 or tmp.stat().st_size > max_bytes:
            return None
        blob = await asyncio.to_thread(sd_cache.store_blob, tmp)
    finally:
        tmp.unlink(missing_ok=True)
    if not await sd_cache.push(gateway, blob):
        return None
    entry = {"blob": blob, "frames": frames, "fps": p.fps, "source": os.path.basename(p.source)}
    _index_put(key, entry)
    return entry


async def _cache_later(gateway: Any, p: _Play, key: str) -> None:
    """After a live play, render the clip once and put it on the robot's card."""
    try:
        await p.done.wait()
        # Wait for a quiet moment: a card download during a live video
        # starves both (4 Dec 2026: the stream timed out, the robot dropped).
        quiet_since = time.monotonic()
        while time.monotonic() - quiet_since < 5:
            await asyncio.sleep(1)
            if state().get("playing"):
                quiet_since = time.monotonic()
        if key in _index() or not await sd_cache.card_ready(gateway):
            return
        await _prepare_on_card(gateway, p, key)
    except Exception as exc:
        logger.info("video: could not put %s on the card: %r", os.path.basename(p.source), exc)


async def _play_from_card(gateway: Any, p: _Play, entry: dict, hold: bool) -> dict[str, Any]:
    global _current
    loop = p.loop or p.still
    url = f"sd:c/{entry['blob']}?fps={p.fps}&loop={1 if loop else 0}&seconds={p.seconds:g}"
    reply: dict = {}
    if p.sound:  # sound first: it takes a moment to reach the speaker, the card's frames do not
        from .gateway import get_gateway

        p.audio_task = asyncio.create_task(_sound(p, get_gateway()))
        await asyncio.sleep(DELAY_S)
    for attempt in range(6):
        reply = await gateway.esp32.send_avatar_set_fetch(url=url, token="", mode="video_hold" if hold else "video",
                                                          checksum=f"video:{p.id}:sd{attempt}", expected_size=0, timeout=10)
        if reply.get("ok") or reply.get("error") != "video_busy":
            break
        await asyncio.sleep(0.4)
    if not reply.get("ok"):
        p.stop.set()
        if p.audio_task is not None:
            await asyncio.gather(p.audio_task, return_exceptions=True)
        p.done.set()
        sd_cache.forget_card()
        return {"ok": False, "error": str(reply.get("error") or "the robot did not open the card clip")}
    p.from_card = True   # the robot reads its own card: no network stream (sd_cache may copy meanwhile)
    p.started = time.monotonic()
    length = p.seconds if loop else min(p.seconds, entry.get("frames", 0) / max(1, p.fps) or p.seconds)

    async def watch() -> None:
        try:
            await asyncio.wait_for(p.stop.wait(), timeout=length + 0.5)
        except asyncio.TimeoutError:
            pass
        p.stop.set()
        if p.audio_task is not None:
            await asyncio.gather(p.audio_task, return_exceptions=True)
        logger.info("video: card clip %s done after %.1f s", entry.get("source", "?"), time.monotonic() - p.started)
        p.done.set()

    asyncio.create_task(watch())
    logger.info("video: playing %s from the SD card (%d frames, %d fps)", entry.get("source", "?"),
                entry.get("frames", 0), p.fps)
    return {"ok": True, "playing": True, "source": p.source, "fps": p.fps, "width": WIDTH, "sound": p.sound,
            "from_card": True}


async def _offer(p: _Play, slot: dict, jpeg: bytes) -> None:
    """Hand a frame to the sender: queued in order when buffered (waits for
    room, which is how a slow robot pushes back), else the newest wins."""
    p.made += 1
    q = slot.get("q")
    if q is None:
        slot["jpeg"], slot["n"] = jpeg, p.made
        slot["new"].set()
        return
    while not p.stop.is_set():
        try:
            await asyncio.wait_for(q.put(jpeg), timeout=0.5)
            return
        except asyncio.TimeoutError:
            continue


async def _frames(p: _Play, slot: dict) -> None:
    """Run ffmpeg and hand each JPEG to _offer."""
    w, h = WIDTH, WIDTH * 3 // 4
    fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
    if p.still:
        # One picture: convert it once and keep sending it (ffmpeg takes five
        # seconds to start a looped picture at real-time pace).
        try:
            proc = await asyncio.create_subprocess_exec(
                ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", p.source, "-vf", fit,
                "-frames:v", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "4", "-f", "image2pipe", "-",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            jpeg, err = await asyncio.wait_for(proc.communicate(), timeout=10)
            if not jpeg or len(jpeg) > MAX_JPEG:
                p.error = (err.decode(errors="replace").strip().splitlines() or ["no picture"])[-1][:200]
                logger.warning("video: picture: %s", p.error)
            else:
                end = time.monotonic() + p.seconds
                n = 0
                while not p.stop.is_set() and (time.monotonic() < end if slot.get("q") is None else n < p.seconds * p.fps):
                    await _offer(p, slot, jpeg)
                    n += 1
                    if slot.get("q") is None:
                        await asyncio.sleep(1.0 / p.fps)
        finally:
            slot["end"] = True
            slot["new"].set()
        return
    vf = f"fps={p.fps},{fit}"
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin",
        *(("-stream_loop", "-1") if p.loop else ()), *(() if slot.get("q") is not None else ("-re",)), "-t", str(p.seconds),
        "-i", p.source, "-an", "-vf", vf, "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", str(QUALITY),
        "-flush_packets", "1",  # small frames (a plain card) otherwise wait in ffmpeg's 32 KB buffer for seconds
        "-f", "image2pipe", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    buf = bytearray()
    try:
        while not p.stop.is_set():
            chunk = await proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            while True:
                start = buf.find(b"\xff\xd8")
                end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                if end < 0:
                    if start > 0:
                        del buf[:start]
                    break
                jpeg = bytes(buf[start:end + 2])
                del buf[:end + 2]
                if len(jpeg) <= MAX_JPEG:
                    await _offer(p, slot, jpeg)
    finally:
        if proc.returncode is None:
            proc.kill()
        try:  # communicate() drains stdout too, so the wait cannot hang on a full pipe
            _, err_b = await asyncio.wait_for(proc.communicate(), timeout=5)
        except Exception:
            err_b = b""
        err = (err_b or b"").decode(errors="replace").strip()
        if err and not p.made:
            p.error = err.splitlines()[-1][:200]
            logger.warning("video: ffmpeg: %s", p.error)
        slot["end"] = True
        slot["new"].set()
        if slot.get("q") is not None:
            # Never block here: after a stop nobody reads the queue, and a
            # blocking put on a full one hung the stop (7 Dec 2026).
            while True:
                try:
                    slot["q"].put_nowait(None)
                    break
                except asyncio.QueueFull:
                    slot["q"].get_nowait()   # drop the oldest frame; the end marker matters more


async def _sound(p: _Play, gateway: Any, wait_s: float = 0.0) -> None:
    from .tts.orchestrator import send_pcm_stream

    if wait_s > 0:
        try:
            await asyncio.wait_for(p.stop.wait(), timeout=wait_s)
            return  # stopped before the sound was due
        except asyncio.TimeoutError:
            pass

    proc = await asyncio.create_subprocess_exec(
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-t", str(p.seconds),
        "-i", p.source, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)

    async def chunks():
        while not p.stop.is_set():
            data = await proc.stdout.read(3200)
            if not data:
                return
            yield data

    try:
        await send_pcm_stream(gateway, chunks(), source_rate=16000, source_label="video")
    except Exception as exc:
        logger.info("video: sound ended: %r", exc)
    finally:
        if proc.returncode is None:
            proc.kill()
        # Drain the pipe: asyncio's wait() also waits for stdout to close, and
        # a stop leaves unread audio in it, so a bare wait() hung for ever.
        try:
            await asyncio.wait_for(proc.communicate(), timeout=5)
        except Exception:
            pass


async def handle_video(request: web.Request) -> web.StreamResponse:
    """The robot's GET for the frames of the video play() started."""
    p = _current
    if p is None or request.match_info.get("play_id") != p.id or p.done.is_set() or p.started:
        return web.Response(status=404, text="no such video")
    if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), f"Bearer {p.token}".encode()):
        return web.Response(status=401, text="unauthorized")
    from .gateway import get_gateway

    p.started = time.monotonic()
    try:
        # The robot cannot take a video stream and send microphone audio at
        # once (it runs out of memory for network buffers), so the ears rest.
        from .ears import get_ears

        ears = None if p.mic else get_ears()
        if ears is not None:
            ears.hold(p.seconds + 3)
    except Exception:
        ears = None
    resp = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
    resp.enable_chunked_encoding()
    await resp.prepare(request)
    try:  # small buffers: a slow robot must push back at once, not queue seconds of stale frames
        request.transport.set_write_buffer_limits(high=16384)
        sock = request.transport.get_extra_info("socket")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass
    buffered = request.query.get("buf") is not None
    buf_s = int(request.query.get("buf", "0") or 0) / 1000.0
    slot: dict = {"jpeg": b"", "n": 0, "new": asyncio.Event(), "end": False}
    if buffered:
        # Frames go out ahead of time, in order; the robot shows each one at
        # first arrival + BUFFER_S + i/fps, so the sound waits as long (less
        # the usual DELAY_S the picture used to wait for the sound).
        slot["q"] = asyncio.Queue(maxsize=max(4, p.fps))
    reader = asyncio.create_task(_frames(p, slot))
    if p.sound:
        wait = max(0.0, buf_s - DELAY_S) if buffered else 0.0
        p.audio_task = asyncio.create_task(_sound(p, get_gateway(), wait))
    last = 0
    logger.info("video: playing %s (%d fps, %d px wide, sound=%s%s)", p.source[:120], p.fps, WIDTH, p.sound,
                f", {buf_s:g} s buffer" if buffered else "")
    try:
        if p.sound and DELAY_S and not buffered:
            await asyncio.sleep(DELAY_S)
        deadline = time.monotonic() + p.seconds + 10 + buf_s
        t0 = time.monotonic()
        while buffered and not p.stop.is_set() and time.monotonic() < deadline:
            try:
                jpeg = await asyncio.wait_for(slot["q"].get(), timeout=2)
            except asyncio.TimeoutError:
                continue
            if jpeg is None:
                break
            # Frame i goes out no earlier than t0 + i/fps: the robot shows it
            # BUFFER_S after that, so it is never more than the buffer ahead.
            # Unpaced, a 1 fps countdown piled half a minute of frames into
            # the network and the write below timed out (5 Dec 2026).
            ahead = t0 + p.sent / p.fps - time.monotonic()
            p.behind_max = max(getattr(p, "behind_max", 0.0), -ahead)
            if ahead > 0:
                try:
                    await asyncio.wait_for(p.stop.wait(), timeout=ahead)
                    break
                except asyncio.TimeoutError:
                    pass
            # A robot that has gone away must not hold this open for ever.
            await asyncio.wait_for(resp.write(struct.pack("<I", len(jpeg)) + jpeg), timeout=10)
            p.sent += 1
        while not buffered and not p.stop.is_set() and time.monotonic() < deadline:
            try:
                await asyncio.wait_for(slot["new"].wait(), timeout=2)
            except asyncio.TimeoutError:
                continue
            slot["new"].clear()
            if slot["n"] != last and slot["jpeg"]:
                last, jpeg = slot["n"], slot["jpeg"]
                # A robot that has gone away must not hold this open for ever.
                await asyncio.wait_for(resp.write(struct.pack("<I", len(jpeg)) + jpeg), timeout=5)
                p.sent += 1
            elif slot["end"]:
                break
        await asyncio.wait_for(resp.write(struct.pack("<I", 0)), timeout=3)
        await asyncio.wait_for(resp.write_eof(), timeout=3)
        if buffered and not p.stop.is_set():
            # The robot is still showing what it holds: the video is not over yet.
            try:
                await asyncio.wait_for(p.stop.wait(), timeout=buf_s)
            except asyncio.TimeoutError:
                pass
    except (ConnectionError, asyncio.CancelledError, asyncio.TimeoutError) as exc:
        logger.info("video: stream closed: %r", exc)
    finally:
        p.stop.set()
        reader.cancel()
        # Never let a stuck helper keep the video "playing" for ever: a stop
        # at 10:16 on 7 Dec 2026 left video_state saying playing, with no
        # "done" line, until the gateway restarted.
        for what, task in (("frames", reader), ("sound", p.audio_task)):
            if task is None:
                continue
            finished, _ = await asyncio.wait({task}, timeout=4)
            if not finished:
                import io
                where = io.StringIO()
                task.print_stack(file=where)
                logger.warning("video: %s task still running 4 s after stop; cancelling it\n%s", what, where.getvalue()[-1500:])
                task.cancel()
        took = time.monotonic() - p.started
        logger.info("video: done, %d of %d frames sent in %.1f s (%.1f fps), sender at most %.1f s behind%s",
                    p.sent, p.made, took, p.sent / took if took > 0 else 0, getattr(p, "behind_max", 0.0),
                    f" error={p.error}" if p.error else "")
        if ears is not None:
            ears.hold(1.0)
        p.done.set()
    return resp

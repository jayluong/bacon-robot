"""Speech queue for Bacon: say sentences as they are written.

``say`` synthesises a whole reply, then plays it, and every call waits its
turn in the HTTP command queue. That is fine for one line. For an answer
that is still being written it means silence until the last word exists.

The speaker takes lines one at a time (``say_push``) and returns at once:

* synthesis of each line starts the moment it is pushed, so line 2 is
  ready before line 1 has finished playing;
* lines play strictly in the order they were pushed;
* lines that arrive close together play in one TTS session with no gap,
  through :func:`stackchan_mcp.tts.orchestrator.send_pcm_stream`;
* engines that offer ``synthesize_stream`` (Fish Audio) start playing
  before the line has finished synthesising.

``say_wait`` blocks until everything pushed so far has been spoken.

The robot handles one command at a time, and a face-set download blocks it
for seconds. Playback therefore holds the same gate as the HTTP command
queue (:func:`device_gate`), so speech and other device commands never
overlap, exactly as with ``say``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncIterator

from .tts import orchestrator
from .tts.base import get_registry
from .tts.emoji_expression import detect_emoji_face, strip_emoji_for_plain_tts

if TYPE_CHECKING:  # pragma: no cover
    from .gateway import Gateway

logger = logging.getLogger(__name__)

#: How long a session stays open waiting for the next line before it ends.
LINGER_S = float(os.environ.get("STACKCHAN_SPEAKER_LINGER_S", "0.35"))
#: Audio buffered before a streamed line starts playing (rides out jitter).
# Bacon: audio goes to the sender in pieces this big, so a stop takes effect
# within one piece (a whole sentence used to arrive as one chunk and play to
# the end after a stop; Astra review, 14 Dec 2026).
STOP_PIECE_BYTES = 6400  # 0.2 s at 16 kHz, 16-bit
PREROLL_BYTES = int(os.environ.get("STACKCHAN_SPEAKER_PREROLL_MS", "180")) * 32  # 16 kHz, 16-bit
_END = object()

# Bacon: a line that is exactly this is not spoken but played as a censor
# tone, so the brain can bleep a swear word between two spoken parts (sass.py).
BLEEP = "*bleep*"
# ...and a line "*sound:/path/to/file.wav*" plays that WAV (a beat for a dance),
# in half-second chunks so a stop still cuts it at once.
SOUND_PREFIX, SOUND_SUFFIX = "*sound:", "*"
SOUND_CHUNK_S = 0.5
# Bacon: no blinking while the speaker plays. Each blink redraws the eyes and
# the audio skips for 40 to 100 ms: a steady tone recorded off the robot had
# six or seven dropouts in 12 s with blinking on and two or three with it
# off (9 Dec 2026). The mouth and the head still move, so he does not look
# frozen. STACKCHAN_SPEAKER_BLINK_PAUSE=0 lets him blink through it.
BLINK_PAUSE = os.environ.get("STACKCHAN_SPEAKER_BLINK_PAUSE", "1") == "1"
BLINK_TOOL = "self.display.set_blink"
#: What the brain last asked for (stdio_server notes every set_blink). None = never told.
blink_wanted: bool | None = None


def wav_pcm(path: str) -> bytes:
    """16-bit PCM of a WAV at the device rate, mono. Raises ValueError if unusable."""
    import wave

    from .tts.audio_utils import resample_pcm16_linear

    if not path.lower().endswith(".wav") or not os.path.isfile(path):
        raise ValueError(f"not a WAV file: {path}")
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV is supported")
        rate, channels = w.getframerate(), w.getnchannels()
        pcm = w.readframes(w.getnframes())
    if channels == 2:
        import array

        a = array.array("h", pcm)
        pcm = array.array("h", ((a[i] + a[i + 1]) // 2 for i in range(0, len(a) - 1, 2))).tobytes()
    elif channels != 1:
        raise ValueError("only mono or stereo WAV is supported")
    if rate != orchestrator.DEVICE_SAMPLE_RATE:
        pcm = resample_pcm16_linear(pcm, rate, orchestrator.DEVICE_SAMPLE_RATE)
    return pcm


BLEEP_S = float(os.environ.get("STACKCHAN_BLEEP_S", "0.2"))        # long enough to hide a word, short
BLEEP_LEVEL = float(os.environ.get("STACKCHAN_BLEEP_LEVEL", "0.22"))  # enough not to drown the next one


def bleep_pcm(seconds: float = BLEEP_S, hz: float = 1000.0) -> bytes:
    """A TV-style censor beep: 16-bit mono at the device rate, 8 ms fades."""
    import math
    import struct

    rate = orchestrator.DEVICE_SAMPLE_RATE
    n = int(seconds * rate)
    fade = int(0.008 * rate)
    out = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        out += struct.pack("<h", int(BLEEP_LEVEL * 32767 * env * math.sin(2 * math.pi * hz * i / rate)))
    return bytes(out)


def device_gate(gateway: Any) -> asyncio.Lock:
    """The lock that keeps device commands and speech from overlapping."""
    gate = getattr(gateway, "_device_gate", None)
    if gate is None:
        gate = asyncio.Lock()
        gateway._device_gate = gate
    return gate


@dataclass
class _Line:
    text: str            # as pushed (may carry a face emoji)
    tts_text: str        # what the engine is asked to say
    face: str | None
    pushed_at: float
    chunks: asyncio.Queue = field(default_factory=asyncio.Queue)
    task: asyncio.Task | None = None
    first_byte_s: float | None = None
    played_at: float | None = None
    error: str | None = None


async def _blink(gateway: Any, on: bool) -> None:
    try:
        await asyncio.wait_for(gateway.esp32.call_tool(BLINK_TOOL, {"enabled": on}), timeout=2.0)
    except Exception as exc:  # an old firmware without the tool, a slow link: speak anyway
        logger.debug("speaker: blink %s failed: %s", "on" if on else "off", exc)


@contextlib.asynccontextmanager
async def blink_paused(gateway: Any):
    """Eyes held open while audio plays (see BLINK_PAUSE); blinking resumes after."""
    paused = BLINK_PAUSE and blink_wanted is True
    if paused:
        await _blink(gateway, False)
    try:
        yield
    finally:
        if paused and blink_wanted is True:
            await _blink(gateway, True)


class Speaker:
    def __init__(self, gateway: "Gateway") -> None:
        self.gateway = gateway
        self.fifo: deque[_Line] = deque()
        self.more = asyncio.Event()
        self.idle = asyncio.Event()
        self.idle.set()
        self.worker: asyncio.Task | None = None
        self.report: list[dict] = []  # lines finished since the last say_wait
        self.gen = 0  # Bacon: bumped by stop(); a session from an older generation ends at once

    # -- public -------------------------------------------------------------

    def push(self, arguments: dict[str, Any]) -> dict[str, Any]:
        text = arguments.get("text", "")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("'text' is required and must be a non-empty string")
        voice = arguments.get("voice") or orchestrator._resolve_default_engine()
        engine = get_registry().get(voice)
        if engine is None:
            raise NotImplementedError(f"TTS engine '{voice}' is not registered.")
        if not self.gateway.esp32.device_connected:
            raise RuntimeError("No ESP32 device connected; cannot deliver audio.")

        marker = text.strip()
        is_sound = marker.startswith(SOUND_PREFIX) and marker.endswith(SOUND_SUFFIX) and len(marker) > len(SOUND_PREFIX) + 1
        if marker == BLEEP or is_sound:
            pcm = wav_pcm(marker[len(SOUND_PREFIX):-len(SOUND_SUFFIX)]) if is_sound else bleep_pcm()
            line = _Line(text=text, tts_text="", face=None, pushed_at=time.monotonic())
            step = int(SOUND_CHUNK_S * orchestrator.DEVICE_SAMPLE_RATE) * 2
            for i in range(0, len(pcm), step):
                line.chunks.put_nowait(pcm[i:i + step])
            line.chunks.put_nowait(_END)
            self.fifo.append(line)
            self.idle.clear()
            self.more.set()
            if self.worker is None or self.worker.done():
                self.worker = asyncio.create_task(self._run())
            return {"queued": len(self.fifo), "text": text, "face": None}
        tts_text = text if getattr(engine, "supports_emoji_style", False) else strip_emoji_for_plain_tts(text)
        line = _Line(text=text, tts_text=tts_text.strip(), face=detect_emoji_face(text), pushed_at=time.monotonic())
        opts = {k: arguments.get(k) for k in ("speaker_id", "speaker_name", "reference_audio")}
        if line.tts_text:
            line.task = asyncio.create_task(self._synthesise(engine, line, opts))
        else:
            line.chunks.put_nowait(_END)  # emoji only: just the face
        self.fifo.append(line)
        self.idle.clear()
        self.more.set()
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self._run())
        return {"queued": len(self.fifo), "text": text, "face": line.face}

    def stop(self) -> dict[str, Any]:
        """Stop talking now: drop every queued line and end the session.

        Frames are sent at playback speed, so the robot goes quiet within a
        fraction of a second. Used when the owner pats or taps it mid-sentence.
        """
        # Bacon: the lines leave the queue here and now. Clearing it later in
        # the player also dropped a line pushed right after the stop.
        dropped = len(self.fifo)
        self.gen += 1
        while self.fifo:
            line = self.fifo.popleft()
            if line.task is not None:
                line.task.cancel()
            line.chunks.put_nowait(_END)  # wake the player if it is waiting on this line
            self.report.append({"text": line.text, "error": "stopped"})
        self.more.set()
        logger.info("speaker: stopped, %d line(s) dropped", dropped)
        return {"stopped": dropped}

    async def wait(self, timeout: float = 120.0) -> dict[str, Any]:
        """Block until every pushed line has been spoken."""
        try:
            await asyncio.wait_for(self.idle.wait(), timeout=timeout)
            done = True
        except asyncio.TimeoutError:
            done = False
        lines, self.report = self.report, []
        return {"done": done, "lines": lines}

    # -- synthesis (starts at push time) ------------------------------------

    async def _synthesise(self, engine: Any, line: _Line, opts: dict[str, Any]) -> None:
        try:
            stream = getattr(engine, "synthesize_stream", None)
            if stream is not None:
                async for chunk in stream(line.tts_text, **opts):
                    if chunk:
                        if line.first_byte_s is None:
                            line.first_byte_s = time.monotonic() - line.pushed_at
                        line.chunks.put_nowait(chunk)
            else:
                pcm = await engine.synthesize(line.tts_text, **opts)
                line.first_byte_s = time.monotonic() - line.pushed_at
                if pcm:
                    line.chunks.put_nowait(pcm)
        except Exception as exc:  # one bad line must not silence the rest
            line.error = str(exc)
            logger.warning("speaker: synthesis failed for %r: %s", line.text[:60], exc)
        finally:
            line.chunks.put_nowait(_END)

    # -- playback -----------------------------------------------------------

    async def _run(self) -> None:
        try:
            while self.fifo:
                async with device_gate(self.gateway):
                    last_face = await self._play_session()
                if last_face is not None:
                    # The firmware drops back to idle on TTS stop; put the face back.
                    await asyncio.sleep(orchestrator.TTS_STOP_FACE_REDISPATCH_SETTLE_DELAY_S)
                    await orchestrator._try_set_avatar_face_with_tts_lock(self.gateway, last_face)
        except Exception as exc:
            logger.warning("speaker: playback stopped: %s", exc)
            while self.fifo:  # nothing left half-queued behind a dead device
                line = self.fifo.popleft()
                if line.task is not None:
                    line.task.cancel()
                self.report.append({"text": line.text, "error": str(exc)})
        finally:
            self.idle.set()

    async def _play_session(self) -> str | None:
        faces: list[str] = []
        gen = self.gen
        async with blink_paused(self.gateway):
            result = await orchestrator.send_pcm_stream(self.gateway, self._pcm(faces), source_label="speaker",
                                                        cut=lambda: self.gen != gen)
        logger.info("speaker: session done frames=%s duration_ms=%s", result.get("frame_count"), result.get("duration_ms"))
        return faces[-1] if faces else None

    async def _next_line(self) -> _Line | None:
        if not self.fifo:
            self.more.clear()
            try:
                await asyncio.wait_for(self.more.wait(), timeout=LINGER_S)
            except asyncio.TimeoutError:
                return None
        return self.fifo[0] if self.fifo else None

    async def _pcm(self, faces: list[str]) -> AsyncIterator[bytes]:
        """One TTS session: every queued line, in order, then a short linger."""
        gen = self.gen
        while True:
            if gen != self.gen:
                return
            line = await self._next_line()
            if line is None or gen != self.gen:
                return
            if line.face is not None:
                faces.append(line.face)
                await orchestrator._try_set_avatar_face(self.gateway, line.face)
            held = bytearray()
            started = False
            sent = 0
            while True:
                chunk = await line.chunks.get()
                if gen != self.gen:
                    return
                if chunk is _END:
                    break
                if not started:
                    held.extend(chunk)
                    if len(held) < PREROLL_BYTES:
                        continue
                    chunk, started = bytes(held), True
                    self._mark_playing(line)
                for i in range(0, len(chunk), STOP_PIECE_BYTES):
                    if gen != self.gen:
                        return
                    piece = chunk[i:i + STOP_PIECE_BYTES]
                    sent += len(piece)
                    yield piece
            if not started and held:  # a line shorter than the pre-roll
                self._mark_playing(line)
                for i in range(0, len(held), STOP_PIECE_BYTES):
                    if gen != self.gen:
                        return
                    piece = bytes(held[i:i + STOP_PIECE_BYTES])
                    sent += len(piece)
                    yield piece
            if sent % 2:  # keep the next line on a 16-bit sample boundary
                yield b"\x00"
            if self.fifo and self.fifo[0] is line:
                self.fifo.popleft()
            entry = {"text": line.text}
            if line.error:
                entry["error"] = line.error
            if line.played_at is not None:
                entry["wait_ms"] = round((line.played_at - line.pushed_at) * 1000)
            self.report.append(entry)

    def _mark_playing(self, line: _Line) -> None:
        line.played_at = time.monotonic()
        logger.info("speaker: playing text=%r (%.2f s after push, first audio from engine at %.2f s)",
                    line.text[:60], line.played_at - line.pushed_at, line.first_byte_s or 0.0)


def get_speaker(gateway: Any) -> Speaker:
    speaker = getattr(gateway, "_speaker", None)
    if speaker is None:
        speaker = Speaker(gateway)
        gateway._speaker = speaker
    return speaker

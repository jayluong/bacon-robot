"""Sounds and songs made to order: "hey bacon, do a lightsaber", "make up a
song about my coffee".

Both come from ElevenLabs (sound effects and music; the key needs those two
permissions) as 16 kHz audio the gateway speaker plays with a
"*sound:/path.wav*" line. A sound effect is kept by its description, so the
second "do a fart" is instant and free. Songs are kept in the profile
(profile/songs/) so the owner can have them.

A song plays for SONG_S seconds while Bacon dances to it. His microphone is
shut while his own speaker plays, so beat mode cannot hear it: the tempo is
measured here from the file and the brain steps the dance itself
(Brain.perform_song), the way the gangsta party does.

Checked 9 Dec 2026: a 1.5 s effect took 1.5 s and 15 credits; a 10 s song
took 6 s. "pcm_16000" comes back as two channels, not one.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np

import paths

log = logging.getLogger("bacon.sounds")

API = "https://api.elevenlabs.io/v1"
RATE = 16000
EFFECTS_DIR = Path(os.environ.get("BACON_SOUNDS_DIR") or Path.home() / ".cache" / "bacon" / "sounds").expanduser()
SONGS_DIR = paths.PROFILE / "songs"
SONG_S = max(5, min(120, int(os.environ.get("BACON_SONG_SECONDS", "30"))))
SONG_MODEL = os.environ.get("BACON_SONG_MODEL", "").strip()          # "" = ElevenLabs' default
EFFECT_MAX_S = 10.0
SONGS_KEPT = 40

# How he dances to his own song: a step on every beat where the tempo allows
# (never faster than the Wi-Fi can carry a head move and a ring colour), in
# eight-step figures so the head does something new every couple of bars.
MIN_STEP_S = 0.45
MOVES = [
    (-1.0, -0.8), (0, 0.6), (1.0, -0.8), (0, 0.6), (-1.0, -0.8), (0, 0.6), (1.0, -0.8), (0, 0.6),          # sway and dip
    (-0.5, -1.0), (-0.5, 1.0), (0.5, -1.0), (0.5, 1.0), (-0.5, -1.0), (-0.5, 1.0), (0.5, -1.0), (0.5, 1.0),  # nod on each side
    (-1.5, 0.2), (-0.8, -0.9), (0, 0.5), (0.8, -0.9), (1.5, 0.2), (0.8, -0.9), (0, 0.5), (-0.8, -0.9),      # the big sweep
    (-1.2, -1.0), (1.2, -1.0), (-1.2, 1.0), (1.2, 1.0), (0, -1.2), (0, 1.0), (0, -1.2), (0, 1.0),           # corners, then head-bang
    (-0.7, 0.9), (0.7, -0.9), (-0.7, -0.9), (0.7, 0.9), (-1.5, 0), (1.5, 0), (-1.5, 0), (0, -1.0),          # figure of eight, look left and right
]
YAW, PITCH, REST = 24, 11, (0, 30)
LEDS = 12


def ring(step: int) -> list[list[int]]:
    """The ring for one dance step. The show changes with each eight-step
    figure: a spinning rainbow, whole-ring flashes, two halves swapping
    colours, a comet, and sparkles, each in colours that move on with the song."""
    import colorsys
    import random

    def hsv(h, v=1.0, sat=1.0):
        return [int(c * 255) for c in colorsys.hsv_to_rgb(h % 1.0, sat, max(0.0, min(1.0, v)))]

    figure, beat = (step // 8) % 5, step % 8
    hue = step * 0.07
    if figure == 0:                                         # rainbow, a quarter turn a step
        return [hsv((i + step * 3) / LEDS) for i in range(LEDS)]
    if figure == 1:                                         # the whole ring flashes, a new colour each beat
        return [hsv(hue + beat * 0.17, 1.0 if beat % 2 == 0 else 0.45)] * LEDS
    if figure == 2:                                         # two halves trade colours
        a, b = hsv(hue), hsv(hue + 0.5)
        return [(a if (i < LEDS // 2) == (beat % 2 == 0) else b) for i in range(LEDS)]
    if figure == 3:                                         # a comet runs round a dim ring
        head = (step * 3) % LEDS
        return [hsv(hue + 0.5, 1.0) if (i - head) % LEDS < 3 else hsv(hue, 0.25) for i in range(LEDS)]
    return [[255, 255, 255] if random.random() < 0.3 else hsv(hue, 0.6) for _ in range(LEDS)]   # sparkles


def key() -> str:
    return (os.environ.get("STACKCHAN_ELEVENLABS_KEY") or os.environ.get("ELEVENLABS_API_KEY") or "").strip()


def enabled() -> bool:
    return bool(key()) and os.environ.get("BACON_SOUNDS", "1") != "0"


class Refused(RuntimeError):
    """ElevenLabs said no. `suggestion` is its own rewording of the prompt, if it gave one."""

    def __init__(self, message: str, suggestion: str = "") -> None:
        super().__init__(message)
        self.suggestion = suggestion


def _post(path: str, body: dict, timeout: float) -> bytes:
    if not key():
        raise RuntimeError("no ElevenLabs key")
    req = urllib.request.Request(f"{API}/{path}?output_format=pcm_{RATE}", data=json.dumps(body).encode(),
                                 headers={"xi-api-key": key(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()[:2000].decode(errors="replace")
        suggestion = ""
        try:
            detail = json.loads(raw).get("detail") or {}
            data = detail.get("data") if isinstance(detail, dict) else None
            suggestion = str((data or {}).get("prompt_suggestion") or "")
        except (ValueError, AttributeError):
            pass
        raise Refused(f"ElevenLabs {exc.code}: {raw[:300]}", suggestion) from None


def to_mono(pcm: bytes, channels: int = 2) -> np.ndarray:
    """Interleaved 16-bit audio as one channel, as loud as it goes without clipping."""
    a = np.frombuffer(pcm[:len(pcm) // (2 * channels) * 2 * channels], dtype=np.int16).astype(np.float32)
    if channels > 1:
        a = a.reshape(-1, channels).mean(axis=1)
    peak = float(np.abs(a).max()) if len(a) else 0.0
    if peak > 0:
        a = a / peak * 0.9 * 32767
    return a.astype(np.int16)


def _write(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    tmp.replace(path)


def read(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def seconds_of(path: str) -> float:
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _slug(text: str, words: int = 6) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:words])[:48] or "sound"


# Effects peak this far below full scale. At 0.9, a rimshot's cymbal cracked and broke up on
# the robot's speaker, far louder than his voice (22 Dec 2026).
EFFECT_PEAK = float(os.environ.get("BACON_EFFECT_PEAK", "0.45"))


def leveled(samples: np.ndarray) -> np.ndarray:
    """No louder than EFFECT_PEAK of full scale."""
    peak = float(np.abs(samples.astype(np.float32)).max()) if len(samples) else 0.0
    ceiling = EFFECT_PEAK * 32767
    if peak <= ceiling * 1.02:
        return samples
    return (samples.astype(np.float32) * (ceiling / peak)).astype(np.int16)


def effect(what: str, seconds: float | None = None) -> str:
    """A WAV of this sound, made now or taken from the ones already made."""
    what = " ".join(str(what).split())[:300]
    if not what:
        raise ValueError("no sound was described")
    if seconds:
        seconds = round(max(0.5, min(EFFECT_MAX_S, float(seconds))), 1)
    name = hashlib.sha1(f"{what.lower()}|{seconds or ''}".encode()).hexdigest()[:10]
    path = EFFECTS_DIR / f"{_slug(what)}-{name}.wav"
    if path.exists():
        try:
            samples = read(str(path))
            quieter = leveled(samples)
            if quieter is not samples:                 # made before EFFECT_PEAK: level it once
                _write(path, quieter)
        except (OSError, wave.Error, ValueError) as exc:
            log.debug("sound %s not leveled: %s", path.name, exc)
        return str(path)
    body: dict = {"text": what}
    if seconds:
        body["duration_seconds"] = seconds
    started = time.monotonic()
    samples = to_mono(_post("sound-generation", body, timeout=60))
    if len(samples) > int(EFFECT_MAX_S * RATE):          # left to itself it may run long
        samples = _faded(samples[:int(EFFECT_MAX_S * RATE)], 0.3)
    samples = leveled(samples)
    _write(path, samples)
    log.info("sound %r: %.1f s of audio in %.1f s", what[:60], len(samples) / RATE, time.monotonic() - started)
    return str(path)


# What he sounds like asleep (Brain.sleep). Made once each and kept, like any other effect.
SNORES = ("a cute cartoon snore: one slow rumbling breath in, then a soft whistle out",
          "a small sleepy snore with a little snort at the end, cartoon style",
          "two gentle cartoon snores, breathing in with a rumble and out with a sigh")


def snores() -> list[str]:
    """The snore WAVs, making any that are missing. Empty without an ElevenLabs key."""
    out = []
    if not enabled():
        return out
    for what in SNORES:
        try:
            out.append(effect(what, 3.0))
        except Exception as exc:
            log.warning("snore: could not make %r: %r", what[:40], exc)
    return out


def snore_mouth(seconds: float) -> list[dict]:
    """The mouth for one snore: it opens slowly on the breath in and closes on
    the way out, for as long as the sound lasts. Without it the robot works its
    mouth as if it were talking."""
    breath = [("half", 500), ("open", 600), ("half", 500), ("closed", 400)]
    out, left = [], int(seconds * 1000) + 300
    while left > 0:
        for shape, ms in breath:
            out.append({"shape": shape, "duration_ms": ms})
            left -= ms
    return out


def _faded(samples: np.ndarray, fade_s: float) -> np.ndarray:
    n = min(len(samples), int(fade_s * RATE))
    out = samples.astype(np.float32)
    if n:
        out[-n:] *= np.linspace(1, 0, n)
    return out.astype(np.int16)


def song_prompt(about: str, style: str = "") -> str:
    about, style = " ".join(str(about).split())[:400], " ".join(str(style).split())[:80]
    kind = f"A {style} song" if style else "A catchy, funny song"
    return f"{kind} about {about}. Sung lyrics, a hook straight away, starts with no long intro."


def song(about: str, style: str = "", seconds: int | None = None) -> str:
    """Write and record a song. Returns its WAV in profile/songs/."""
    if not " ".join(str(about).split()):
        raise ValueError("no subject for the song")
    seconds = seconds or SONG_S
    body: dict = {"prompt": song_prompt(about, style), "music_length_ms": int(seconds * 1000)}
    if SONG_MODEL:
        body["model_id"] = SONG_MODEL
    started = time.monotonic()
    try:
        pcm = _post("music", body, timeout=240)
    except Refused as exc:
        if not exc.suggestion:
            raise
        # It will not copy a named artist or song; it offers a wording it will take.
        log.info("song: prompt refused, using the suggested one: %r", exc.suggestion[:120])
        pcm = _post("music", dict(body, prompt=exc.suggestion), timeout=240)
    samples = _faded(to_mono(pcm), 1.0)
    path = SONGS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{_slug(about)}.wav"
    _write(path, samples)
    log.info("song %r (%s): %.0f s of audio in %.1f s -> %s", about[:60], style or "any style", len(samples) / RATE,
             time.monotonic() - started, path.name)
    for old in sorted(SONGS_DIR.glob("*.wav"))[:-SONGS_KEPT]:
        old.unlink(missing_ok=True)
    return str(path)


def tempo(samples: np.ndarray, rate: int = RATE) -> float:
    """Beats a minute, between 70 and 160, from how the loudness repeats. 100 if it cannot tell."""
    hop = rate // 100                                      # 10 ms
    a = samples.astype(np.float32) / 32768.0
    frames = len(a) // hop
    if frames < 400:                                       # under four seconds
        return 100.0
    energy = np.sqrt((a[:frames * hop].reshape(frames, hop) ** 2).mean(axis=1))
    onset = np.maximum(0, np.diff(energy))
    onset = onset - onset.mean()
    if not np.any(onset):
        return 100.0
    full = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    lo, hi = int(round(6000 / 160)), int(round(6000 / 70))  # lag in 10 ms frames
    lag = lo + int(np.argmax(full[lo:hi + 1]))
    return round(6000.0 / lag, 1)


def dance_plan(bpm: float, seconds: float) -> tuple[float, list[tuple[int, int]]]:
    """(seconds between steps, head targets) for a dance that lasts the song."""
    beat = 60.0 / max(40.0, min(220.0, bpm))
    step = beat
    while step < MIN_STEP_S:
        step += beat
    count = max(1, int(seconds / step))
    return step, [(int(REST[0] + MOVES[i % len(MOVES)][0] * YAW),
                   int(max(10, min(50, REST[1] + MOVES[i % len(MOVES)][1] * PITCH)))) for i in range(count)]

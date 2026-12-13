"""Self-hosted voice through an OpenAI-style ``/v1/audio/speech`` endpoint.

For example a LiteLLM gateway in front of your own speech models can serve
voices under aliases such as ``tts-expressive`` and ``tts-default``. One request per sentence; the reply is one WAV whose
sample rate is read from its header and resampled to the robot's 16 kHz.

Voices are tried in order. A voice that does not answer in time is skipped
for a while, so the rest of a reply does not wait on it again, and the next
voice in the list speaks. After the listed aliases come ordinary engines of
this gateway (for example ``elevenlabs``), named in the same list.

Bracketed performance cues ("[excited] Oh, hi!") are filtered per voice:

    words   only single words from a fixed list pass; other cues are removed
    free    every cue passes as written
    strip   every cue is removed (any voice not proven to act on cues)

The reply's mood emoji (which sets the robot's face) becomes a cue for a
voice in ``words`` or ``free`` mode, when the line has no cue of its own.

Settings (environment):

    STACKCHAN_SPEECH_URL           gateway base URL, e.g. https://litellm.example.net
    STACKCHAN_SPEECH_KEY           the robot's gateway key (never logged)
    STACKCHAN_SPEECH_VOICES        order to try, comma separated:
                                   "tts-expressive,tts-default,elevenlabs"
    STACKCHAN_SPEECH_VOICE         voice name sent to every alias (default "bacon")
    STACKCHAN_SPEECH_CUES_<ALIAS>  words | free | strip, alias upper-cased with
                                   "-" as "_" (default: words for tts-expressive,
                                   strip for everything else)
    STACKCHAN_SPEECH_CUE_WORDS     the fixed list for "words" mode
    STACKCHAN_SPEECH_FIRST_AUDIO_S how long one voice may take (default 4)
    STACKCHAN_SPEECH_SKIP_S        how long a voice that timed out is skipped (default 60)
    STACKCHAN_SPEECH_CONCURRENCY   requests in flight from this robot (default 2)
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import time
import wave
from typing import Any

from .audio_utils import DEVICE_SAMPLE_RATE, resample_pcm16_linear
from .base import TTSEngine, get_registry

logger = logging.getLogger(__name__)

DEFAULT_CUE_WORDS = ("happy", "excited", "calm", "angry", "sad", "surprised", "curious", "embarrassed",
                     "loving", "proud", "laughs", "sighs", "whispering", "giggling", "startled", "relieved",
                     "playful", "dizzy", "nervous", "warm")

# The reply's first emoji (the robot's mood, see brain/agent.py) as a cue.
EMOJI_CUES = {"😄": "happy", "🤩": "excited", "😌": "calm", "😠": "angry", "😢": "sad", "😮": "surprised",
              "🤔": "curious", "😳": "embarrassed", "😍": "loving", "😎": "proud", "😊": "happy", "😁": "happy",
              "😲": "surprised", "😭": "sad"}

_CUE_RE = re.compile(r"\[([^\[\]]{1,60})\]\s*")
_EMOJI_RE = re.compile("[☀-➿\U0001f000-\U0001faff][️\U0001f3fb-\U0001f3ff‍]*")


def cue_mode(alias: str) -> str:
    key = "STACKCHAN_SPEECH_CUES_" + re.sub(r"[^A-Z0-9]", "_", alias.upper())
    mode = (os.getenv(key) or ("words" if alias == "tts-expressive" else "strip")).strip().lower()
    return mode if mode in ("words", "free", "strip") else "strip"


def cue_words() -> set[str]:
    raw = os.getenv("STACKCHAN_SPEECH_CUE_WORDS")
    return {w.strip().lower() for w in raw.split(",") if w.strip()} if raw else set(DEFAULT_CUE_WORDS)


def prepare(text: str, mode: str, words: set[str] | None = None) -> str:
    """The line as this voice should get it: cues filtered by ``mode``, the
    mood emoji turned into a cue where cues are allowed, other emoji removed."""
    words = cue_words() if words is None else words
    mood = next((EMOJI_CUES[m.group().rstrip("️")] for m in _EMOJI_RE.finditer(text)
                 if m.group().rstrip("️") in EMOJI_CUES), None)
    text = _EMOJI_RE.sub("", text)

    def keep(m: re.Match) -> str:
        cue = m.group(1).strip()
        if mode == "free":
            return f"[{cue}] "
        if mode == "words" and cue.lower() in words:
            return f"[{cue.lower()}] "
        return ""

    text = _CUE_RE.sub(keep, text)
    text = re.sub(r"\s+", " ", text).strip()
    if mood and mode != "strip" and not _CUE_RE.search(text):
        text = f"[{mood}] {text}"
    return text


def wav_to_device_pcm(blob: bytes) -> bytes:
    """A WAV reply as 16 kHz mono 16-bit PCM."""
    with wave.open(io.BytesIO(blob), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise RuntimeError(f"speech reply is {8 * width}-bit audio; 16-bit expected")
    if channels > 1:
        import array

        samples = array.array("h", raw)
        raw = array.array("h", (sum(samples[i:i + channels]) // channels
                                for i in range(0, len(samples), channels))).tobytes()
    return raw if rate == DEVICE_SAMPLE_RATE else resample_pcm16_linear(raw, rate, DEVICE_SAMPLE_RATE)


class OpenAISpeechEngine(TTSEngine):
    name = "local"
    supports_emoji_style = True  # the mood emoji arrives here and becomes a cue

    def __init__(self, transport: Any = None) -> None:
        self._transport = transport
        self._skip_until: dict[str, float] = {}
        self._slots: asyncio.Semaphore | None = None

    @staticmethod
    def voices() -> list[str]:
        return [v.strip() for v in (os.getenv("STACKCHAN_SPEECH_VOICES") or "tts-expressive,tts-default").split(",")
                if v.strip()]

    async def _alias(self, alias: str, text: str) -> bytes:
        import httpx  # type: ignore[import-not-found]

        url = (os.getenv("STACKCHAN_SPEECH_URL") or "").rstrip("/")
        key = os.getenv("STACKCHAN_SPEECH_KEY") or ""
        if not url or not key:
            raise RuntimeError("STACKCHAN_SPEECH_URL and STACKCHAN_SPEECH_KEY are not set")
        body = {"model": alias, "input": text, "voice": os.getenv("STACKCHAN_SPEECH_VOICE") or "bacon",
                "response_format": "wav"}
        kwargs: dict[str, Any] = {"timeout": float(os.getenv("STACKCHAN_SPEECH_FIRST_AUDIO_S") or 4)}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        if self._slots is None:
            self._slots = asyncio.Semaphore(max(1, int(os.getenv("STACKCHAN_SPEECH_CONCURRENCY") or 2)))
        async with self._slots, httpx.AsyncClient(**kwargs) as client:
            resp = await client.post(url + "/v1/audio/speech", json=body, headers={"Authorization": f"Bearer {key}"})
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} {resp.text[:160]!r}")
        if not resp.content:
            raise RuntimeError("empty reply")
        return wav_to_device_pcm(resp.content)

    async def synthesize(self, text: str, **opts: Any) -> bytes:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("speech: 'text' must be a non-empty string")
        problems = []
        engines = set(get_registry().names()) - {self.name}
        for voice in self.voices():
            now = time.monotonic()
            if self._skip_until.get(voice, 0) > now:
                continue
            t = time.monotonic()
            try:
                if voice not in engines:
                    pcm = await self._alias(voice, prepare(text, cue_mode(voice)))
                else:
                    plain = prepare(text, "strip")
                    pcm = await get_registry().get(voice).synthesize(plain, **opts)
            except Exception as exc:
                timed_out = "Timeout" in type(exc).__name__
                if timed_out:
                    self._skip_until[voice] = time.monotonic() + float(os.getenv("STACKCHAN_SPEECH_SKIP_S") or 60)
                problems.append(f"{voice}: {type(exc).__name__} {exc}"[:200])
                logger.warning("speech: %s failed after %.1f s (%s)%s", voice, time.monotonic() - t,
                               type(exc).__name__, ", skipped for a while" if timed_out else "")
                continue
            logger.info("speech: %s spoke %r in %.2f s", voice, text[:50], time.monotonic() - t)
            return pcm
        raise RuntimeError("no voice answered: " + "; ".join(problems or ["all voices are being skipped"]))

"""Always-on ears for Bacon (Mac-side wake word and utterances).

The robot's on-chip MultiNet wake word is too weak for a custom English
phrase. Instead the gateway keeps the device microphone open whenever the
robot is not talking (``listen.start`` with ``quiet`` so the firmware skips
its popup), cuts the incoming AFE-processed audio into utterances with a
simple energy endpointer, transcribes each one locally with faster-whisper
(Silero VAD filter on, so room noise does not turn into words), and POSTs
every utterance to the brain:

    {"event": "utterance", "text": ..., "wake": bool, "question": ...,
     "speech_ms": ..., "ts": ...}

``wake`` is true when the text contains "hey bacon" (or a near
spelling); ``question`` is whatever followed it. Nothing leaves the Mac
here: ambient speech is transcribed locally and the brain discards
utterances that are not part of a conversation.

The ears stand down while the TTS/listen lock is held (the robot is
speaking or an MCP ``listen()`` owns the mic) and re-open the mic a moment
after it is released. A device-side ``listen.stop`` while the ears own the
mic means the screen was tapped, which is reported as a wake.

Enable with STACKCHAN_EARS=1 and STACKCHAN_EARS_HOOK_URL (the brain's
/utterance endpoint). Tunables: STACKCHAN_EARS_MODEL (default small.en),
STACKCHAN_EARS_END_SILENCE_MS (800), STACKCHAN_EARS_MARGIN_DB (8),
STACKCHAN_EARS_MIN_DBFS (-50).

The end of an utterance is decided by a speech detector (Silero VAD, which
ships with faster-whisper), not by loudness: room noise and music right after
a command used to hold the utterance open for seconds (2.3 s measured on 13
Dec 2026). STACKCHAN_EARS_VAD=0 goes back to loudness only;
STACKCHAN_EARS_VAD_END_MS (600) is how long a pause ends an utterance.
"""

from __future__ import annotations

import array
from pathlib import Path
import wave
import asyncio
import logging
import math
import os
import re
import time
from collections import deque
from typing import TYPE_CHECKING, Any

import aiohttp

from .audio_stream import is_recording, recording_owner, start_recording, stop_recording_if_owner
from .stt.audio_utils import DEVICE_SAMPLE_RATE, StreamingOpusDecoder

if TYPE_CHECKING:  # pragma: no cover
    from .gateway import Gateway

logger = logging.getLogger(__name__)

OWNER = "ears"
WAKE_MIN_LOGPROB = float(os.environ.get("STACKCHAN_EARS_WAKE_MIN_LOGPROB", "-0.8"))
WIN_MS = 30


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# The wake name. "Hey Bacon" by default; STACKCHAN_WAKE_NAME changes it. A
# one-word everyday name only counts right after a greeting ("hey", "hi", "yo", "okay", "hello"), so
# "I had bacon for breakfast" and "a bacon sandwich" never wake it.
# STACKCHAN_WAKE_SOUNDS_LIKE adds comma-separated spellings Whisper produces.
WAKE_NAME = os.environ.get("STACKCHAN_WAKE_NAME", "bacon").strip().lower()
# What Whisper has written when the owner said "hey bacon" (from the logs:
# "Hey, Big N, good", "Hey Bake and Slop"), plus near spellings.
_SOUNDS_LIKE = {"bacon": ("bacon", "bacons", "bacon's", "bakon", "baken", "bakin", "baking", "beacon", "beacons", "bake on",
                          "bake and", "bake in", "baked in", "bake it", "bacan", "bay con", "bay can", "baycon", "becon",
                          "beckon", "bakken", "bagan", "began", "begin", "big n", "big and", "bigen", "break in",
                          "pagan", "vegan", "taken", "macon", "aiken", "akon",
                          # over music through the robot's mic: "Say, Baker, what is ..." (13 Dec 2026)
                          "baker", "bakers",
                          # a British voice: "Hey, Vegas, tell me a joke" (14 Dec 2026)
                          "vegas",
                          # a busy room: "Hey vacant, I love you." (18 Dec 2026)
                          "vacant")}
WAKE_STRONG_MIN_LOGPROB = float(os.environ.get("STACKCHAN_EARS_WAKE_STRONG_MIN_LOGPROB", "-1.25"))
# the bare name ("Bacon, what time is it?") wakes it only with
# STACKCHAN_WAKE_BARE=1. Off: the owner wants "Hey Bacon" only (7 Dec 2026).
WAKE_BARE = os.environ.get("STACKCHAN_WAKE_BARE", "0") == "1"


def build_wake(name: str, extra: str = "") -> tuple[re.Pattern, re.Pattern, re.Pattern, re.Pattern] | None:
    """The patterns for a custom wake name: (greeted, weakly greeted, bare, exact).

    greeted: "hey <name or a sounds-like>" - the normal case.
    weakly greeted: "a bacon," / "ay bacon." - Whisper's spellings of a
        swallowed "hey"; the name must end the phrase so "a bacon sandwich"
        stays out.
    bare: "Bacon, what time is it" / "Bacon!" - the true name only, first
        in the utterance and followed by a pause.
    exact: "hey <the true name>", which is trusted at a lower confidence.
    """
    name = name.strip().lower()
    forms = [w.strip().lower() for w in extra.split(",") if w.strip()]
    forms += list(_SOUNDS_LIKE.get(name, (name,))) if name else []
    if not forms:
        return None
    alt = "|".join(re.escape(f).replace(r"\ ", r"\W+") for f in sorted(set(forms), key=len, reverse=True))
    true = "|".join(re.escape(f) for f in (name, name + "s", name + "'s")) if name else alt
    lead = r"(?i)^\W*((so|um|uh|oh|and|alright|yeah|well|now)\W+){0,2}"
    # "Say, Baker" and "Stay Bacon" are Whisper's "hey" over music and room noise
    # (13 Dec 2026). "say," counts before any spelling of the name ("say bacon"
    # is ordinary speech); "stay" only before the name itself. "Say bacon, tell me a
    # dad joke" (a comma after the name) and "They vacant. It's gangster time." were
    # missed in a busy room (18 Dec 2026): "say" before the name and a pause, "they"
    # before the name or "vacant" ("they began" is ordinary speech).
    hey = (r"(hey\W+there|hey\W+hey|hey|hi|yo|okay|ok|hello|hay|heya|hiya|hei|ey|oi|say(?=,)"
           r"|say(?=\W+(?:%s)\s*[,.!?])|they(?=\W+(?:%s|vacant)(?![\w]))"
           r"|stay(?=\W+(?:%s)(?![\w])))" % (true, true, true))
    return (
        re.compile(lead + hey + r"\W+(%s)\b[\s,.!?:;-]*" % alt),
        re.compile(lead + r"(a|ay|aye|eh|hate)\W+(%s)(?![\w'])(\s*[,.!?:;]+\s*|\s*$)" % true),
        re.compile(r"(?i)^\W*(%s)(?![\w'])(\s*[,.!?:;]+\s*|\s*$)" % true),
        re.compile(lead + hey + r"\W+(%s)(?![\w'])" % true),
    )


_wake = build_wake(WAKE_NAME, os.environ.get("STACKCHAN_WAKE_SOUNDS_LIKE", ""))
WAKE_CUSTOM = _wake[0] if _wake else None


def custom_wake(text: str, patterns: tuple, bare: bool = True) -> tuple[bool, str]:
    for pattern in patterns[:3] if bare else patterns[:2]:
        m = pattern.match(text)
        if m:
            return True, text[m.end():].strip()
    return False, text


def wake_is_exact(text: str) -> bool:
    """True when the transcript has "hey <the true name>" itself, not a sounds-like."""
    if not _wake:
        return False
    starts = {0} | {m.end() for m in re.finditer(r"[.!?]\s+", text)} | {m.start() for m in re.finditer(r"(?i)\b(hey|hi|yo|okay|ok)\b", text)}
    return any(_wake[3].match(text[i:]) for i in starts)


def split_wake(text: str, bare: bool = True) -> tuple[bool, str]:
    """Return (wake, remainder after the wake phrase).

    Only counts when Bacon is addressed: "Hey Bacon" has to come first, after
    at most a few filler words ("so", "um"). Mentioning him mid-sentence
    ("the bacon was great") is not a wake.
    """
    if _wake is None:
        return False, text
    return custom_wake(text, _wake, bare and WAKE_BARE)


def split_wake_anywhere(text: str) -> tuple[bool, str]:
    """With music on, segments are long and lyrics come first, so look for
    an addressed wake at every sentence start and every greeting word."""
    starts = {0}
    starts.update(m.end() for m in re.finditer(r"[.!?]\s+", text))
    starts.update(m.start() for m in re.finditer(r"(?i)\b(hey|hi|yo|okay|ok)\b", text))
    for i in sorted(starts):
        wake, rest = split_wake(text[i:], bare=i == 0)
        if wake:
            return True, rest
    return False, text


# Spoken "stop" while Bacon dances. Song lyrics say "don't stop" and
# "can't stop" a lot, so those never count, and a bare "stop" / "enough"
# must be (almost) the whole utterance.
DANCE_STOP_ANY = re.compile(r"\b((stop|stopped|not|done|quit) (the )?danc\w*|(that'?s|ok(ay)?) enough|enough danc\w*|quit danc\w*|end the dance)\b")
DANCE_STOP_SHORT = re.compile(r"\b(stop|enough|chill|freeze|halt)\b")
DANCE_STOP_NOT = re.compile(r"\b(don'?t|can'?t|won'?t|never|not|ain'?t) stop\b")


# Talking over the robot (firmware with device echo cancellation): the mic
# stays open while it speaks, and "<name>, ..." or a bare "stop" cuts it off.
TALK_OVER = os.environ.get("STACKCHAN_TALK_OVER", "0") == "1"
OVER_STOP = re.compile(r"(?i)^\W*(okay |ok |hey |please )?(stop|stop it|stop talking|be quiet|quiet|shut up|enough|that'?s enough|"
                       r"hold on|wait|never ?mind|shush|zip it)( please| now)?\W*$")


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def stitch(head: str, window: str) -> str:
    """Join a command heard so far to a later, overlapping window: "show me a
    picture of the re-" + "bacon. Show me a picture of the red finger." ->
    "show me a picture of the red finger." Unchanged when they do not overlap."""
    words = head.split()
    if words and words[-1].endswith("-"):
        words = words[:-1]                 # cut off at the end of the earlier window
    a, b, raw = _norm_words(" ".join(words)), _norm_words(window), window.split()
    for k in range(min(len(a), 8), 1, -1):
        tail = a[-k:]
        for i in range(len(b) - k + 1):
            if b[i:i + k] == tail:
                # raw words of the window after the overlap (same count as the normalised ones)
                rest = [w for w in raw if _norm_words(w)]
                return " ".join(words + rest[i + k:]) if len(rest) == len(b) else head
    return head


def sentence_done(text: str) -> bool:
    return len(_norm_words(text)) >= 3 and bool(re.search(r"[.?!]\s*$", text)) and not text.rstrip().endswith("-")


def is_echo(text: str, spoken: str) -> bool:
    """True when what the mic heard is the robot's own words coming back:
    most of the heard words appear, in order, in what it was saying."""
    heard = re.findall(r"[a-z']+", text.lower())
    said = re.findall(r"[a-z']+", spoken.lower())
    if not heard or not said:
        return False
    best = 0
    for start in range(len(said)):
        i, n = start, 0
        for w in heard:
            j = i
            while j < min(len(said), i + 4) and said[j] != w:
                j += 1
            if j < min(len(said), i + 4):
                n += 1
                i = j + 1
        best = max(best, n)
    return best / len(heard) >= 0.6


OVER_DEBUG = Path.home() / ".stackchan-mcp" / "over_debug"
DANCE_DEBUG = Path.home() / ".stackchan-mcp" / "dance_debug"
HEARD_DEBUG = Path.home() / ".stackchan-mcp" / "heard_debug"   # opt-in: keep each utterance as heard-*.wav
DANCE_LISTEN_OFF = Path.home() / ".stackchan-mcp" / "dance_listen_off"  # A/B switch


def is_dance_stop(text: str) -> bool:
    t = re.sub(r"[^a-z' ]", " ", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t or DANCE_STOP_NOT.search(t):
        return False
    if DANCE_STOP_ANY.search(t):
        return True
    _, rest = split_wake(t)
    rest = (rest or t).strip()
    # Short is <= 5 words: Whisper hears "Bacon, stop" as "May the token stop".
    return len(rest.split()) <= 5 and bool(DANCE_STOP_SHORT.search(rest))


class StreamVad:
    """Silero VAD run chunk by chunk as the audio arrives (512 samples at
    16 kHz, well under a millisecond each). ``prob`` is the speech
    probability of the latest chunk."""

    CHUNK = 512
    CONTEXT = 64

    def __init__(self, session: Any) -> None:
        import numpy as np

        self.np = np
        self.session = session
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.ctx = np.zeros(self.CONTEXT, dtype=np.float32)
        self.buf = np.zeros(0, dtype=np.float32)
        self.prob = 0.0

    _session: Any = None

    @classmethod
    def load(cls) -> "StreamVad | None":
        if os.environ.get("STACKCHAN_EARS_VAD", "1") != "1":
            return None
        try:
            if cls._session is None:
                import faster_whisper
                import onnxruntime

                opts = onnxruntime.SessionOptions()
                opts.inter_op_num_threads = opts.intra_op_num_threads = 1
                opts.log_severity_level = 4
                path = Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx"
                cls._session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"], sess_options=opts)
            return cls(cls._session)
        except Exception as exc:  # no onnxruntime / model: loudness only
            logger.warning("ears: speech detector unavailable (%s); using loudness only", exc)
            return None

    def feed(self, samples: Any) -> float:
        np = self.np
        self.buf = np.concatenate([self.buf, np.asarray(samples, dtype=np.float32) / 32768.0])
        while len(self.buf) >= self.CHUNK:
            chunk, self.buf = self.buf[: self.CHUNK], self.buf[self.CHUNK:]
            inp = np.concatenate([self.ctx, chunk])[None, :]
            out, self.h, self.c = self.session.run(None, {"input": inp, "h": self.h, "c": self.c})
            self.ctx = chunk[-self.CONTEXT:]
            self.prob = float(np.asarray(out).ravel()[-1])
        return self.prob


VAD_START = 0.5   # speech probability that starts an utterance (with loudness)
VAD_KEEP = 0.35   # ...and that keeps one going


class Segmenter:
    """Endpointer over 16-bit mono PCM in 30 ms windows: loudness plus a
    speech detector to start an utterance, the speech detector alone to end
    it (loudness only when the detector is unavailable)."""

    def __init__(self, vad: "StreamVad | None | bool" = True) -> None:
        self.win = DEVICE_SAMPLE_RATE * WIN_MS // 1000
        self.vad = StreamVad.load() if vad is True else (vad or None)
        self.end_silence = _env_int("STACKCHAN_EARS_VAD_END_MS", 600) if self.vad else \
            _env_int("STACKCHAN_EARS_END_SILENCE_MS", 800)
        self.margin = _env_int("STACKCHAN_EARS_MARGIN_DB", 8)
        self.min_dbfs = float(_env_int("STACKCHAN_EARS_MIN_DBFS", -50))
        self.max_ms = _env_int("STACKCHAN_EARS_MAX_MS", 15000)
        self.buf = array.array("h")
        # 1.5 s: the detector needs a moment to fire, and the voice detector can hold off on
        # "Hey Bacon" until the words after it. 450 ms, then 900 ms, lost the start of the wake
        # phrase; the robot's clip began mid-"Bacon" (14 Dec 2026). Whisper's own VAD trims the rest.
        self.preroll: deque[array.array] = deque(maxlen=50)
        self.floor: float | None = None
        self.in_speech = False
        self.speech_run = 0
        self.silence_run = 0
        self.speech_ms = 0
        self.utt = array.array("h")

    def feed(self, pcm: bytes) -> list[tuple[bytes, int]]:
        out: list[tuple[bytes, int]] = []
        self.buf.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        while len(self.buf) >= self.win:
            w = self.buf[: self.win]
            del self.buf[: self.win]
            ms = sum(v * v for v in w) / self.win
            lv = 20 * math.log10(math.sqrt(ms) / 32768.0) if ms > 0 else -120.0
            if self.floor is None:
                self.floor = lv
            elif lv < self.floor:
                self.floor = self.floor * 0.9 + lv * 0.1
            elif not self.in_speech:
                self.floor += (lv - self.floor) * 0.01
            loud = lv >= max(self.min_dbfs, self.floor + self.margin)
            if self.vad is not None:
                prob = self.vad.feed(w)
                speech = prob >= VAD_KEEP if self.in_speech else (loud and prob >= VAD_START)
            else:
                speech = loud
            if not self.in_speech:
                self.preroll.append(w)
                self.speech_run = self.speech_run + WIN_MS if speech else 0
                if self.speech_run >= 90:
                    self.in_speech = True
                    self.utt = array.array("h")
                    for p in self.preroll:
                        self.utt.extend(p)
                    self.preroll.clear()
                    self.silence_run = 0
                    self.speech_ms = self.speech_run
                continue
            self.utt.extend(w)
            if speech:
                self.silence_run = 0
                self.speech_ms += WIN_MS
            else:
                self.silence_run += WIN_MS
            if self.silence_run >= self.end_silence or len(self.utt) * 1000 // DEVICE_SAMPLE_RATE >= self.max_ms:
                out.append((self.utt.tobytes(), self.speech_ms))
                self.in_speech = False
                self.speech_run = 0
                self.utt = array.array("h")
        return out


class MusicDetector:
    """Music has a steady beat; speech does not. Keeps ~10 s of 30 ms
    energy frames, takes the onset envelope, and looks for a strong,
    consistent autocorrelation peak between 70 and 160 BPM with sound
    present most of the time. Fires at most once per cooldown."""

    def __init__(self) -> None:
        self.win = DEVICE_SAMPLE_RATE * WIN_MS // 1000
        self.buf = array.array("h")
        # ~10 s of 30 ms frames. STACKCHAN_MUSIC_WINDOW_S shortens it, so a
        # song is recognised sooner (6 s with STACKCHAN_MUSIC_HITS=2: dancing ~9 s in).
        window_s = max(4.0, min(10.0, float(os.environ.get("STACKCHAN_MUSIC_WINDOW_S", "10"))))
        self.env: deque[float] = deque(maxlen=int(window_s * 1000 / WIN_MS))
        self.hits = 0
        self.bpm = 0.0
        self.score = 0.0
        self.min_score = float(os.environ.get("STACKCHAN_MUSIC_MIN_SCORE", "0.22"))
        self.last_fire = 0.0
        self.last_music_at = -1e9
        self.last_strong_at = -1e9
        self.baseline: float | None = None  # room background, log energy
        self.margin = float(os.environ.get("STACKCHAN_MUSIC_MIN_LIFT", "0.5"))
        self.cooldown = float(os.environ.get("STACKCHAN_MUSIC_COOLDOWN_S", "1800"))
        self.frame_count = 0
        # Sustained sound with or without a beat: worth asking the brain's
        # audio model whether it is music (classical and ambient have no
        # beat for the detector above to find).
        self.sound_hits = 0
        self.last_candidate = 0.0
        self.candidate_ready = False

    def sure(self) -> bool:
        """Real music lately (a score at the dance trigger level), not just
        a noisy room nudging the score past 0.15."""
        return time.monotonic() - self.last_strong_at < 30

    def on(self) -> bool:
        """Music heard in the last 20 s (the score dips between phrases)."""
        return time.monotonic() - self.last_music_at < 20

    def feed(self, pcm: bytes) -> None:
        self.buf.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        while len(self.buf) >= self.win:
            w = self.buf[: self.win]
            del self.buf[: self.win]
            ms = sum(v * v for v in w) / self.win
            self.env.append(math.log10(ms + 1.0))
            self.frame_count += 1

    def detected(self) -> bool:
        # Evaluate about once a second once 10 s of audio is buffered.
        if len(self.env) < self.env.maxlen or self.frame_count % 33 != 0:
            return False
        env = list(self.env)
        loud = sum(1 for e in env if e > 3.5) / len(env)  # > ~-55 dBFS
        onset = [max(0.0, env[i] - env[i - 1]) for i in range(1, len(env))]
        mean = sum(onset) / len(onset)
        x = [o - mean for o in onset]
        energy = sum(v * v for v in x) or 1e-9
        best_r, best_lag = 0.0, 0
        for lag in range(12, 29):  # 0.36 to 0.84 s = 71 to 166 BPM
            r = sum(x[i] * x[i - lag] for i in range(lag, len(x))) / energy
            # A real beat repeats: also check twice the lag.
            r2 = sum(x[i] * x[i - 2 * lag] for i in range(2 * lag, len(x))) / energy if 2 * lag < len(x) else 0
            score = min(r, r2 * 1.1) if r2 > 0 else r * 0.5
            if score > best_r:
                best_r, best_lag = score, lag
        self.score = best_r
        if best_r >= 0.15:
            self.last_music_at = time.monotonic()
        if best_r >= self.min_score:
            self.last_strong_at = time.monotonic()
        self.bpm = 60.0 / (best_lag * WIN_MS / 1000.0) if best_lag else 0.0
        self.loud = loud
        if self.frame_count % 330 == 0 or best_r >= 0.15:
            avg = sum(env) / len(env)
            logger.info("ears: music check score=%.2f bpm=%.0f loud=%.2f avg_log_energy=%.2f baseline=%.2f",
                        best_r, self.bpm, loud, avg, self.baseline or 0.0)
        # Music must also be clearly louder than the room's usual background
        # (a quiet room with a ticking fan scored 0.27 at a steady 154 bpm).
        avg_e = sum(env) / len(env)
        if self.baseline is None:
            self.baseline = avg_e
        elif avg_e < self.baseline:
            self.baseline = 0.8 * self.baseline + 0.2 * avg_e
        else:
            self.baseline += 0.002 * (avg_e - self.baseline)
        louder = avg_e >= self.baseline + self.margin
        # Music is continuous sound: most 30 ms frames above the floor. A
        # quiet room after talking scored 0.26 with only 25% of frames loud.
        steady = loud >= 0.6
        self.sound_hits = self.sound_hits + 1 if (louder and steady) else 0
        now = time.monotonic()
        if self.sound_hits >= 8 and now - self.last_candidate >= 8 and now - self.last_fire > self.cooldown:
            self.last_candidate = now
            self.candidate_ready = True
        self.hits = self.hits + 1 if (best_r >= self.min_score and louder and steady) else 0
        # 5 checks (about 5 s) of music in a row: a short clip or a phone
        # video does not start a dance (21:41 borderline trigger).
        if self.hits >= int(os.environ.get("STACKCHAN_MUSIC_HITS", "5")):
            if time.monotonic() - self.last_fire > self.cooldown:
                self.last_fire = time.monotonic()
                self.hits = 0
                return True
            if time.monotonic() - getattr(self, "cooldown_logged", 0.0) > 60:   # say why there is no dance
                self.cooldown_logged = time.monotonic()
                logger.info("ears: music heard, but the last dance was %.0f min ago (cooldown %.0f min)",
                            (time.monotonic() - self.last_fire) / 60, self.cooldown / 60)
        return False


class Ears:
    def __init__(self, gateway: "Gateway") -> None:
        self.gateway = gateway
        self.hook_url = os.environ.get("STACKCHAN_EARS_HOOK_URL", "")
        self.hook_token = os.environ.get("STACKCHAN_TOKEN", "")
        self.model_name = os.environ.get("STACKCHAN_EARS_MODEL", "small.en")
        self.active = False
        self.session_id = ""
        self.last_frame = 0.0
        self.busy_until = 0.0
        self.hold_until = 0.0
        # Wake spotter for when music is on (see _spot).
        self.spot_buf = array.array("h")
        self._spot_new = 0
        self._last_wake_post = 0.0
        self._last_start_post = 0.0
        self.stall_s = 2.5
        self.frames = 0
        self.opened_at = 0.0
        self.decoder: StreamingOpusDecoder | None = None
        self.seg: Segmenter | None = None
        self.music = MusicDetector()
        # While beat mode owns the mic, its audio comes here so a spoken
        # "stop dancing" still works (servo noise raises the floor, hence
        # the short max length).
        # The last ten seconds of what the mic heard, kept in memory only, so
        # the brain can ask what kind of music is playing (save_clip).
        self.clip = array.array("h")
        self.song = array.array("h")
        self.dance_buf = array.array("h")
        self._dance_fed = 0.0
        self._dance_new = 0
        self._dance_stop_sent = 0.0
        # The wake spotter (wake_spotter.py). With the gate on, an utterance
        # is only transcribed when the spotter heard the wake phrase in it or
        # the brain has asked for attention (a conversation is going on).
        from .wake_spotter import WakeSpotter

        self.spotter = WakeSpotter.load()
        self.gate = self.spotter is not None and os.environ.get("STACKCHAN_WAKE_GATE", "0") == "1"
        self.attention_until = 0.0
        self.hotwords, self.hotwords_until = "", 0.0  # transcriber hints while attentive (games)
        self.skipped = 0
        # Talk-over: the mic stays open (echo-cancelled) while the robot speaks.
        self.over = False
        self.over_seg: Segmenter | None = None
        self.over_frames = 0
        self.over_pcm = bytearray()
        self.over_peak = -120.0
        self.over_sum = 0.0
        self.spoken: deque[tuple[float, str]] = deque(maxlen=12)   # what the robot said lately
        self._model: Any = None
        self._voiced_ms = 0
        self._words: list = []
        self._stt_lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- lifecycle ---------------------------------------------------------

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        asyncio.get_running_loop().run_in_executor(None, self._load_model)
        logger.info("ears: started (model=%s hook=%s)", self.model_name, self.hook_url)
        while True:
            try:
                await self._tick()
            except Exception as exc:  # pragma: no cover - keep the loop alive
                logger.warning("ears: tick failed: %s", exc)
            await asyncio.sleep(0.15)

    async def _tick(self) -> None:
        esp32 = self.gateway.esp32
        conn = esp32.connection
        connected = conn is not None and getattr(conn, "connected", False)
        foreign = is_recording() and recording_owner() != OWNER
        speaking = esp32.tts_lock.locked()
        now = time.monotonic()
        if now < self.hold_until:
            if self.active:
                self._close(reason="hold")
            return
        if self.over:
            if speaking and connected:
                return  # talk-over holds the mic for as long as the robot talks
            self._end_over()
        if not connected or foreign or speaking:
            if self.active:
                self._close(reason="speaking" if speaking else ("foreign" if foreign else "disconnected"))
            self.busy_until = now + 0.35
            return
        if now < self.busy_until:
            return
        if not self.active:
            await self._open(conn)
            return
        if now - self.last_frame > self.stall_s:
            # Device left listening on its own; re-open. Back off when it
            # keeps stalling so a struggling robot is not hammered.
            logger.info("ears: no audio for %.1f s, re-opening mic", self.stall_s)
            self._close(reason="stalled")
            self.stall_s = min(self.stall_s * 2, 20.0)
            await self._open(conn)

    async def _open(self, conn: Any) -> None:
        self.session_id = getattr(conn, "session_id", "") or ""
        self.decoder = StreamingOpusDecoder()
        self.seg = Segmenter()
        # Fresh audio history, but keep the cooldown: the mic re-opens after
        # every dance, and a reset timer meant music started a new dance
        # right after the last one ended (or was told to stop).
        last_fire, last_music, bpm = self.music.last_fire, self.music.last_music_at, self.music.bpm
        strong, baseline = self.music.last_strong_at, self.music.baseline
        last_candidate = self.music.last_candidate
        self.music = MusicDetector()
        self.music.last_candidate = last_candidate
        self.music.last_fire, self.music.last_music_at = last_fire, last_music
        self.music.bpm = bpm  # beat mode sways at this tempo if its tracker can't lock
        self.music.last_strong_at = strong
        self.music.baseline = baseline
        start_recording(self.session_id, owner=OWNER, frame_hook=self._on_frame, buffer_frames=False)
        try:
            # Raw (pre-AFE) mic audio: the device's speech noise suppression
            # removed music almost entirely (peaks -31 dBFS over a -50 floor),
            # so music detection needs the unprocessed signal. Whisper and the
            # wake check cope with it; the mic is closed while the robot talks.
            await self.gateway.esp32.send_listen_state(
                "start", mode="manual", quiet=True,
                profile=os.environ.get("STACKCHAN_EARS_PROFILE", "raw"),
            )
        except Exception as exc:
            stop_recording_if_owner(OWNER)
            logger.warning("ears: listen.start failed: %s", exc)
            self.busy_until = time.monotonic() + 2
            return
        self.active = True
        self.opened_at = time.monotonic()
        self.last_frame = time.monotonic() + 0.6
        logger.info("ears: mic open (session=%s)", self.session_id)

    def _close(self, reason: str) -> None:
        stop_recording_if_owner(OWNER)
        self.active = False
        logger.info("ears: mic closed (%s, frames=%d)", reason, self.frames)
        self.frames = 0

    def on_device_stop(self) -> bool:
        """Device sent listen.stop while the ears held the mic (screen tap)."""
        if not self.active or self.gateway.esp32.tts_lock.locked():
            return False
        self._close(reason="tap")
        self.busy_until = time.monotonic() + 0.5
        asyncio.create_task(self._post({"event": "wake", "wake_word": "tap", "text": "", "question": ""}))
        logger.info("ears: screen tap -> wake")
        return True

    # -- talk-over ----------------------------------------------------------

    def note_speech(self, text: str) -> None:
        """What the robot is about to say, so its own echo is never taken for the owner."""
        if text:
            self.spoken.append((time.monotonic(), text))

    async def before_speech(self) -> None:
        """Called under the TTS lock, just before speech starts: switch the mic
        to the echo-cancelled voice path and tell the firmware to keep it open."""
        if not TALK_OVER or self.over or time.monotonic() < self.hold_until:
            return
        esp32 = self.gateway.esp32
        conn = esp32.connection
        if conn is None or not getattr(conn, "connected", False):
            return
        if is_recording() and recording_owner() != OWNER:
            return
        try:
            if self.active:
                self._close(reason="talk-over")
                await esp32.send_listen_state("stop")
                await asyncio.sleep(0.08)
            self.session_id = getattr(conn, "session_id", "") or ""
            self.decoder = StreamingOpusDecoder()
            self.over_seg = Segmenter()
            self.over_seg.max_ms = 6000
            self.over_frames, self.over_peak, self.over_sum = 0, -120.0, 0.0
            start_recording(self.session_id, owner=OWNER, frame_hook=self._on_over_frame, buffer_frames=False)
            await esp32.send_listen_state("start", mode="manual", quiet=True, profile="voice", talk_over=True)
            self.over = True
            await asyncio.sleep(0.2)   # the firmware must be listening before speech starts
        except Exception as exc:
            stop_recording_if_owner(OWNER)
            self.over = False
            logger.warning("ears: talk-over not opened: %s", exc)

    def _end_over(self) -> None:
        stop_recording_if_owner(OWNER)
        self.over = False
        if self.over_pcm:
            try:
                with wave.open(str(OVER_DEBUG.parent / f"over-{time.strftime('%H%M%S')}.wav"), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(DEVICE_SAMPLE_RATE); w.writeframes(bytes(self.over_pcm))
            except OSError:
                pass
            self.over_pcm = bytearray()
        mean = self.over_sum / self.over_frames if self.over_frames else -120.0
        logger.info("ears: talk-over ended (frames=%d, mic level mean %.0f dBFS, peak %.0f dBFS)",
                    self.over_frames, mean, self.over_peak)
        self.busy_until = time.monotonic() + 0.2

    def _on_over_frame(self, frame: bytes) -> None:
        if self.decoder is None or self.over_seg is None:
            return
        try:
            pcm = self.decoder.decode_frame(frame)
        except Exception:
            return
        self.over_frames += 1
        if OVER_DEBUG.exists():
            self.over_pcm += pcm
        samples = array.array("h", pcm[: len(pcm) - len(pcm) % 2])
        if samples:
            rms = math.sqrt(sum(s * s for s in samples) / len(samples))
            db = 20 * math.log10(max(rms, 1.0) / 32768.0)
            self.over_peak = max(self.over_peak, db)
            self.over_sum += db
        for utt, speech_ms in self.over_seg.feed(pcm):
            if speech_ms >= 200:
                asyncio.create_task(self._handle_over(utt, speech_ms))

    async def _handle_over(self, pcm: bytes, speech_ms: int) -> None:
        async with self._stt_lock:
            text, conf = await asyncio.get_running_loop().run_in_executor(None, self._transcribe, pcm)
        if not text:
            return
        now = time.monotonic()
        spoken = " ".join(t for at, t in self.spoken if now - at < 45)
        if is_echo(text, spoken):
            logger.info("ears: talk-over heard its own voice (%d words, conf=%.2f)", len(text.split()), conf)
            return
        wake, question = split_wake_anywhere(text)
        stop = bool(OVER_STOP.match(text))
        if OVER_DEBUG.exists():   # opt-in tuning aid (touch ~/.stackchan-mcp/over_debug): what was heard, and the clip
            logger.info("ears: talk-over debug %r clip=%s", text, self._save_utterance(pcm))
        logger.info("ears: talk-over heard %r wake=%s stop=%s speech_ms=%d conf=%.2f",
                    text if (wake or stop or os.environ.get("STACKCHAN_EARS_LOG_TEXT") == "1") else "(other talk)",
                    wake, stop, speech_ms, conf)
        if not (wake or stop) or conf < WAKE_MIN_LOGPROB - 0.2:
            return
        await self._post({"event": "utterance", "text": text, "wake": True, "barge": True, "stop": stop and not wake,
                          "question": "" if stop and not wake else question, "clip": self._save_utterance(pcm),
                          "speech_ms": speech_ms, "conf": round(conf, 2), "ts": time.time()})

    # -- audio -------------------------------------------------------------

    def hold(self, seconds: float) -> None:
        """Keep the mic closed for a while (e.g. during a face-set download)."""
        self.hold_until = time.monotonic() + seconds

    def _on_frame(self, frame: bytes) -> None:
        self.last_frame = time.monotonic()
        self.stall_s = 2.5
        self.frames += 1
        if self.decoder is None or self.seg is None:
            return
        try:
            pcm = self.decoder.decode_frame(frame)
        except Exception:
            return
        self._remember(pcm)
        if self.spotter is not None:
            score = self.spotter.feed(pcm)
            if score is not None:
                logger.info("ears: wake spotter heard it (%.2f)", score)
        self.music.feed(pcm)
        if self.music.detected():
            logger.info("ears: music detected (%.0f bpm, score %.2f)", self.music.bpm, self.music.score)
            self.music.candidate_ready = False
            asyncio.create_task(self._post_music("music"))
        elif self.music.candidate_ready:
            self.music.candidate_ready = False
            asyncio.create_task(self._post_music("music_candidate"))
        if self.music.on():
            # The spotter is the fallback for when the endpointer cannot end an
            # utterance under music. The speech detector usually can, and lively
            # talk alone scores as "music": the spotter then answered half a
            # sentence ("...what the weather is going on?", 13 Dec 2026). So it
            # only fires without the detector or once an utterance is stuck.
            stuck = self.seg.in_speech and len(self.seg.utt) > DEVICE_SAMPLE_RATE * 6
            self._spot(pcm, fire=self.seg.vad is None or stuck)
        else:
            self.spot_buf = array.array("h")
        # Music keeps the endpointer "in speech": cap segments at 8 s so a
        # wake over music is answered quickly (normally 15 s).
        self.seg.max_ms = 8000 if self.music.on() else 15000
        was_speaking = self.seg.in_speech
        segments = self.seg.feed(pcm)
        if (self.seg.in_speech and not was_speaking
                and time.monotonic() < max(self.attention_until, self._last_wake_post + 15)
                and time.monotonic() - self._last_start_post > 1.0):
            # Mid-chat, someone started talking: the brain holds off deciding
            # that a command which paused mid-sentence is finished (8 Dec 2026).
            self._last_start_post = time.monotonic()
            asyncio.create_task(self._post({"event": "speech_start", "ts": time.time()}))
        for utt, speech_ms in segments:
            if speech_ms >= 150:
                seconds = len(utt) / 2 / DEVICE_SAMPLE_RATE
                spotted = self.spotter.heard_within(seconds + 2.5) if self.spotter is not None else None
                if self.gate and not (spotted or time.monotonic() < self.attention_until):
                    self.skipped += 1  # idle and no wake phrase: never transcribed
                    continue
                asyncio.create_task(self._handle(utt, speech_ms, spotted))

    async def _post_music(self, event: str) -> None:
        """Tell the brain there may be music and let its audio model decide.
        The half-hour cooldown only starts if the brain actually reacted."""
        payload = {"event": event, "bpm": round(self.music.bpm), "score": round(self.music.score, 2),
                   "clip": self.save_clip()}
        reacted = False
        if self.hook_url:
            headers = {"Authorization": f"Bearer {self.hook_token}"} if self.hook_token else {}
            try:
                async with aiohttp.ClientSession() as http:
                    async with http.post(self.hook_url, json=payload, headers=headers,
                                         timeout=aiohttp.ClientTimeout(total=20)) as resp:
                        reacted = bool((await resp.json()).get("reacted"))
            except Exception as exc:
                logger.warning("ears: music post failed: %s", exc)
        self.music.last_fire = time.monotonic() if reacted else 0.0
        if reacted:
            logger.info("ears: the brain is reacting to the music")

    def _remember(self, pcm: bytes) -> None:
        self.clip.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        keep = DEVICE_SAMPLE_RATE * 10
        if len(self.clip) > keep:
            del self.clip[: len(self.clip) - keep]
        # a longer history for naming a song from its lyrics.
        self.song.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        if len(self.song) > DEVICE_SAMPLE_RATE * 30:
            del self.song[: len(self.song) - DEVICE_SAMPLE_RATE * 30]

    def save_song(self) -> str:
        """Write the last thirty seconds to a WAV ("" under eight seconds)."""
        if len(self.song) < DEVICE_SAMPLE_RATE * 8:
            return ""
        folder = Path.home() / ".stackchan-mcp" / "music"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"song-{int(time.time() * 1000)}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(DEVICE_SAMPLE_RATE)
            w.writeframes(self.song.tobytes())
        for old in sorted(folder.glob("song-*.wav"))[:-2]:
            old.unlink(missing_ok=True)
        return str(path)

    def save_clip(self) -> str:
        """Write the last ten seconds to a WAV for the genre model and return
        its path ("" if there is under four seconds). Only the newest few
        clips are kept."""
        if len(self.clip) < DEVICE_SAMPLE_RATE * 4:
            return ""
        folder = Path.home() / ".stackchan-mcp" / "music"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"clip-{int(time.time() * 1000)}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(DEVICE_SAMPLE_RATE)
            w.writeframes(self.clip.tobytes())
        for old in sorted(folder.glob("clip-*.wav"))[:-5]:
            old.unlink(missing_ok=True)
        return str(path)

    def music_state(self, song: bool = False) -> dict:
        return {"on": self.music.on(), "sure": self.music.sure(), "sound": self.music.sound_hits > 0, "bpm": round(self.music.bpm),
                "score": round(self.music.score, 2), "seconds_heard": round(len(self.clip) / DEVICE_SAMPLE_RATE, 1),
                "clip": self.save_clip(), **({"song_clip": self.save_song()} if song else {})}

    def attention(self, seconds: float, hotwords: str = "") -> dict:
        """The brain is in a conversation: transcribe everything for a while.
        hotwords : words to expect in that window, such as a guessing
        game's answers ("boat" was heard as "vote"); they last as long as it."""
        self.attention_until = max(self.attention_until, time.monotonic() + max(0.0, seconds))
        if hotwords:
            self.hotwords, self.hotwords_until = hotwords, self.attention_until
        return {"attentive_for_s": round(self.attention_until - time.monotonic(), 1), "gate": self.gate,
                "spotter": self.spotter is not None, "skipped": self.skipped}

    def _wanted(self, utterance_s: float) -> bool:
        if time.monotonic() < self.attention_until:
            return True
        return self.spotter is not None and self.spotter.heard_within(utterance_s + 2.5)

    def _spot(self, pcm: bytes, fire: bool = True) -> None:
        """With music on, the endpointer's noise floor climbs to the music
        and it stops hearing speech. Instead transcribe the last 4 s every
        1.5 s and look for an addressed wake anywhere in it."""
        self.spot_buf.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        keep = DEVICE_SAMPLE_RATE * 4
        if len(self.spot_buf) > keep:
            del self.spot_buf[: len(self.spot_buf) - keep]
        self._spot_new += len(pcm) // 2
        if not fire:
            return
        if self.gate and not self._wanted(4.0):
            return  # over music too, Whisper only runs on a spotter hit
        if self._spot_new >= DEVICE_SAMPLE_RATE * 1.5 and not self._stt_lock.locked() \
                and len(self.spot_buf) >= DEVICE_SAMPLE_RATE * 2:
            self._spot_new = 0
            asyncio.create_task(self._handle_spot(self.spot_buf.tobytes()))

    async def _handle_spot(self, pcm: bytes) -> None:
        async with self._stt_lock:
            text, conf = await asyncio.get_running_loop().run_in_executor(None, self._transcribe, pcm, False)
        if DANCE_DEBUG.exists():
            logger.info("ears: spot heard %r conf=%.2f", text, conf)
        if not text:
            return
        wake, question = split_wake_anywhere(text)
        if not wake or conf < WAKE_MIN_LOGPROB - 0.2 or time.monotonic() - self._last_wake_post < 8:
            return
        self._last_wake_post = time.monotonic()
        self._spot_said = (time.monotonic(), text)
        self.spot_buf = array.array("h")
        # The window may cut the question off; a short tail means "just woke".
        if len(re.findall(r"[A-Za-z']+", question)) < 3:
            question = ""
        logger.info("ears: heard %r wake=True (music spotter) conf=%.2f", text, conf)
        await self._post({"event": "utterance", "text": text, "wake": True, "question": question,
                          "speech_ms": 0, "conf": round(conf, 2), "music": True, "music_sure": self.music.sure(), "spot": True,
                          "ts": time.time()})

    def feed_dance(self, pcm: bytes) -> None:
        self._remember(pcm)  # the genre model can still be asked mid-dance
        if DANCE_LISTEN_OFF.exists():
            return
        """Beat-mode audio during a dance: listen only for a stop command.
        Music never goes quiet, so instead of endpointing, transcribe the
        last 3 s once a second (a sliding window cannot split the phrase)."""
        now = time.monotonic()
        if now - self._dance_fed > 2.0:
            self.dance_buf = array.array("h")  # new dance
            self._dance_new = 0
        self._dance_fed = now
        self.dance_buf.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        keep = DEVICE_SAMPLE_RATE * 3
        if len(self.dance_buf) > keep:
            del self.dance_buf[: len(self.dance_buf) - keep]
        self._dance_new += len(pcm) // 2
        if self._dance_new >= DEVICE_SAMPLE_RATE and not self._stt_lock.locked() \
                and now - self._dance_stop_sent > 5 and len(self.dance_buf) >= DEVICE_SAMPLE_RATE * 1.5:
            self._dance_new = 0
            asyncio.create_task(self._handle_dance(self.dance_buf.tobytes()))

    def end_dance(self) -> None:
        self.dance_buf = array.array("h")

    async def _handle_dance(self, pcm: bytes) -> None:
        async with self._stt_lock:
            text, conf = await asyncio.get_running_loop().run_in_executor(None, self._transcribe, pcm, False)
        if DANCE_DEBUG.exists():
            # Opt-in debugging (touch ~/.stackchan-mcp/dance_debug): log what
            # the dance listener hears and keep the clips.
            logger.info("ears: dance heard %r conf=%.2f", text, conf)
            d = DANCE_DEBUG.parent / "dance_clips"
            d.mkdir(exist_ok=True)
            with wave.open(str(d / f"{time.strftime('%H%M%S')}.wav"), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(DEVICE_SAMPLE_RATE); w.writeframes(pcm)
        if text:
            logger.info("ears: dance heard %r conf=%.2f", text[:80], conf)
        if text and not is_dance_stop(text):
            await self._dance_wake_feed(text, conf)
        if not text or not is_dance_stop(text) or time.monotonic() - self._dance_stop_sent <= 5:
            return
        self._dance_stop_sent = time.monotonic()
        logger.info("ears: dance stop %r conf=%.2f", text, conf)
        await self._post({"event": "utterance", "text": text, "wake": False, "dance_stop": True,
                          "question": "", "conf": round(conf, 2), "ts": time.time()})

    # -- "Hey Bacon, ..." while dancing ------------------------------------
    # The dance listener only knew "stop": a command said mid-dance was heard
    # and dropped ("Hey Bacon, show me a picture of the re-", 13 Dec 2026). Its
    # windows overlap (3 s, every second), so the command is stitched together
    # from them and sent once it ends a sentence, or after 3 s.

    async def _dance_wake_feed(self, text: str, conf: float) -> None:
        now = time.monotonic()
        pend = getattr(self, "_dance_wake", None)
        if pend is not None and (pend["posted"] or now - pend["first"] > 6):
            pend = self._dance_wake = None
        wake, question = split_wake_anywhere(text)
        if wake and conf >= WAKE_MIN_LOGPROB - 0.2:
            if pend is None:
                pend = self._dance_wake = {"first": now, "q": question, "conf": conf, "posted": False}
                asyncio.get_running_loop().call_later(3.0, lambda: asyncio.ensure_future(self._dance_wake_post(pend)))
            elif len(question) > len(pend["q"]):
                pend["q"] = question
        elif pend is not None:
            pend["q"] = stitch(pend["q"], text)
        if pend is not None and sentence_done(pend["q"]):
            await self._dance_wake_post(pend)

    async def _dance_wake_post(self, pend: dict) -> None:
        if pend["posted"]:
            return
        pend["posted"] = True
        question = re.sub(r"\s*\S*-$", "", pend["q"]).strip()   # a word cut off at the window's end
        logger.info("ears: wake while dancing: %r", question)
        await self._post({"event": "utterance", "text": f"Hey Bacon, {question}".strip(" ,"), "wake": True,
                          "question": question, "dance_wake": True, "music": True,
                          "conf": round(pend["conf"], 2), "ts": time.time()})

    def _load_model(self) -> Any:
        if self._model is None:
            import numpy as np
            from faster_whisper import WhisperModel

            t = time.monotonic()
            # On Apple Silicon the GPU (Metal) transcribes a command in about
            # 0.3 s against 0.75 s on the CPU (13 Dec 2026). It is marked
            # experimental, so any failure falls back to the CPU.
            device = os.environ.get("STACKCHAN_EARS_DEVICE", "auto")
            if device == "auto":
                import platform

                device = "mps" if platform.system() == "Darwin" and platform.machine() == "arm64" else "cpu"
            self._model = None
            if device == "mps":
                try:
                    self._model = WhisperModel(self.model_name, device="mps", compute_type="float16")
                    self._model.transcribe(np.zeros(DEVICE_SAMPLE_RATE, dtype=np.float32), language="en", beam_size=1)
                except Exception as exc:
                    logger.warning("ears: GPU transcription unavailable (%s); using the CPU", exc)
                    self._model, device = None, "cpu"
            if self._model is None:
                device = "cpu"
                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8", cpu_threads=6)
            logger.info("ears: loaded %s on %s in %.1fs", self.model_name, device, time.monotonic() - t)
        return self._model

    def _transcribe(self, pcm: bytes, vad: bool = True) -> tuple[str, float]:
        """vad=False is the dance listener: music never trips the VAD, and
        without temperature fallback / a token cap Whisper looped for up to
        19 s on a 3 s music clip. With them it takes about 0.6 s."""
        """Return (text, confidence). Confidence is the worst segment's
        average log-probability; low values mean Whisper is guessing."""
        import numpy as np

        model = self._load_model()
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        # No initial_prompt: with "Hey Bacon." as a prompt, Whisper
        # echoed the prompt back on muffled speech and noise (false wakes).
        hot = getattr(self, "hotwords", "") if vad and time.monotonic() < getattr(self, "hotwords_until", 0.0) else ""
        segments, info = model.transcribe(
            audio,
            language="en",
            beam_size=1,
            vad_filter=vad,
            **({"hotwords": hot} if hot else {}),
            condition_on_previous_text=False,
            # No temperature fallback, and no more words than the clip could
            # hold: on room noise Whisper looped ("Carla, mia, carla, ...")
            # and retried hotter, holding the ears for up to 41 s while a
            # "Hey Bacon" waited (187 of 910 clips over 2 s, 10-13 Dec 2026).
            temperature=0.0,
            # Word times let the brain cut a command where another voice takes over.
            **({"word_timestamps": True, "max_new_tokens": int(16 + 6 * len(audio) / DEVICE_SAMPLE_RATE)}
               if vad else {"max_new_tokens": 32, "without_timestamps": True}),
            no_speech_threshold=0.6,
        )
        # How much of the clip the voice detector kept: room noise that
        # stretched the clip does not count against a short wake phrase.
        self._voiced_ms = int((getattr(info, "duration_after_vad", 0) or 0) * 1000) if vad else 0
        parts, worst, words = [], 0.0, []
        for seg in segments:
            # Over music Whisper flags real speech as "no speech"; the dance
            # and spotter paths (vad=False) rely on strict phrase matching.
            if vad and getattr(seg, "no_speech_prob", 0) >= 0.6:
                continue
            parts.append(seg.text.strip())
            words += [[round(float(w.start), 2), round(float(w.end), 2), w.word.strip()] for w in (getattr(seg, "words", None) or [])]
            worst = min(worst, getattr(seg, "avg_logprob", 0.0))
        if vad:
            self._words = words
        return " ".join(parts).strip(), worst

    async def _handle(self, pcm: bytes, speech_ms: int, spotted: bool | None = None) -> None:
        async with self._stt_lock:
            t = time.monotonic()
            text, conf = await asyncio.get_running_loop().run_in_executor(None, self._transcribe, pcm)
            took = time.monotonic() - t
            voiced_ms = self._voiced_ms
            word_times = self._words
        if HEARD_DEBUG.exists():   # tuning aid: the robot's own audio of what it heard, last 40 kept
            try:
                folder = HEARD_DEBUG.parent / "heard"
                folder.mkdir(exist_ok=True)
                with wave.open(str(folder / f"heard-{int(time.time() * 1000)}.wav"), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(DEVICE_SAMPLE_RATE); w.writeframes(pcm)
                for old in sorted(folder.glob("heard-*.wav"))[:-40]:
                    old.unlink(missing_ok=True)
            except OSError:
                pass
        if not text:
            return
        # A custom name is looked for at every sentence start: with a TV or
        # other talk in the room the wake phrase is rarely the first words.
        wake, question = split_wake_anywhere(text)
        words = len(re.findall(r"[A-Za-z']+", text))
        # With music playing the endpointer never hears silence, so a segment
        # runs long whatever was said; only the confidence check applies then.
        music_on = self.music.on()
        if music_on and not wake:
            wake, question = split_wake_anywhere(text)
        min_conf = WAKE_MIN_LOGPROB - (0.2 if music_on else 0.0)  # music lowers Whisper's confidence
        if wake and wake_is_exact(text):
            # Whisper wrote the name itself; it does not invent that from noise.
            min_conf = min(min_conf, WAKE_STRONG_MIN_LOGPROB)
        sound_ms = min(speech_ms, voiced_ms) if voiced_ms else speech_ms
        if wake and (conf < min_conf or (sound_ms > 1500 + 700 * words and not music_on)):
            # Unsure transcript, or far more sound than the words explain:
            # likely noise or other talk misheard as the name.
            logger.info("ears: rejected wake %r conf=%.2f speech_ms=%d words=%d", text, conf, speech_ms, words)
            wake = False
        # Shadow record for the wake spotter: did it flag this utterance too?
        # (wake=True spotter=False would be a wake it would have missed.)
        # (`spotted` was decided when the utterance ended, before Whisper ran.)
        logger.info("ears: heard %r wake=%s spotter=%s speech_ms=%d conf=%.2f stt=%.2fs", text if (wake or os.environ.get("STACKCHAN_EARS_LOG_TEXT") == "1" or DANCE_DEBUG.exists()) else "(ambient)", wake, spotted, speech_ms, conf, took)
        if not wake and re.match(r"(?i)\W*(hey|hi|yo|okay|ok|hay|a)\b", text):
            # Possible missed wake: keep only the opening words for tuning.
            logger.info("ears: near-miss opening %r", " ".join(text.split()[:4]))
        if wake and time.monotonic() - self._last_wake_post < 8:
            return  # the music spotter already woke it for this phrase
        if not wake and self.spotted_already(text):
            # The same command, from the utterance the spotter jumped ahead of:
            # posted again, it was answered twice ("Tokyo." "Still Tokyo.", 13 Dec 2026).
            logger.info("ears: dropped the rest of a command the music spotter already sent")
            return
        if wake:
            self._last_wake_post = time.monotonic()
        await self._post({
            "event": "utterance",
            "text": text,
            "clip": self._save_utterance(pcm),
            "words": word_times,
            "music": music_on,
            "music_sure": self.music.sure(),
            "wake": wake,
            "question": question,
            "speech_ms": speech_ms,
            "conf": round(conf, 2),
            "ts": time.time(),
        })
        if wake and self.seg.in_speech:
            # Already talking again while that was transcribed: the command may go on.
            self._last_start_post = time.monotonic()
            await self._post({"event": "speech_start", "ts": time.time()})

    def spotted_already(self, text: str, within_s: float = 10.0) -> bool:
        """Most of these words were in what the music spotter just sent."""
        at, spot = getattr(self, "_spot_said", (0.0, ""))
        if time.monotonic() - at > within_s or not spot:
            return False
        words = re.findall(r"[a-z']+", text.lower())
        sent = set(re.findall(r"[a-z']+", spot.lower()))
        return bool(words) and sum(w in sent for w in words) >= 0.6 * len(words)

    def _save_utterance(self, pcm: bytes) -> str:
        """Keep the last few utterances as WAVs so the brain can check whose
        voice it was. They stay on this Mac and are overwritten quickly."""
        try:
            folder = Path.home() / ".stackchan-mcp" / "utterances"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"utt-{int(time.time() * 1000)}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(DEVICE_SAMPLE_RATE)
                w.writeframes(pcm)
            for old in sorted(folder.glob("utt-*.wav"))[:-8]:
                old.unlink(missing_ok=True)
            return str(path)
        except OSError:
            return ""

    async def _post(self, payload: dict) -> None:
        if not self.hook_url:
            return
        headers = {"Authorization": f"Bearer {self.hook_token}"} if self.hook_token else {}
        try:
            async with aiohttp.ClientSession() as http:
                async with http.post(self.hook_url, json=payload, headers=headers,
                                     timeout=aiohttp.ClientTimeout(total=5)) as resp:
                    if resp.status >= 300:
                        logger.warning("ears: hook status %d", resp.status)
        except Exception as exc:
            logger.warning("ears: hook post failed: %s", exc)


_ears: Ears | None = None


def get_ears() -> Ears | None:
    return _ears


def start_ears(gateway: "Gateway") -> None:
    global _ears
    if os.environ.get("STACKCHAN_EARS", "") != "1" or _ears is not None:
        return
    _ears = Ears(gateway)
    asyncio.create_task(_ears.run())

"""Gangsta party: "hey bacon, it's a gangsta party" (or "it's gangsta time").

Bacon puts on the blue bandana and gold chain (the hiphop look), drops his
own beat through his speaker, and crip walks (the C-walk) on the beat while
the ring pulses blue. A tap on his head or the wake phrase stops it.

The beat is made here, not downloaded: a 90 BPM West Coast style groove
(bouncy kick, clap on two and four, hats, a sub bass line and a high
whistle lead), synthesised with numpy at the robot's 16 kHz. His speaker is
small, so the bass is saturated to put its harmonics where it can be heard.

Beat mode cannot dance to it (the robot's microphone is shut while its own
speaker plays), so the brain drives the C-walk itself, one step a beat.
"""
from __future__ import annotations

import re
import os
import tempfile
import wave
from pathlib import Path

RATE = 16000
BPM = 90
BARS = 12
BEAT_S = 60.0 / BPM
SECONDS = BARS * 4 * BEAT_S          # 32 s
WAV = Path(tempfile.gettempdir()) / f"bacon-gangsta-party-{os.environ.get('BACON_BRAIN_PORT', '8771')}.wav"

ASK = re.compile(r"(?i)\b(gangsta|gangster|g[- ]?funk)\s+(party|time)\b|\bcrip[- ]?walk|\bc[- ]walk\b")

# The C-walk, done with the head (the same footwork as the gateway's beat
# mode cw_ moves): (yaw, pitch) in units of YAW and PITCH around the rest pose.
MOVES = {
    "shuffle": [(-0.5, -0.8), (-1.1, 0.4), (-0.5, -0.8), (0, 0.4), (0.5, -0.8), (1.1, 0.4), (0.5, -0.8), (0, 0.4)],
    "v": [(-1.2, 0.9), (0, -0.9), (1.2, 0.9), (0, -0.9)] * 2,
    "heel_toe": [(-0.8, 1.0), (-0.8, -1.0), (-0.4, 1.0), (-0.4, -1.0), (0.4, 1.0), (0.4, -1.0), (0.8, 1.0), (0.8, -1.0)],
    "pivot": [(-1.5, 0.2), (-1.5, -0.7), (-0.8, 0.2), (0, -0.4), (1.5, 0.2), (1.5, -0.7), (0.8, 0.2), (0, -0.4)],
}
# One step every STEP_BEATS beats, at mid speed: laid back, not frantic (and
# two calls a step fit in the time even on Bacon's slow Wi-Fi).
STEP_BEATS = 2
STEP_S = STEP_BEATS * BEAT_S
SPEED = "mid"
ROUTINE = ("shuffle", "heel_toe", "pivot")   # 8 steps each = 24 steps = 48 beats = the whole beat
YAW, PITCH, REST = 20, 9, (0, 30)
BLUE = (0, 60, 255)
MOUTH_MS = 140                       # how long the lips part on a step


def ring(step: int) -> list[list[int]]:
    """All blue for the crip walk: full on the beat, with a brighter spot
    stepping round the ring so the footwork shows in the lights too."""
    spot = (step * 3) % 12
    out = []
    for i in range(12):
        v = 1.0 if (i - spot) % 12 in (0, 1, 2) else (0.55 if step % 2 == 0 else 0.35)
        out.append([int(c * v) for c in BLUE])
    return out


def mouth(seconds: float = SECONDS + 3) -> list[dict]:
    """The mouth while the beat plays: shut, with a small part of the lips on
    each step. Without it the robot works its mouth through the whole beat as
    if it were talking (it does that for anything on its speaker)."""
    out = []
    every = STEP_BEATS * BEAT_S
    for _ in range(int(seconds / every) + 1):
        out += [{"shape": "half", "duration_ms": MOUTH_MS}, {"shape": "closed", "duration_ms": int(every * 1000) - MOUTH_MS}]
    return out


def steps() -> list[tuple[int, int]]:
    """Head targets, one per step (every STEP_BEATS beats), for the whole routine."""
    out = []
    for name in ROUTINE:
        for y, p in MOVES[name]:
            out.append((int(REST[0] + y * YAW), int(max(10, min(50, REST[1] + p * PITCH)))))
    return out


def beat(seconds: float = SECONDS):
    """The groove as int16 samples."""
    import numpy as np

    n = int(seconds * RATE)
    out = np.zeros(n)
    six = BEAT_S / 4                                    # a sixteenth note
    t_hit = lambda length: np.arange(int(length * RATE)) / RATE

    def add(at: float, sound) -> None:
        i = int(at * RATE)
        if i < n:
            j = min(n, i + len(sound))
            out[i:j] += sound[: j - i]

    t = t_hit(0.28)
    kick = np.sin(2 * np.pi * (45 * t + 75 * (1 - np.exp(-t * 30)) / 30)) * np.exp(-t * 11)
    t = t_hit(0.22)
    rng = np.random.default_rng(7)
    clap = rng.standard_normal(len(t)) * (np.exp(-t * 28) + 0.6 * np.exp(-((t - 0.012) * 300) ** 2))
    clap = np.convolve(clap, [1, -0.6], "same") * 0.55
    t = t_hit(0.05)
    hat = np.convolve(rng.standard_normal(len(t)), [1, -1], "same") * np.exp(-t * 90) * 0.22
    t = t_hit(0.22)
    open_hat = np.convolve(rng.standard_normal(len(t)), [1, -1], "same") * np.exp(-t * 18) * 0.16

    # A two-bar bass line in G minor (root, flat seventh, fifth...), one note per kick.
    roots = {"G": 49.0, "F": 43.65, "Bb": 58.27, "D": 73.42, "C": 65.41}
    bass_line = [("G", 0), ("G", 6), ("Bb", 8), ("G", 11), ("F", 16), ("F", 22), ("D", 24), ("C", 27)]
    kicks = (0, 6, 8, 11)                               # the bounce: one, the "and" of two, three, "a" of three
    lead = [(0, 784, 6), (6, 698, 2), (8, 784, 4), (12, 932, 4), (16, 880, 6), (22, 784, 2), (24, 698, 8)]  # (sixteenth, Hz, length)

    bars = int(seconds / (4 * BEAT_S))
    for bar in range(bars):
        b0 = bar * 4 * BEAT_S
        for k in kicks:
            add(b0 + k * six, kick)
        for c in (4, 12):
            add(b0 + c * six, clap)
        for h in range(0, 16, 2):
            add(b0 + h * six, open_hat if h == 14 else hat)
        two = (bar % 2) * 16
        for name, step in bass_line:
            if two <= step < two + 16:
                f = roots[name]
                t = t_hit(six * 5)
                tone = np.tanh(2.5 * np.sin(2 * np.pi * f * t)) * np.exp(-t * 2.5) * 0.45
                add(b0 + (step - two) * six, tone)
        if bar >= 2:                                    # the whistle comes in after two bars
            for step, f, length in lead:
                if two <= step < two + 16:
                    t = t_hit(six * length)
                    glide = f * (1 + 0.03 * np.exp(-t * 25))        # slides into the note
                    vib = 1 + 0.012 * np.sin(2 * np.pi * 5.5 * t)
                    phase = 2 * np.pi * np.cumsum(glide * vib) / RATE
                    env = np.minimum(1, t / 0.03) * np.exp(-t * 1.2)
                    add(b0 + (step - two) * six, np.sin(phase) * env * 0.14)
    fade = int(0.4 * RATE)
    out[-fade:] *= np.linspace(1, 0, fade)
    out = out / max(1e-6, np.abs(out).max()) * 0.8
    return (out * 32767).astype(np.int16)


def beat_wav() -> str:
    """The beat as a WAV the gateway speaker can play (made once per run)."""
    if not WAV.exists():
        samples = beat()
        tmp = WAV.with_suffix(".part.wav")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(samples.tobytes())
        tmp.replace(WAV)
    return str(WAV)

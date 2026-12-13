"""macOS ``say`` engine: speech made on this Mac, no account and no network.

A stopgap voice for getting a robot talking before a cloned or hosted voice
is set up. ``say`` writes 16 kHz mono PCM directly, so no decoder is needed.

Configuration (environment variables):

    ``STACKCHAN_SAY_VOICE``
        A voice name from ``say -v '?'`` (for example ``Samantha``). Unset
        uses the system voice. The ``speaker_name`` call option overrides it.

    ``STACKCHAN_SAY_RATE``
        Words per minute. Unset uses the voice's own rate.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

from .audio_utils import DEVICE_SAMPLE_RATE
from .base import TTSEngine

#: Bracketed performance cues written for other engines ("[giggling]") are not words.
_CUE = re.compile(r"\[[^\]]{1,60}\]")


class MacSayEngine(TTSEngine):
    name = "say"

    async def synthesize(self, text: str, **opts: Any) -> bytes:
        text = _CUE.sub(" ", text or "").strip()
        if not text:
            raise ValueError("text must not be empty")
        speaker = opts.get("speaker_name")
        voice = speaker if isinstance(speaker, str) and speaker else os.getenv("STACKCHAN_SAY_VOICE", "")
        rate = os.getenv("STACKCHAN_SAY_RATE", "")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "line.wav"
            cmd = ["say", "-o", str(out), f"--data-format=LEI16@{DEVICE_SAMPLE_RATE}"]
            if voice:
                cmd += ["-v", voice]
            if rate.isdigit():
                cmd += ["-r", rate]
            # "--" keeps a line that starts with a dash from being read as an option.
            proc = await asyncio.create_subprocess_exec(
                *cmd, "--", text, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, err = await asyncio.wait_for(proc.communicate(), timeout=30)
            if proc.returncode != 0:
                raise RuntimeError(f"say failed (code {proc.returncode}): {err.decode(errors='replace')[:200]}")
            with wave.open(str(out), "rb") as wav:
                return wav.readframes(wav.getnframes())


def available() -> bool:
    return sys.platform == "darwin"
